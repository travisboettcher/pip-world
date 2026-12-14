import dataclasses

from ..config import Settings
from .base import LLMBackend, LLMResponse, ToolCall, ToolSpec, Usage  # noqa: F401


def _anthropic(s: Settings):
    from .anthropic_backend import AnthropicBackend
    return AnthropicBackend(s)


def _openai_compat(s: Settings):
    from .openai_compat import OpenAICompatBackend
    return OpenAICompatBackend(s)


def _fake(s: Settings):
    from .fake import FakeBackend
    return FakeBackend()


# Add a backend: write a module implementing LLMBackend and register it here.
BACKENDS = {"anthropic": _anthropic, "openai_compat": _openai_compat, "fake": _fake}


def _one(s: Settings) -> LLMBackend:
    try:
        return BACKENDS[s.llm_backend](s)
    except KeyError:
        raise ValueError(f"unknown LLM_BACKEND {s.llm_backend!r}; options: {sorted(BACKENDS)}") from None


def large_settings(s: Settings) -> Settings:
    """The large tier's settings: the same backend, address and key unless it names its own (docs/DESIGN-model-tiers.md)."""
    return dataclasses.replace(s, llm_model=s.llm_model_large, llm_effort=s.llm_effort_large or s.llm_effort,
                               llm_backend=s.llm_backend_large or s.llm_backend, llm_base_url=s.llm_base_url_large or s.llm_base_url,
                               llm_api_key=s.llm_api_key_large or s.llm_api_key)


def get_backend(s: Settings) -> LLMBackend:
    """The backend the settings name; with a large model set, a router over two of them."""
    small = _one(s)
    if not s.llm_model_large:
        return small
    from .router import Router
    return Router(small, _one(large_settings(s)), s.llm_large_for, s.llm_large_mode)
