import base64

from anthropic import AsyncAnthropic

from ..config import Settings
from .base import LLMResponse, ToolCall, ToolSpec, UnparseableResponse, Usage


# Prompt caching (docs/DESIGN-prompt-cache.md). The tools and the system prompt are an agent's on every turn, turns a quarter of an hour
# apart, so they are kept an hour; a turn's own messages are sent again within seconds, so a few minutes will do. Longer-lived marks
# must come first in a request, which is the order these are in.
STABLE, SOON = {"type": "ephemeral", "ttl": "1h"}, {"type": "ephemeral"}


def _marked(m: dict) -> dict:
    """An API message with a cache mark on its last block."""
    blocks = m["content"] if isinstance(m["content"], list) else [{"type": "text", "text": m["content"]}]
    return {**m, "content": blocks[:-1] + [{**blocks[-1], "cache_control": SOON}]}


def _to_api(m: dict) -> dict:
    if m["role"] == "assistant":
        if m.get("raw") is not None:
            return {"role": "assistant", "content": m["raw"]}  # replay blocks verbatim (incl. thinking)
        blocks = [{"type": "text", "text": m["content"]}] if m.get("content") else []
        blocks += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments}
                   for c in m.get("tool_calls", [])]
        return {"role": "assistant", "content": blocks}
    if m["role"] == "tool":  # all results of one assistant turn go in a single user message
        return {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": r["id"], "content": _result_content(r),
             **({"is_error": True} if r.get("is_error") else {})}
            for r in m["results"]
        ]}
    return {"role": m["role"], "content": m["content"]}


def _result_content(r: dict):
    """A tool result is text, or text plus pictures (the model looks at them in this turn)."""
    if not r.get("images"):
        return r["content"]
    return [{"type": "text", "text": r["content"]}] + [
        {"type": "image", "source": {"type": "base64", "media_type": mime, "data": base64.b64encode(data).decode()}}
        for mime, data in r["images"]]


class AnthropicBackend:
    name = "anthropic"

    def __init__(self, s: Settings):
        self.model = s.llm_model
        self.vision = s.llm_vision != "0"  # Claude models read images
        self.effort = s.llm_effort
        self.cache = s.llm_cache != "off"
        # Reads ANTHROPIC_API_KEY from the environment unless LLM_API_KEY is set.
        self.client = AsyncAnthropic(api_key=s.llm_api_key or None)

    async def complete(self, system, messages, tools: list[ToolSpec], max_tokens) -> LLMResponse:
        kwargs = {}
        if self.effort:
            kwargs["extra_body"] = {"output_config": {"effort": self.effort}}
        sent = [_to_api(m) for m in messages]
        specs: list[dict] = [{"name": t.name, "description": t.description, "input_schema": t.parameters} for t in tools]
        if self.cache:
            if specs:
                specs[-1]["cache_control"] = STABLE
            system = [{"type": "text", "text": system, "cache_control": STABLE}]
            last = max((i for i, m in enumerate(messages) if m.get("cache")), default=None)    # one mark reads back all before it
            if last is not None:
                sent[last] = _marked(sent[last])
        request = dict(model=self.model, max_tokens=max_tokens, system=system, messages=sent, tools=specs, **kwargs)
        try:
            return _read(await self.client.messages.create(**request))
        except (ValueError, KeyError, IndexError, TypeError, AttributeError) as e:      # an answer not in the shape the SDK knows
            raise UnparseableResponse(f"{type(e).__name__}: {e}") from e


def _read(resp) -> LLMResponse:
    text, calls = [], []
    for block in resp.content:
        if block.type == "text":
            text.append(block.text)
        elif block.type == "tool_use":
            calls.append(ToolCall(block.id, block.name, dict(block.input)))
    return LLMResponse(
        text="".join(text).strip(),
        tool_calls=calls,
        usage=_usage(resp.usage),
        raw=resp.content,
    )


def _usage(u) -> Usage:
    """The vendor's `input_tokens` leaves out what it cached; the engine counts everything sent, and the cached parts beside it."""
    read, written = (getattr(u, "cache_read_input_tokens", 0) or 0), (getattr(u, "cache_creation_input_tokens", 0) or 0)
    return Usage(u.input_tokens + read + written, u.output_tokens, read, written)
