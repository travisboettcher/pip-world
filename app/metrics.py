"""What the engine counts for /metrics (docs/DESIGN-observability.md): ticks, model calls, tools, module hooks and the public view's
refusals, in Prometheus's text format, on the owner host only.

The engine already knows these facts where they happen; this module is the one place they are counted, through a few small calls
(`complete`, `run_hook`, `tick`, `tool`, `public_refused`), so instrumenting the engine never scatters metric code through world logic.
Every name starts `world_` and names no world. Labels stay few and bounded: an agent's key, a backend and its model, a tool's name (or
"unknown" for one the model made up), a hook, a reason or an outcome; never message text, ids or anything a visitor types.

The per-agent gauges (last tick, overdue, tokens today and the budget) are read at scrape time from the health report (app/health.py)
and each agent's usage, so /metrics and /healthz never disagree.
"""
import asyncio
import time

from prometheus_client import CollectorRegistry, Counter, Histogram, generate_latest
from prometheus_client.core import GaugeMetricFamily

from . import health
from .llm import router
from .llm.base import UnparseableResponse

REGISTRY = CollectorRegistry(auto_describe=True)
CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
NO_MODEL = "none"

TICKS = Counter("world_ticks", "Ticks finished, by agent, what woke it, and whether the tick raised", ["agent", "reason", "outcome"],
                registry=REGISTRY)
TICK_SECONDS = Histogram("world_tick_duration_seconds", "How long a tick took, by agent", ["agent"], registry=REGISTRY,
                         buckets=(0.1, 0.5, 1, 2, 5, 10, 20, 30, 60, 120, 300, 600))
LLM_CALLS = Counter("world_llm_calls", "Model calls, by backend and model", ["backend", "model"], registry=REGISTRY)
LLM_ERRORS = Counter("world_llm_errors", "Model calls that failed or answered unusably, by backend, model and kind "
                     "(unparseable, unusable, timeout, http, connection, other)", ["backend", "model", "kind"], registry=REGISTRY)
LLM_TOKENS = Counter("world_llm_tokens", "Tokens sent (in) and received (out), and of those sent the ones read from (cache_read) and written to (cache_write) a prompt cache", ["backend", "model", "direction"],
                     registry=REGISTRY)
LLM_PURPOSES = Counter("world_llm_calls_by_purpose", "Model calls, by what they were for and the tier that answered (small, large)",
                       ["purpose", "tier"], registry=REGISTRY)
LLM_FALLBACKS = Counter("world_llm_fallbacks", "Calls the large tier failed and the small tier answered, by purpose", ["purpose"],
                        registry=REGISTRY)
LLM_SECONDS = Histogram("world_llm_call_duration_seconds", "How long a model call took, by backend", ["backend"], registry=REGISTRY,
                        buckets=(0.25, 0.5, 1, 2, 5, 10, 20, 30, 60, 120, 180))
TOOL_CALLS = Counter("world_tool_calls", "Tool calls the agents made, by tool", ["tool"], registry=REGISTRY)
TOOL_REFUSALS = Counter("world_tool_refusals", "Tool calls refused or failed, by tool and reason "
                        "(unknown_tool, too_many, not_allowed, error)", ["tool", "reason"], registry=REGISTRY)
HOOK_CALLS = Counter("world_module_hook_calls", "Module hook runs, by hook and outcome (ok, missing, failed, timeout, unreachable)",
                     ["hook", "outcome"], registry=REGISTRY)
PUBLIC_REFUSALS = Counter("world_public_refusals", "Requests the public view refused, by reason (not_allowed, too_many_streams)",
                          ["reason"], registry=REGISTRY)


# --- model calls -------------------------------------------------------------------------------------------------------------------
def _labels(backend) -> tuple[str, str]:
    return getattr(backend, "name", "") or "unknown", getattr(backend, "model", "") or NO_MODEL


def error_kind(e: BaseException) -> str:
    """A few kinds whatever the vendor's SDK calls them: unparseable, timeout, http (an error status), connection, other."""
    name = type(e).__name__
    if isinstance(e, UnparseableResponse):
        return "unparseable"
    if isinstance(e, (TimeoutError, asyncio.TimeoutError)) or "Timeout" in name:
        return "timeout"
    if getattr(e, "status_code", None) or getattr(getattr(e, "response", None), "status_code", None):
        return "http"
    if isinstance(e, ConnectionError) or "Connect" in name:
        return "connection"
    return "other"


async def _counted(backend, **kwargs):
    labels = _labels(backend)
    LLM_CALLS.labels(*labels).inc()
    started = time.monotonic()
    try:
        resp = await backend.complete(**kwargs)
    except Exception as e:
        LLM_ERRORS.labels(*labels, error_kind(e)).inc()
        raise
    finally:
        LLM_SECONDS.labels(labels[0]).observe(time.monotonic() - started)
    LLM_TOKENS.labels(*labels, "in").inc(resp.usage.input_tokens)
    LLM_TOKENS.labels(*labels, "out").inc(resp.usage.output_tokens)
    LLM_TOKENS.labels(*labels, "cache_read").inc(resp.usage.cache_read)        # parts of `in`, not beside it (DESIGN-prompt-cache.md)
    LLM_TOKENS.labels(*labels, "cache_write").inc(resp.usage.cache_write)
    if resp.unparsed:
        LLM_ERRORS.labels(*labels, "unparseable").inc(resp.unparsed)
    return resp


async def complete(backend, purpose: str = "", tier: str | None = None, fallback: bool = True, **kwargs):
    """backend.complete(**kwargs) on the tier the purpose (or the caller) names, counted: the call, its time, its tokens, tool calls it
    couldn't read, or the error it raised. The large tier failing is answered by the small one, once, unless the caller can't have that
    (a turn part-way through, whose earlier answers the other model can't take up). The answer says which tier gave it."""
    chosen, name = router.pick(backend, purpose, tier)
    fell = False
    try:
        resp = await _counted(chosen, **kwargs)
    except Exception:
        if name != "large" or not fallback:
            raise
        LLM_FALLBACKS.labels(_purpose(purpose)).inc()
        name, fell = "small", True
        resp = await _counted(router.small_of(backend), **kwargs)
    LLM_PURPOSES.labels(_purpose(purpose), name).inc()
    resp.tier, resp.fell_back = name, fell
    return resp


def _purpose(purpose: str) -> str:
    return purpose if purpose in router.PURPOSES else "other"


def unusable(backend) -> None:
    """The model answered, but not with the structured report it was asked for."""
    LLM_ERRORS.labels(*_labels(backend), "unusable").inc()


# --- ticks, tools, hooks, the public view ------------------------------------------------------------------------------------------
def tick(agent: str, reason: str, ok: bool, seconds: float) -> None:
    TICKS.labels(agent, reason, "ok" if ok else "error").inc()
    TICK_SECONDS.labels(agent).observe(seconds)


def tool(name: str, refused: str = "") -> None:
    """A tool call (`name` is the tool's own, or "unknown"), and why it was refused, if it was."""
    TOOL_CALLS.labels(name).inc()
    if refused:
        TOOL_REFUSALS.labels(name, refused).inc()


def hook_outcome(res: dict) -> str:
    if res.get("runner_down"):
        return "unreachable"
    if res.get("timeout"):
        return "timeout"
    if not res.get("ok"):
        return "failed"
    return "missing" if res.get("missing") else "ok"


async def run_hook(runner, source: str, hook: str, ctx: dict) -> dict:
    """runner.run(...), counted by hook and outcome."""
    res = await runner.run(source, hook, ctx)
    HOOK_CALLS.labels(hook, hook_outcome(res)).inc()
    return res


def public_refused(reason: str) -> None:
    PUBLIC_REFUSALS.labels(reason).inc()


# --- the scrape --------------------------------------------------------------------------------------------------------------------
class _Agents:
    """Each agent's last tick, whether it is overdue (the health report's verdict), its tokens today and its budget."""

    def __init__(self, world, now: float, grace: float):
        self.world, self.now, self.grace = world, now, grace

    def collect(self):
        last = GaugeMetricFamily("world_last_tick_timestamp_seconds", "When the agent's last tick finished (0: none yet)", labels=["agent"])
        overdue = GaugeMetricFamily("world_tick_overdue", "1 while the agent's tick is overdue (as /healthz says)", labels=["agent"])
        spent = GaugeMetricFamily("world_tokens_today", "Tokens the agent has spent today", labels=["agent"])
        budget = GaugeMetricFamily("world_token_budget", "The agent's daily token budget", labels=["agent"])
        for a in self.world.agents if self.world else []:
            key, used = a.identity.key, a.state.usage_today()
            last.add_metric([key], a.last_tick_done)
            overdue.add_metric([key], float(health.agent_report(a, self.now, self.grace)["status"] == "overdue"))
            spent.add_metric([key], used["total_tokens"])
            budget.add_metric([key], used["budget"])
        return [last, overdue, spent, budget]


def render(world, now: float, grace: float) -> bytes:
    """The text a scraper reads: the counters, then each agent's gauges (none while the world is still starting)."""
    agents = CollectorRegistry()
    agents.register(_Agents(world, now, grace))
    return generate_latest(REGISTRY) + generate_latest(agents)
