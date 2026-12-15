"""Provider-neutral LLM interface. The loop only ever sees these types.

Messages are plain dicts, translated by each backend:
  {"role": "user", "content": str}
A message may also say `"cache": True`: the caller will send everything up to and including it again, soon (a turn's next call). A
backend whose vendor bills a repeated opening as read back marks it there; any other ignores it (docs/DESIGN-prompt-cache.md).
  {"role": "assistant", "content": str, "tool_calls": [ToolCall], "raw": <opaque>}
  {"role": "tool", "results": [{"id", "name", "content", "is_error", "images": [(mime, bytes)]}]}
`raw` is whatever the backend returned in LLMResponse.raw; backends replay it
verbatim (e.g. Anthropic content blocks incl. thinking) when present.
"""
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class ToolSpec:
    name: str
    description: str
    parameters: dict  # JSON Schema object


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class Usage:
    input_tokens: int = 0     # everything sent, whether or not the vendor had it cached: what the engine's budgets count
    output_tokens: int = 0
    cache_read: int = 0       # of the input, what the vendor read back from its cache (billed at a fraction)
    cache_write: int = 0      # of the input, what the vendor kept for the calls after (billed at a premium, once)


@dataclass
class LLMResponse:
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    raw: Any = None
    tier: str = "small"       # the tier that answered (docs/DESIGN-model-tiers.md), and whether the large one failed first
    fell_back: bool = False
    unparsed: int = 0   # tool calls whose arguments the backend couldn't read (kept, with empty arguments); counted in /metrics


class UnparseableResponse(Exception):
    """The vendor answered, but not in a shape the backend can read (a body that isn't JSON, fields missing): the vendor's API may have
    changed under us. A backend raises this rather than a bare KeyError, so /metrics can count it apart from an outage."""


class LLMBackend(Protocol):
    name: str
    vision: bool  # can the model look at images in tool results?

    async def complete(
        self, system: str, messages: list[dict], tools: list[ToolSpec], max_tokens: int
    ) -> LLMResponse: ...


def assistant_message(resp: LLMResponse) -> dict:
    return {"role": "assistant", "content": resp.text, "tool_calls": resp.tool_calls, "raw": resp.raw}
