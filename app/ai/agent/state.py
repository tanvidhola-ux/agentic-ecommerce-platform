from dataclasses import dataclass, field


@dataclass
class AgentState:
    messages: list[dict] = field(default_factory=list)
    iterations: int = 0
    tool_calls: list[dict] = field(default_factory=list)
