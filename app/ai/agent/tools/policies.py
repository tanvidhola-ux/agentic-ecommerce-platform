"""Expose real policy evidence, not an inner generated RAG answer."""
from pydantic import BaseModel, ConfigDict, Field

from langchain.tools import tool, ToolRuntime
from app.ai.agent.context import runtime_schema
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


@tool(args_schema=runtime_schema(PolicyArguments))
async def search_policy(question: str, runtime: ToolRuntime) -> dict:
    """Retrieve actual store policy excerpts for a focused question. Not live order status. Never invent policy."""
    return await PolicyTools(runtime.context.llm).search_policy(question)
