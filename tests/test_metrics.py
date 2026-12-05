"""/metrics (app/metrics.py; docs/DESIGN-observability.md): what a scraper sees of the engine's work, on the owner host only. The
counters are the process's, so each test reads them before and after and asserts the difference."""
import asyncio
import time

import pytest
from fastapi.testclient import TestClient
from prometheus_client.parser import text_string_to_metric_families

from app import metrics
from app.config import Settings
from app.gm import GameMaster
from app.llm.base import LLMResponse, ToolCall, UnparseableResponse, Usage
from app.llm.fake import FakeBackend
from app.main import create_app

PUBLIC = {"host": "pub.example.org"}


def settings(tmp_path, **kw):
    return Settings(db_path=str(tmp_path / "t.db"), persona_path="/x", pacing="manual", public_hosts=["pub.example.org"], **kw)


def scrape(client) -> dict:
    r = client.get("/metrics")
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
    return {(s.name, tuple(sorted(s.labels.items()))): s.value
            for fam in text_string_to_metric_families(r.text) for s in fam.samples}


def value(samples: dict, name: str, **labels) -> float:
    return samples.get((name, tuple(sorted(labels.items()))), 0.0)


def local(name: str, **labels) -> float:
    return metrics.REGISTRY.get_sample_value(name, labels) or 0.0


def tick_and_scrape(client, key: str) -> dict:
    """Ask for a tick and scrape once it has finished (counted as done, whatever came of it)."""
    done = lambda m: sum(v for (n, labels), v in m.items() if n == "world_ticks_total" and ("agent", key) in labels)  # noqa: E731
    before = done(scrape(client))
    client.post("/tick")
    for _ in range(200):
        if done(after := scrape(client)) > before:
            return after
        time.sleep(0.02)
    raise AssertionError("no tick")


def test_a_tick_is_counted_with_its_call_its_tokens_and_its_tool(tmp_path):
    backend = FakeBackend([LLMResponse("hi", [ToolCall("1", "set_activity", {"activity": "idle", "description": "x"})], Usage(5, 7))])
    with TestClient(create_app(settings(tmp_path, tools=["set_activity"]), backend)) as c:
        key = c.app.state.agent.identity.key
        before = scrape(c)
        after = tick_and_scrape(c, key)

    def delta(name, **labels):
        return value(after, name, **labels) - value(before, name, **labels)
    assert delta("world_ticks_total", agent=key, reason="forced", outcome="ok") == 1
    assert delta("world_ticks_total", agent=key, reason="forced", outcome="error") == 0
    assert delta("world_tick_duration_seconds_count", agent=key) == 1
    assert delta("world_llm_calls_total", backend="fake", model="none") == 1
    assert delta("world_llm_tokens_total", backend="fake", model="none", direction="in") == 5
    assert delta("world_llm_tokens_total", backend="fake", model="none", direction="out") == 7
    assert delta("world_tool_calls_total", tool="set_activity") == 1
    assert delta("world_llm_errors_total", backend="fake", model="none", kind="unparseable") == 0


def agent(tmp_path, backend=None, **kw):
    from app.loop import Agent
    from app.pacing import get_policy
    from app.state import State
    s = Settings(db_path=str(tmp_path / "t.db"), persona_path="/x", pacing="manual", **kw)
    return Agent(s, State(s), backend or FakeBackend(), get_policy(s))


@pytest.mark.asyncio
async def test_a_failed_tick_is_counted_as_an_error_and_the_backend_error_by_kind(tmp_path):
    backend = FakeBackend()
    backend.queue(UnparseableResponse("no choices"))
    a = agent(tmp_path, backend)
    before = (local("world_ticks_total", agent=a.identity.key, reason="t", outcome="error"),
              local("world_llm_errors_total", backend="fake", model="none", kind="unparseable"),
              local("world_ticks_total", agent=a.identity.key, reason="t", outcome="ok"))
    with pytest.raises(UnparseableResponse):
        await a.tick("t")
    assert local("world_ticks_total", agent=a.identity.key, reason="t", outcome="error") == before[0] + 1
    assert local("world_ticks_total", agent=a.identity.key, reason="t", outcome="ok") == before[2]
    assert local("world_llm_errors_total", backend="fake", model="none", kind="unparseable") == before[1] + 1


@pytest.mark.asyncio
async def test_tool_calls_a_backend_could_not_read_are_counted_as_unparseable():
    backend = FakeBackend([LLMResponse("", [], Usage(1, 1), unparsed=2)])
    before = local("world_llm_errors_total", backend="fake", model="none", kind="unparseable")
    resp = await metrics.complete(backend, system="s", messages=[], tools=[], max_tokens=10)
    assert resp.unparsed == 2
    assert local("world_llm_errors_total", backend="fake", model="none", kind="unparseable") == before + 2


@pytest.mark.asyncio
async def test_a_backend_with_a_model_is_labelled_with_it():
    backend = FakeBackend([LLMResponse("", [], Usage(3, 4))])
    backend.model = "m-1"
    before = local("world_llm_tokens_total", backend="fake", model="m-1", direction="out")
    await metrics.complete(backend, system="s", messages=[], tools=[], max_tokens=10)
    assert local("world_llm_tokens_total", backend="fake", model="m-1", direction="out") == before + 4
    assert local("world_llm_call_duration_seconds_count", backend="fake") >= 1


class Status(Exception):
    status_code = 529


class Wrapped(Exception):
    def __init__(self):
        self.response = type("R", (), {"status_code": 500})()


class ReadTimeout(Exception):
    pass


class APIConnectionError(Exception):
    pass


class ConnectError(Exception):
    pass


@pytest.mark.parametrize("error,kind", [
    (UnparseableResponse("x"), "unparseable"), (TimeoutError(), "timeout"), (asyncio.TimeoutError(), "timeout"),
    (ReadTimeout(), "timeout"), (Status(), "http"), (Wrapped(), "http"), (ConnectionError(), "connection"),
    (APIConnectionError(), "connection"), (ConnectError(), "connection"), (ValueError("x"), "other"), (KeyError("x"), "other"),
])
def test_an_error_is_sorted_into_a_few_kinds_whatever_the_vendor(error, kind):
    assert metrics.error_kind(error) == kind


@pytest.mark.asyncio
async def test_a_backend_error_is_counted_and_raised():
    backend = FakeBackend()
    backend.queue(TimeoutError())
    before = (local("world_llm_errors_total", backend="fake", model="none", kind="timeout"),
              local("world_llm_calls_total", backend="fake", model="none"))
    with pytest.raises(TimeoutError):
        await metrics.complete(backend, system="s", messages=[], tools=[], max_tokens=10)
    assert local("world_llm_errors_total", backend="fake", model="none", kind="timeout") == before[0] + 1
    assert local("world_llm_calls_total", backend="fake", model="none") == before[1] + 1


@pytest.mark.asyncio
async def test_a_narrator_answer_with_no_usable_report_is_counted(tmp_path):
    from app.state import State
    s = Settings(db_path=str(tmp_path / "t.db"), persona_path="/x")
    gm = GameMaster(FakeBackend([LLMResponse("no json here", [], Usage(1, 1))]), State(s))
    before = local("world_llm_errors_total", backend="fake", model="none", kind="unusable")
    assert await gm.ask("t", {"a": {"type": "string"}}, ["a"], "test") is None
    assert local("world_llm_errors_total", backend="fake", model="none", kind="unusable") == before + 1


def test_refused_tool_calls_are_counted_by_tool_and_reason(tmp_path):
    backend = FakeBackend([LLMResponse("", [ToolCall("1", "no_such_tool", {})], Usage(1, 1))])
    with TestClient(create_app(settings(tmp_path, tools=["set_activity"]), backend)) as c:
        before = scrape(c)
        after = tick_and_scrape(c, c.app.state.agent.identity.key)
    assert value(after, "world_tool_refusals_total", tool="unknown", reason="unknown_tool") - \
        value(before, "world_tool_refusals_total", tool="unknown", reason="unknown_tool") == 1
    assert value(after, "world_tool_calls_total", tool="unknown") - value(before, "world_tool_calls_total", tool="unknown") == 1
    assert ("world_tool_calls_total", (("tool", "no_such_tool"),)) not in after                 # a model's made-up name is no label


@pytest.mark.asyncio
async def test_tool_refusals_name_why(tmp_path):
    a = agent(tmp_path, tools=["set_activity"])

    async def broken(ctx, args):
        raise RuntimeError("x")
    a.tools = {**a.tools, "set_activity": (a.tools["set_activity"][0], broken)}
    before = {r: local("world_tool_refusals_total", tool="set_activity", reason=r) for r in ("error", "too_many", "not_allowed")}
    assert (await a._run_tool(ToolCall("1", "set_activity", {}), 0))["is_error"]
    assert (await a._run_tool(ToolCall("1", "set_activity", {}), 99))["is_error"]
    assert local("world_tool_refusals_total", tool="set_activity", reason="error") == before["error"] + 1
    assert local("world_tool_refusals_total", tool="set_activity", reason="too_many") == before["too_many"] + 1


class Runner:
    def __init__(self, res):
        self.res = res

    async def run(self, source, hook, ctx):
        return self.res


@pytest.mark.asyncio
@pytest.mark.parametrize("res,outcome", [
    ({"ok": True, "result": {}}, "ok"), ({"ok": True, "missing": True}, "missing"), ({"ok": False, "error": "x"}, "failed"),
    ({"ok": False, "error": "slow", "timeout": True}, "timeout"), ({"ok": False, "error": "down", "runner_down": True}, "unreachable"),
])
async def test_a_module_hook_run_is_counted_by_its_outcome(res, outcome):
    before = local("world_module_hook_calls_total", hook="on_tick", outcome=outcome)
    assert await metrics.run_hook(Runner(res), "src", "on_tick", {"a": 1}) == res
    assert local("world_module_hook_calls_total", hook="on_tick", outcome=outcome) == before + 1


def test_each_agents_last_tick_overdue_and_spend_come_from_the_health_report(tmp_path):
    with TestClient(create_app(settings(tmp_path, daily_token_budget=1000), FakeBackend())) as c:
        a = c.app.state.world.agents[0]
        key = a.identity.key
        a.last_tick_done = 1_700_000_000.0
        a.state.add_usage(100, 20)
        m = scrape(c)
        assert value(m, "world_last_tick_timestamp_seconds", agent=key) == 1_700_000_000.0
        assert value(m, "world_tick_overdue", agent=key) == 0
        assert value(m, "world_tokens_today", agent=key) == 120
        assert value(m, "world_token_budget", agent=key) == 1000
        a.next_due = lambda: (time.time() - 10_000, "timer")                  # due long ago, past the grace
        assert value(scrape(c), "world_tick_overdue", agent=key) == 1


def test_metrics_are_the_owners_and_a_public_refusal_is_counted(tmp_path):
    with TestClient(create_app(settings(tmp_path), FakeBackend())) as c:
        before = scrape(c)
        assert c.get("/metrics", headers=PUBLIC).status_code == 404
        assert c.post("/tick", headers=PUBLIC).status_code == 404
        after = scrape(c)
        assert "/metrics" not in c.get("/openapi.json").json()["paths"]
    assert value(after, "world_public_refusals_total", reason="not_allowed") - \
        value(before, "world_public_refusals_total", reason="not_allowed") == 2


def test_too_many_public_viewers_is_counted(tmp_path):
    from app import public_view as pv
    with TestClient(create_app(settings(tmp_path), FakeBackend())) as c:
        before = local("world_public_refusals_total", reason="too_many_streams")
        c.app.state.public_streams = pv.MAX_PUBLIC_STREAMS
        assert c.get("/stream", headers=PUBLIC).status_code == 503
        assert local("world_public_refusals_total", reason="too_many_streams") == before + 1


def test_metric_names_and_labels_name_no_world():
    names = {s.name for fam in metrics.REGISTRY.collect() for s in fam.samples}
    assert names and all(n.startswith("world_") for n in names)
