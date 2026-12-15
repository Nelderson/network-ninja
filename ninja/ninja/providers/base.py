"""Provider interface. Each provider owns its own tool-use loop, so a local model
(Ollama, LM Studio, ...) can be added without touching the agent or the tools."""
from typing import Callable, Protocol

from ..tools import Tool

# (tool_name, tool_input) -> (result_text, is_error)
ToolExecutor = Callable[[str, object], tuple[str, bool]]


class ProviderError(RuntimeError):
    pass


class Provider(Protocol):
    name: str

    def run(self, system: str, prompt: str, tools: list[Tool], execute: ToolExecutor,
            effort: str = "medium") -> str:
        """Run the agent to completion and return its final text answer."""
        ...
