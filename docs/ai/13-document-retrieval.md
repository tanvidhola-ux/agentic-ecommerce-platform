# 13. Document retrieval: from question to final evidence

[Guide index](../README.md)

This chapter follows actual objects, methods and data contracts in [retrieval/documents](../../app/ai/retrieval/documents/). It covers the three registered strategies, not HyDE or agents.

## Architecture and responsibilities

```mermaid
flowchart TD
    Service[DocumentRAGService.chat] --> Pipeline[DocumentRetrievalPipeline.retrieve]
    Pipeline --> Selector[RetrievalStrategySelector.select]
    Selector --> Planner[plan_document_query via LLM]
    Selector --> Plan[RetrievalPlan]
    Pipeline --> Factory[RetrievalStrategyFactory.create]
    Factory --> Registry[STRATEGY_REGISTRY class map]
    Factory --> Strategy[Selected RetrievalStrategy object]
    Strategy --> Direct[Direct]
    Strategy --> Decomp[Decomposition]
    Strategy --> MQ[Multi-query]
    MQ --> Expansion[generate_query_variations via LLM]
    MQ --> RRF[fuse_document_rankings]
    Direct --> Backend[DocumentSearchBackend.search]
    Decomp --> Backend
    MQ --> Backend
    Backend --> Knowledge[search_documents]
    Knowledge --> V[Shared model and Qdrant knowledge collection]
    Strategy --> Result[RetrievalResult groups + trace]
    Result --> F[Selector.fallback if initial mode direct]
    F -->|optional one retry| Factory
    Result --> Final[Backend.finalize groups]
    Final --> Rerank[Optional cross-encoder + dedup]
    Rerank --> Service
```

| File | Object / function | Responsibility |
| --- | --- | --- |
| base.py | RetrievalPlan, RetrievalRequest, CandidateGroup, RetrievalResult; RetrievalStrategy ABC | shared contracts |
| selector.py | RetrievalStrategySelector.select/fallback | decides strategy, returns plan; never executes retrieval |
| registry.py | STRATEGY_REGISTRY | mapping name -> class, NOT object |
| factory.py | RetrievalStrategyFactory.create | creates selected class with shared backend, llm |
| pipeline.py | DocumentRetrievalPipeline | initializes dependencies, calls selector/factory/strategy, finalizes |
| direct.py | DirectRetrievalStrategy.retrieve | one original query |
| decomposition.py | DecompositionStrategy.retrieve | search each independently answerable requirement |
| multi_query.py | MultiQueryStrategy.retrieve | equivalent phrasings and RRF, reuse initial candidates |
| backend.py | DocumentSearchBackend.search/candidate_limit/finalize | common search, limit, rerank, dedup |
| ../../query/decomposition.py (under app/ai) | plan_document_query | structured LLM planner and policy-specific safeguards |
| ../../query/expansion.py (under app/ai) | generate_query_variations | original query plus up to two alternative strings |

```mermaid
classDiagram
    class RetrievalStrategy {
      <<abstract>>
      +backend
      +llm
      +retrieve(request)
    }
    class RetrievalStrategyFactory {
      +registry
      +backend
      +llm
      +create(strategy_name)
    }
    class RetrievalStrategySelector {
      +mode
      +use_decomposition
      +min_score
      +select(question)
      +fallback(question,result)
    }
    class DocumentRetrievalPipeline {
      +backend
      +selector
      +factory
      +retrieve(question)
    }
    class RetrievalPlan {
      +strategy
      +search_queries
      +reason
    }
    class RetrievalRequest {
      +question
      +plan
      +initial_candidates
    }
    class RetrievalResult {
      +trace
      +groups
    }
    class CandidateGroup {
      +query
      +candidates
      +limit
    }
    RetrievalStrategy <|-- DirectRetrievalStrategy
    RetrievalStrategy <|-- DecompositionStrategy
    RetrievalStrategy <|-- MultiQueryStrategy
    RetrievalStrategyFactory ..> RetrievalStrategy : creates
    DocumentRetrievalPipeline --> RetrievalStrategyFactory
    DocumentRetrievalPipeline --> RetrievalStrategySelector
    DocumentRetrievalPipeline --> DocumentSearchBackend
    RetrievalStrategy --> DocumentSearchBackend
    RetrievalStrategySelector ..> RetrievalPlan : returns
    RetrievalRequest --> RetrievalPlan
    RetrievalResult "1" *-- "1..*" CandidateGroup
    RetrievalStrategy ..> RetrievalRequest : consumes
    RetrievalStrategy ..> RetrievalResult : returns
```

## Object creation (no search in constructors)

DocumentRAGService holds one OllamaClient reference and creates pipeline(self.llm) unless injected. Pipeline constructor creates shared DocumentSearchBackend, selector and factory unless dependencies supplied. Factory stores backend, LLM and registry, not strategy objects. On create:

```python
strategy_class = self.registry[strategy_name]
return strategy_class(backend=self.backend, llm=self.llm)
```

e.g. registry["direct"] is the DirectRetrievalStrategy **class**; calling it creates an instance. The base constructor saves dependencies. This pattern isolates algorithm selection from execution; no factory if/else for every class.

## What flows between objects?

From [base.py](../../app/ai/retrieval/documents/base.py), condensed definitions:

```python
@dataclass(frozen=True)
class RetrievalPlan:
    strategy: StrategyName
    search_queries: tuple[str, ...]
    reason: str

@dataclass(frozen=True)
class RetrievalRequest:
    question: str
    plan: RetrievalPlan
    initial_candidates: list[dict] | None = None

@dataclass
class CandidateGroup:
    query: str
    candidates: list[dict]
    limit: int

@dataclass
class RetrievalResult:
    trace: DocumentRetrievalTrace
    groups: list[CandidateGroup]
```

Plan = intent/decision, request = inputs to execute, result = retrieved raw candidates, trace = strategy name, actual query list, reason. A group holds ranked candidates for **one information requirement**, not one document or collection.

Example for refund and packaging question:
- Plan: strategy="decomposition", search_queries=("What packaging is required?", "How long does refund take?"), reason="multiple_requirements".
- RetrievalRequest has original user question, this plan, initial_candidates=None.
- Result has 2 CandidateGroups: each group's own query, candidates and final limit 2.
- Finalized evidence merges selected chunks by stable chunk_id. Neither CandidateGroup nor plan is persisted in Qdrant.

## Selector before retrieval

[query/decomposition.py](../../app/ai/query/decomposition.py) uses the LLM with QueryDecompositionResult JSON schema. InformationRequirement contains permitted policy topic + search_query. The planner chooses strategy and extracts 1-5 requirements. Known rules add separate return period, packaging and refund queries when triggered by text; they are domain-specific safeguards, not a universal classifier. Deduplicate by casefold and cap at five. Distinct requirements take priority over model label. Single requirement retains original customer wording; multi_query label is honored only in auto.

| mode | Actual behavior |
| --- | --- |
| direct | Skip planner, one direct plan |
| multi_query | Skip planner, MQ plan retaining original |
| decomposition | Run planner; if >1 requirement, decompose even when auto gate is off; otherwise direct |
| auto | Run planner; choose decomposition for >1 and gate on, else chosen MQ for a single alternative wording need, else direct; may trigger fallback |

Malformed validated planner output (ValidationError) returns direct with reason invalid_plan. HTTP or other errors are not covered by that catch and can yield 503.

## Strategies with examples

### Direct

Input "How long does refund processing take?" Searches question once using backend.search(query, final_limit=3), or reuses initial_candidates if not None. Returns one group with original question and limit=3.

### Decomposition

Input "Can I return a laptop after six days without original packaging, and how long does the refund take?" Ideally plan extracts:
1. Return eligibility period.
2. Required packaging/accessories.
3. Approved refund processing time.

For each subquery, DecompositionStrategy calls backend.search(query, final_limit=2) and adds a separate group. No RRF across independent requirements: that could suppress a needed chunk unique to one topic. Finalize ranks each group with its own subquery, then deduplicates by chunk_id. Three subqueries -> three searches -> three groups -> up to six chunks before dedup.

### Multi-query

Input "My parcel hasn't shown up. Where do I check?" generates two equivalent phrasings such as "How can I track my order?" and "Where can customers check their shipment status?" using MultiQueryResult schema. Original always included first. Distinct variations only.

```mermaid
flowchart TD
    Q[Original question] --> Var[Generate up to two variations]
    Q --> A[Search original or reuse initial candidates]
    Var --> B[Search variation 1]
    Var --> C[Search variation 2]
    A --> R[fuse_document_rankings using chunk IDs]
    B --> R
    C --> R
    R --> G[ONE CandidateGroup: query is original]
    G --> Rank[Finalize optional rerank using original question]
```

All lists address the same requirement, so RRF merges them. Ranks start at 1, contribution 1/(60+rank) per list; chunk ID missing in list gets no contribution. Preserve metadata from first retrieved occurrence, add rrf_score; no average of cosine similarities from different queries. Final group limit=3; fused candidate pool 10 when reranker enabled (else 3). Invalid expansion or no distinct variations -> internal direct fallback that preserves initial candidates, not a new pipeline selection.

## Adaptive fallback (worked example)

Exact key pipeline code:

```python
plan = await self.selector.select(question)
strategy = self.factory.create(plan.strategy)
result = await strategy.retrieve(RetrievalRequest(question, plan))

if plan.strategy == "direct":
    fallback = self.selector.fallback(question, result)
    if fallback is not None:
        strategy = self.factory.create(fallback.strategy)
        result = await strategy.retrieve(
            RetrievalRequest(question, fallback, result.groups[0].candidates)
        )

return result.trace, await self.backend.finalize(result.groups)
```

`fallback` is another RetrievalPlan (or None), not a strategy instance. Its request's plan=fallback and initial_candidates=result.groups[0].candidates. The result here is **before final reranking**. Only initial direct in auto mode may escalate; one group is guaranteed by direct's contract, hence index [0]. Empty candidates trigger expansion. If min_score is configured and the maximum dense score is below it, weak retrieval triggers expansion too. Threshold is None by default; do not invent a universal cutoff.

```mermaid
sequenceDiagram
    participant P as Pipeline
    participant S as Selector
    participant F as Factory
    participant D as Direct strategy
    participant B as Search backend
    participant M as MultiQuery strategy
    participant L as LLM
    P->>S: select(original question)
    S-->>P: RetrievalPlan direct
    P->>F: create(direct)
    F-->>P: Direct strategy object
    P->>D: retrieve(request)
    D->>B: search(original, 3)
    B-->>D: raw candidates
    D-->>P: result containing one group
    P->>S: fallback(question, result)
    alt Auto + empty / configured weak similarity
        S-->>P: RetrievalPlan multi_query
        P->>F: create(multi_query)
        F-->>P: MultiQueryStrategy
        P->>M: retrieve(question, fallback plan, original candidates)
        M->>L: generate equivalent phrasings
        L-->>M: two alternatives (example)
        M->>B: search(variation 1)
        M->>B: search(variation 2)
        Note over M: Reuse original search, RRF across all lists
        M-->>P: one fused group + new trace
    else No escalation
        S-->>P: None
    end
    P->>B: finalize(result.groups)
    B-->>P: final chunks
```

One original + two alternatives = three total Qdrant searches, not four. If initial_candidates=[], still reused because code tests is not None. At most one pipeline escalation; no infinite loop.

## Shared backend finalization

`search(query, final_limit)` calls searcher(query, candidate_limit(final_limit)) in threadpool (10 if reranker on, else final_limit). It adds retrieval_query to hits. `finalize(groups)` iterates in group order. Optional reranking sends pairs (group.query, section + text) to shared CrossEncoder, selects group.limit. Otherwise slices. Dedup with unique_chunks.setdefault(chunk["chunk_id"],chunk), preserving the first selected occurrence. Rank again only after fallback completes.

| strategy | searches | groups | final capacity (before dedup) |
| --- | --- | --- | --- |
| direct | one | one | 3 |
| decomposition | up to five | one per subquery | 2 per subquery |
| multi_query | original + up to two variations | one fused | 3 |

Plan selection can add a generative call before retrieval; expansion adds another; direct forced mode bypasses planner. No parallel fan-out yet. No guarantee that returned evidence covers every topic. See [generation](14-document-rag.md).

## Extending without overengineering

To add a strategy: implement the same async retrieve interface returning trace/groups, register class, extend allowed strategy names and config, explicitly decide routing/fallback behavior, add tests. Factory constructor and backend need not change if strategy uses same search/finalization contract. E.g. future HyDE would generate hypothetical text for retrieval only, never as factual evidence; not implemented in this snapshot. Do not make production auto-selection changes until evaluated.

Tests: [test_document_retrieval.py](../../tests/test_document_retrieval.py), [test_ai_architecture.py](../../tests/test_ai_architecture.py).
