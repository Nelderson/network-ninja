"""Claude (cloud) provider: a manual tool-use loop on the Messages API.

A manual loop (rather than the SDK tool runner) keeps every tool call in our hands,
which is what lets the advise-then-confirm model hold.
"""
import logging
import os

import anthropic

from ..tools import Tool
from .base import ProviderError, ToolExecutor

log = logging.getLogger(__name__)

MAX_TURNS = 25


class AnthropicProvider:
    name = "anthropic"

    def __init__(self, model: str, client: "anthropic.Anthropic | None" = None):
        if client is None and not os.environ.get("ANTHROPIC_API_KEY"):
            raise ProviderError("No ANTHROPIC_API_KEY set. Add it to .env, then "
                                "`docker compose up -d` to apply.")
        self.client = client or anthropic.Anthropic()
        self.model = model

    def run(self, system: str, prompt: str, tools: list[Tool], execute: ToolExecutor,
            effort: str = "medium") -> str:
        tool_defs = [
            {"name": t.name, "description": t.description, "input_schema": t.input_schema,
             "eager_input_streaming": True}
            for t in tools
        ]
        messages: list[dict] = [{"role": "user", "content": prompt}]

        for _ in range(MAX_TURNS):
            try:
                with self.client.beta.messages.stream(
                    model=self.model,
                    max_tokens=32000,
                    system=system,
                    tools=tool_defs,
                    messages=messages,
                    thinking={"type": "adaptive"},
                    output_config={"effort": effort},
                    cache_control={"type": "ephemeral"},
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                ) as stream:
                    response = stream.get_final_message()
            except anthropic.AuthenticationError as e:
                raise ProviderError("Anthropic rejected the API key. Check ANTHROPIC_API_KEY in .env.") from e
            except anthropic.RateLimitError as e:
                raise ProviderError("Rate limited by the Anthropic API; try again shortly.") from e
            except anthropic.APIStatusError as e:
                raise ProviderError(f"Anthropic API error {e.status_code}: {e.message}") from e
            except anthropic.APIConnectionError as e:
                raise ProviderError("Couldn't reach the Anthropic API. Is the internet up?") from e

            if response.stop_reason == "refusal":
                return "The model declined to answer this request."

            messages.append({"role": "assistant", "content": response.content})

            if response.stop_reason == "pause_turn":
                continue
            if response.stop_reason == "max_tokens":
                # Tool inputs may be truncated; don't run them.
                return _text(response) or "The answer ran past the length limit; try a narrower question."

            tool_uses = [b for b in response.content if b.type == "tool_use"]
            if not tool_uses:
                return _text(response)

            results = []
            for block in tool_uses:
                log.info("tool %s %s", block.name, block.input)
                content, is_error = execute(block.name, block.input)
                results.append({"type": "tool_result", "tool_use_id": block.id,
                                "content": content, "is_error": is_error})
            messages.append({"role": "user", "content": results})

        return "Stopped after too many tool calls without reaching an answer."


def _text(response) -> str:
    return "\n".join(b.text for b in response.content if b.type == "text").strip()
