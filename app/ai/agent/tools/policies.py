"""Expose real policy evidence, not an inner generated RAG answer."""
from pydantic import BaseModel, ConfigDict, Field

from app.ai.agent.tools.base import Tool
from app.ai.retrieval.documents.pipeline import DocumentRetrievalPipeline


class PolicyArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)

    question: str = Field(
        min_length=1, max_length=1000,
        description="Focused question about the store's actual shipping, return, refund or other written policies.",
    )


class PolicyTools:
    def __init__(self, llm, retrieval=None):
        self.retrieval = retrieval if retrieval is not None else DocumentRetrievalPipeline(llm)

    async def search_policy(self, question: str) -> dict:
        trace, chunks = await self.retrieval.retrieve(question)
        # Use stable chunk IDs: S1/S2 would restart on each invocation and
        # could refer to different documents in the same agent execution.
        return {
            "retrieval_strategy": trace.strategy,
            "sources": [
                {
                    "citation_id": chunk["chunk_id"],
                    "source": chunk["source"],
                    "section": chunk["section"],
                    "text": chunk["text"],
                }
                for chunk in chunks
            ],
        }


def build_policy_tool(llm) -> Tool:
    handler = PolicyTools(llm)
    return Tool(
        name="search_policy",
        description=(
            "Retrieve real store policy excerpts for questions about delivery, "
            "shipping charges, returns, packaging, refunds and tracking instructions. "
            "Pass a focused policy question, not a live order-status request. "
            "The excerpts may not contain an answer; never invent policy."
        ),
        arguments=PolicyArguments,
        handler=handler.search_policy,
    )
