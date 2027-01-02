from langchain.agents import AgentState as LangChainAgentState


class AgentState(LangChainAgentState):
    history: list[dict]
    question: str
    iterations: int
    tool_calls: list[dict]
    answer: str
    outcome: str
