"""The contract between the engine and whatever runs module hooks (docs/DESIGN-modules.md, "The sandbox").

The engine calls `runner.run(source, hook, ctx)` and reads the answer (modules.call). Two runners implement it: LocalRunner (sandbox.run in
a subprocess here) and HttpRunner, which speaks JSON over a Unix socket to runner_service.py in the pip-runner container. A runner's test
module subclasses RunnerContract and provides a `harness` fixture. Both paths pass the same suite, so a protocol change one side doesn't
share fails here, named, rather than in the deployed pair.

Harness interface:
  runner                       the runner under test (has `name` and `async run(source, hook, ctx) -> dict`)
  remote                       True when there is a service behind it (the wire-level tests below run only then)
  async raw(method, path, body: bytes | None) -> (status, headers, parsed JSON)   a request straight to the service
  down() -> runner             a runner of the same kind whose service isn't there
"""
import asyncio

import pytest

TICK = "def on_tick(ctx):\n    return {'state': {'seen': ctx['n'] + 1}, 'events': [ctx['word']]}\n"


def answer_shape(res) -> None:
    """The answer the engine reads (modules.call): {"ok": True, "result": {...}} or {"ok": True, "missing": True}, or {"ok": False,
    "error": "..."} (plus "runner_down": True when nothing answered, or "timeout": True when the hook was stopped at its time or CPU limit,
    which /metrics counts apart from other failures)."""
    assert isinstance(res, dict) and isinstance(res.get("ok"), bool), res
    if res["ok"]:
        assert set(res) in ({"ok", "result"}, {"ok", "missing"}), res
        assert isinstance(res.get("result", {}), dict) and res.get("missing", True) is True
    else:
        assert set(res) <= {"ok", "error", "runner_down", "timeout"} and isinstance(res["error"], str) and res["error"], res
        assert res.get("timeout", True) is True, res


class RunnerContract:
    async def run(self, harness, source, hook="on_tick", ctx=None):
        res = await harness.runner.run(source, hook, {} if ctx is None else ctx)
        answer_shape(res)
        return res

    @pytest.mark.asyncio
    async def test_a_hook_answers_with_its_result(self, harness):
        res = await self.run(harness, TICK, ctx={"n": 2, "word": "héllo ✓", "nested": {"a": [1, 2.5, None, True]}})
        assert res == {"ok": True, "result": {"state": {"seen": 3}, "events": ["héllo ✓"]}}

    @pytest.mark.asyncio
    async def test_a_hook_that_returns_nothing_answers_an_empty_result(self, harness):
        assert await self.run(harness, "def on_tick(ctx):\n    pass\n") == {"ok": True, "result": {}}

    @pytest.mark.asyncio
    async def test_a_module_without_the_hook_says_so(self, harness):
        assert await self.run(harness, TICK, hook="on_action") == {"ok": True, "missing": True}

    @pytest.mark.asyncio
    async def test_a_hook_that_raises_says_where_and_what(self, harness):
        res = await self.run(harness, "def on_tick(ctx):\n    return {'x': 1 // ctx['zero']}\n", ctx={"zero": 0})
        assert res["ok"] is False and res["error"].startswith("line 2: ZeroDivisionError")

    @pytest.mark.asyncio
    async def test_a_hook_must_return_a_dict(self, harness):
        res = await self.run(harness, "def on_tick(ctx):\n    return [1]\n")
        assert res == {"ok": False, "error": "on_tick must return a dict (or nothing), not list"}

    @pytest.mark.asyncio
    async def test_code_the_checks_reject_never_runs(self, harness):
        res = await self.run(harness, "import os\ndef on_tick(ctx):\n    return {}\n")
        assert res["ok"] is False and res["error"].startswith("line 1: `import os` isn't allowed")

    @pytest.mark.asyncio
    async def test_only_hooks_can_be_called(self, harness):
        """A hook's name starts with on_; a runner never calls a module's other functions."""
        res = await self.run(harness, "def helper(ctx):\n    return {'x': 1}\n", hook="helper")
        assert res["ok"] is False

    @pytest.mark.asyncio
    async def test_a_hook_that_runs_too_long_is_stopped(self, harness):
        res = await self.run(harness, "def on_tick(ctx):\n    while True:\n        pass\n")
        assert res["ok"] is False and ("time" in res["error"] or "longer" in res["error"]) and res["timeout"] is True

    @pytest.mark.asyncio
    async def test_a_hook_that_takes_too_much_memory_is_stopped(self, harness):
        res = await self.run(harness, "def on_tick(ctx):\n    return {'x': 'a' * (2 ** 31)}\n")
        assert res["ok"] is False and "MemoryError" in res["error"]

    @pytest.mark.asyncio
    async def test_a_hook_that_answers_too_much_is_refused(self, harness):
        res = await self.run(harness, "def on_tick(ctx):\n    return {'x': 'a' * 70000}\n")
        assert res["ok"] is False and res["error"].startswith("it returned too much")

    @pytest.mark.asyncio
    async def test_calls_at_once_each_get_their_own_answer(self, harness):
        got = await asyncio.gather(*(harness.runner.run(TICK, "on_tick", {"n": n, "word": str(n)}) for n in range(4)))
        assert [g["result"]["state"]["seen"] for g in got] == [1, 2, 3, 4]

    # --- the wire (a service behind the runner) ---------------------------------------------------------------------------------
    @pytest.fixture
    def remote(self, harness):
        if not harness.remote:
            pytest.skip(f"{harness.runner.name}: no service behind it")
        return harness

    @pytest.mark.asyncio
    async def test_healthz_says_it_is_up(self, remote):
        status, headers, body = await remote.raw("GET", "/healthz")
        assert (status, body, headers["content-type"]) == (200, {"ok": True}, "application/json")

    @pytest.mark.asyncio
    @pytest.mark.parametrize("body", [b"{", b"[]", b'{"source": "x", "hook": "on_tick"}', b'{"source": 1, "hook": "on_tick", "ctx": {}}',
                                      b'{"source": "x", "hook": "on_tick", "ctx": []}', b'{"source": "x", "hook": "tick", "ctx": {}}'],
                             ids=["not-json", "not-an-object", "no-ctx", "source-not-text", "ctx-not-an-object", "not-a-hook"])
    async def test_a_malformed_request_is_refused_in_the_answer_shape(self, remote, body):
        status, headers, res = await remote.raw("POST", "/run", body)
        assert status == 400 and headers["content-type"] == "application/json"
        answer_shape(res)
        assert res["ok"] is False

    @pytest.mark.asyncio
    async def test_an_empty_or_unknown_request_is_refused(self, remote):
        assert (await remote.raw("POST", "/run", b""))[0] == 413
        assert (await remote.raw("GET", "/run"))[0] == 404 and (await remote.raw("POST", "/elsewhere", b"{}"))[0] == 404

    @pytest.mark.asyncio
    async def test_a_runner_with_nothing_behind_it_says_it_is_down(self, remote):
        res = await remote.down().run(TICK, "on_tick", {"n": 1, "word": "x"})
        answer_shape(res)
        assert res["ok"] is False and res["runner_down"] is True and "couldn't be reached" in res["error"]
