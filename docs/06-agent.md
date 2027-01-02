# 6. Shopping agent with LangChain and LangGraph

Our agent uses the LLM to choose tools. Python still validates arguments,
authenticates users and calls the existing catalog and order services.

## Code flow

```mermaid
flowchart TD
    U[Customer request] --> M[LLM]
    M -->|No tool calls| F[Final answer]
    M -->|Tool calls| T[Native tool execution]
    T -->|Read result| M
    T -->|Cart or order action| P[Build live preview]
    P --> H[Interrupt and wait for approval]
    H -->|Approve| E[Recheck and execute]
    E --> M
    H -->|Reject| F
```

`create_agent(model, tools, middleware, checkpointer, store)` builds the
model/tool loop for us. We no longer have our own ToolRegistry, ToolExecutor,
model node, tools node, or routing functions.

- `app/main.py`: creates the agent once at startup with the SQLite saver and store.
- `app/ai/agent/graph.py`: supplies the model, native tools and middleware.
- `app/ai/agent/tools/`: ordinary functions decorated with `@tool`. Each tool calls the existing services.
- `app/ai/agent/context.py`: authenticated user ID, database services and other request dependencies.
- `app/ai/agent/middleware.py`: application-specific limits, safe errors, citation checks, SQL session protection and visible history.
- `app/ai/agent/service.py`: invokes or resumes the compiled agent.
- `app/ai/memory/service.py`: conversation ownership and one-use approval claims.

For example, `get_product_stock(product_id, runtime)` receives the product ID
from the LLM. LangChain injects ToolRuntime so the function can use
`runtime.context.catalog`. The model cannot provide the runtime or user ID.
The same Pydantic search schema is reused with a hidden runtime field.

The native agent decides which tool to use next from the results. No custom
ReAct loop is needed. ToolNode can run tools concurrently, but our middleware
serializes access to the request's shared SQL session. The five outer model-call
and eight tool-call limits apply to the entire turn, including after approvals.

## Persistent approval

Read tools: search_products, get_product_stock, search_policy, view_cart,
order_history, get_order_status. Preference tools use LangGraph Store.
Cart/order writes: add_to_cart, remove_from_cart, place_order, cancel_order.
No admin tools. Checkout is cash on delivery only.

For mutations, the tool creates the actual backend preview and calls LangGraph
`interrupt(preview)`. Generic HumanInTheLoopMiddleware can pause a tool by
name, but we need to show the real price/cart/address and revalidate it on
resume. The existing SQL claim prevents duplicate approvals.

1. Authorize in Swagger with a disposable dev account.
2. POST /api/v1/ai/agent:

```json
{"message": "Find an HP laptop under 80000 for machine learning and place an order using address ID 1"}
```

Use your real test address ID. Begin with an empty cart, because checkout
uses the entire cart. The agent should search, select a product and propose
adding it. Inspect outcome awaiting_approval and approval.preview.

3. POST /api/v1/ai/conversations/{conversation_id}/approval:

```json
{"approval_id": "copy the returned approval_id", "approve": true}
```

4. The tool executes only the approved add. The agent gets its result and may
   request checkout. Review the NEW approval ID, full cart, total and address.
5. Submit the second approval with the same conversation ID. The real order
   service creates the order only after the second confirmation.

You can reject either action using false. The same approval ID cannot be used
twice, and a normal chat message saying yes cannot approve any action.
GET the approval URL to recover the current preview. If the preview changes,
the tool refuses the old approval. The agent may ask for missing information,
or choose different valid tools; the example is not a hard-coded workflow.
A model can still choose incorrectly, so inspect its proposed action.

```mermaid
sequenceDiagram
    actor U as Customer
    participant API as FastAPI
    participant G as Native agent
    participant SQL as Business database
    U->>API: Search and place order
    API->>G: ainvoke with authenticated context
    G-->>API: Interrupt with cart preview
    API->>SQL: Save pending approval
    API-->>U: First approval ID
    U->>API: Approve add
    API->>SQL: Claim first approval
    API->>G: Resume
    G->>SQL: Recheck and add item
    G-->>API: Interrupt with checkout preview
    API->>SQL: Replace used approval with new approval
    API-->>U: Second approval ID
    U->>API: Approve checkout
    API->>SQL: Claim second approval
    API->>G: Resume
    G->>SQL: Recheck and place order
    G-->>API: Final result
    API-->>U: Answer and confirmed actions
```

## Where memory lives

| Data | Storage |
| --- | --- |
| Conversation ID, owner and timestamps | SQL ai_conversations |
| Completed visible chat history and execution state | LangGraph SqliteSaver |
| One-use approval claim | SQL ai_pending_approvals |
| Long-term preferences across conversations | LangGraph SqliteStore |

The SQL conversation ID is the graph thread ID. A second question in the same
conversation uses the same ID. SqliteSaver keeps checkpoints instead of
deleting them after each answer. SqliteStore and SqliteSaver use one AI SQLite
file, with different internal tables created by LangGraph.

SQL still checks ownership before any graph read or write. The authenticated
user and services are injected into the graph on every request, not saved
as state.

An SQL active_run_id blocks overlapping requests to the same thread.
A process crash can leave a busy claim or a claimed approval. Do not
automatically replay it: inspect the last checkpoint and actual cart/order
state first. Recovery of these uncertain claims remains a manual admin
operation. Production would need reconciliation and a retention policy.
The model can still make unsupported claims; tool results are the source
of truth.

### Shared product search code

```mermaid
flowchart TD
    A["Product RAG query rewriting"] --> C["ProductSearchRequest"]
    B["Agent tool arguments"] --> C
    C --> D["get_product_retriever"]
    D --> E["SQL filters then hybrid search"]
    E --> F["Optional reranking"]
    F --> G["Product data"]
    G --> H["Product RAG answer"]
    G --> I["Agent tool result"]
```

The LLM produces the search arguments; Pydantic validates them. The agent does not make a separate query-rewriting LLM call. Both AI paths use the same retrieval choice, controlled by PRODUCT_RAG_USE_RERANKER (false by default). Neither search tool generates a separate answer.

The tool and every product retriever use the same ProductSearchRequest. Limit defaults to five and can be set from 1 to 50. Reranking makes a copy with a larger candidate limit and returns at most the original requested count. A larger requested result count increases the LLM context size.

### Product attributes

The search_products tool accepts optional `attributes`, a dictionary of
required attribute names and values. For "medium navy T-shirt", the expected
arguments include query="T-shirt" and attributes={"Size":"M","Color":"Navy"}.
The catalog repository enforces every supplied filter in SQL before retrieval.
No new LLM call is needed. Missing matching products must not cause the agent
to silently relax the requirements. See [AI search](03-ai-search.md).

### Policy retrieval tool

`search_policy(question=...)` uses DocumentRetrievalPipeline, which already
handles direct, decomposition, multi-query, HyDE and optional reranking
according to the existing document retrieval settings. Only actual retrieved
chunks are returned; generated hypotheses and retrieval queries are not
policy evidence. Citation IDs use chunk IDs so multiple calls do not reuse S1
for different sources.

The agent creates the final answer. The standalone DocumentRAGService still
supports its own answer generation, corrective evidence evaluation and
answer verification; the agent's policy tool does not run those stages.
The policy tool does not look up a customer's live order status.

Try "Find an HP laptop under 80000 and tell me its return period." The agent
can call search_products and search_policy in one request. The iterations
field counts outer agent LLM calls, not additional planner/expansion calls
inside the document retrieval pipeline. Use direct retrieval to avoid
planner calls; optional reranking still follows its existing setting.
### Citation guard

After the LLM returns its final answer, the agent collects the source IDs from
all successful search_policy calls and checks bracketed citations against them.

- A reference to a retrieved ID passes.
- A made-up or malformed bracketed citation fails. The agent returns a safe
  message with outcome=invalid_citation instead of that answer.
- An answer without a citation is allowed (for example, a greeting).

The check uses Python, not another LLM. It does not check whether a real source
supports a claim or whether all policy claims are cited. It only recognizes our
bracketed citation format, so unbracketed references can escape this check.
The whole answer is withheld on failure, even if part of it was correct.
Unsupported operations remain unavailable in the native tool list; the prompt
also asks the model not to claim or promise them.

## Evaluate the agent

Run one case first with the local server running:

```powershell
python -m evaluation.evaluate_agent --login --case mixed
```

See [Testing](05-testing.md) for the full benchmark and how to read its report.

## Short-term conversation memory

Every call to the agent still creates a new AgentState. Now SQL stores the
customer's messages and the final answers so a follow-up request can continue
the conversation.

First run `alembic upgrade head` to create the two new tables. No Qdrant
reindex or extra LLM is needed.

### Try it in Swagger

Call POST /api/v1/ai/agent with:

```json
{"message": "Find an HP laptop under 80000"}
```

The response now has a conversation_id. Copy that value and call the same
endpoint again:

```json
{"conversation_id": "COPY_THE_UUID_FROM_THE_FIRST_RESPONSE", "message": "How much RAM does it have?"}
```

Omit conversation_id to start a new chat. Each call without an ID creates an
independent conversation, so the existing evaluation script still runs
independent test questions.

| Endpoint (under /api/v1/ai) | Job |
| --- | --- |
| POST /agent | Start or continue a conversation |
| GET /conversations | List your most recent conversations |
| GET /conversations/{conversation_id}/messages | Read your saved messages; latest 20 by default |
| DELETE /conversations/{conversation_id} | Permanently remove that conversation and its saved messages from the app database |

Use limit (1–100) and before_id (the oldest message ID of the previous page)
to read earlier history. Each page is returned oldest-first.

### What happens internally?

```mermaid
sequenceDiagram
    actor U as Customer
    participant R as AI router
    participant M as ConversationService
    participant D as ConversationRepository
    participant A as AgentService
    participant L as Ollama
    U->>R: Message and optional conversation ID
    R->>M: Authenticated user ID and request
    M->>D: Verify owner and claim conversation
    M->>A: Read graph history using conversation ID
    M->>A: Question and recent visible history
    A->>L: System prompt, history, question and tools
    L-->>A: Tool calls or final answer
    A->>A: After-agent middleware saves question and final answer to state
    A-->>M: Final response
    M->>D: Release claim and update timestamps
    M-->>R: Answer and conversation ID
    R-->>U: Response
```

The SQL table ai_conversations owns conversation IDs. The active_run_id
is a short database claim that prevents two requests from writing to the
same thread at once. An overlapping request returns 409.

The main files are:
- app/ai/memory/repository.py: checks SQL ownership and claims.
- app/ai/memory/service.py: loads history from the checkpoint and manages a turn.
- app/ai/agent/service.py: uses the same thread ID in ainvoke.
- app/ai/agent/middleware.py: after_agent saves the final visible answer.

AGENT_HISTORY_TURNS defaults to 5. Only the last five completed user/
assistant pairs are sent to the LLM with the new question. A zero window
sends no old messages. State has two separate fields:

- messages: working context for this run (system, user, AI and tool messages).
- history: full visible transcript used by the message history endpoint.

The after_agent middleware records the current question and final answer in history,
and clears the working messages. Older checkpoint snapshots may still
contain tool results and rejected drafts; they are not replayed into the
next LLM request. Deleting the conversation deletes its checkpoints as well
as legacy SQL rows. The old ai_conversation_messages table is read only
for migration. See [Memory upgrade](01-setup.md#memory-upgrade).

The window is a turn count, not a token budget. Long messages can still
exceed a model's context window. Checkpoints can grow with long chats;
this learning project has no automatic checkpoint retention or account-wide
erasure yet.

## Long-term semantic memory

AsyncSqliteStore stores long-term preferences under the namespace
("users", str(user_id), "preferences"). The key identifies one preference;
the value contains its text and metadata. LangGraph creates the embeddings
and searches its SQLite vector table using the existing MiniLM model.
The authenticated user ID is bound to the memory tools by the backend.
The SQL business database and product/policy Qdrant indexes remain unchanged.

Three new tools are available:

| Tool | Job |
| --- | --- |
| save_memory(key, value) | Save a preference or replace its value |
| search_memory(query, limit) | Find the customer's preferences by meaning |
| forget_memory(key) | Delete a saved preference |

All three tools are available in every authenticated chat. The LLM decides
whether to save a clearly lasting preference, recall relevant memory, or
forget an explicitly requested preference. There is no extra extraction call
or automatic memory search on every message. Ordinary follow-ups use checkpoint
conversation history. Temporary shopping requirements are not meant to be saved.

### Try it

Call POST /api/v1/ai/agent with:

```json
{"message": "I always prefer HP laptops."}
```

Check that save_memory succeeded. The memory key should be
preferred_laptop_brand and its value should be HP. Open
GET /api/v1/ai/memories to inspect saved preferences.

Start a new chat without a conversation_id:

```json
{"message": "Which laptop brand do I prefer?"}
```

The agent should call search_memory, then answer using the result. To update,
send "Actually, I prefer Dell laptops now". Check the stored key and value
again. To forget, ask "Forget my preferred laptop brand".
If the model fails to forget, use DELETE /api/v1/ai/memories/preferred_laptop_brand
directly. Both direct memory endpoints are authenticated; listing is limited
to 100 records.

### What calls what?

```mermaid
sequenceDiagram
    actor U as Customer
    participant R as AI router
    participant A as AgentService
    participant L as Ollama
    participant E as Native tool execution
    participant T as Memory tool
    participant S as SemanticMemoryStore
    participant Q as AsyncSqliteStore
    U->>R: Message and access token
    R->>R: Inject authenticated user ID in context
    R->>A: Run the agent through ConversationService
    A->>L: Messages and available tools
    L-->>A: save_memory with key and value
    A->>E: Requested tool call
    E->>T: Validated arguments
    T->>S: Save using authenticated user ID
    S->>Q: aput namespace, key and value
    Q->>Q: Generate embedding with shared MiniLM
    Q-->>S: Success
    S-->>T: Stored memory
    T-->>E: Result
    E-->>A: Tool result
    A->>L: Messages with tool result
    L-->>A: Final answer
    A-->>R: Response through ConversationService
    R-->>U: Answer and trace
```

The namespace contains the authenticated user ID. Saving HP and then Dell
with the same key replaces one record. LangGraph generates a new vector from
the key plus value when the record changes. Semantic search is scoped to the
user's namespace; the UUID5 memory ID is kept only for API compatibility.

Main files:
- app/ai/memory/semantic_store.py: small async adapter for LangGraph Store.
- app/ai/agent/tools/memory.py: validated tools using the shared store.
- scripts/migrate_preferences.py: one-time import from legacy Qdrant.

### Limits

- A different preference key can create another record. The prompt asks the
  agent to reuse the same key; it is not automatic semantic deduplication.
- Python enforces ownership and argument validation, but whether a preference
  is lasting, appropriate and actually stated depends on the model following
  its instructions. The agent may make unwanted writes or deletions if it
  chooses the wrong tool. Review saved memories and use direct deletion if
  needed. Do not store sensitive data in this prototype.
- Search returns the top matches, not guaranteed relevant facts. The model
  must ignore irrelevant or outdated preferences.
- Forget deletes the active store record and its vector, not old chat messages,
  checkpoint snapshots or legacy backups. A continuing chat may still mention
  a historic preference. Deleting a conversation does not delete preferences.
  The old Qdrant collection is no longer searched. Remove legacy backups only
  after you have verified the upgrade and no longer need rollback.
- Memory writes happen separately from the SQL conversation transaction.
  A successful memory write may remain even if the answer later fails.
- Changing the embedding model requires a planned re-embedding migration.
  Model-name filtering excludes older records from semantic queries; changing
  vector dimensions without rebuilding is not supported.
