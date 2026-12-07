"""Gate 3's trace and log verification (docs/AUDIT-test-lattice.md), the gate's last cell: after the end-to-end tests, the axe audit, the
ZAP full scan and the load test have run against the two-world stack, its logs and its metrics agree with what happened. The engine
has no tracing (docs/DESIGN-observability.md), so "trace" here is the logs and /metrics read together:

- every line either engine logged parses as one JSON object with a time, a level, a logger and a message (LOG_FORMAT=json);
- nothing was logged at ERROR or above (ALLOWED lists what is expected, with the reason);
- /metrics: every agent's ticks were counted and none raised; no model call failed, but for what the fake model can't do; no module
  hook failed and almost none timed out (HOOK_TIMEOUTS_MAX); and the public view counted at least the refusals the tests made
  (GATE3_OUT/refusals.json, from tests/test_e2e.py).

GATE3_LOGS is `docker compose logs --no-color` of the stack (the gate3 workflow saves it); without it, and the stack (tests/gate3.py),
these are skipped."""
import json
import os
import re
from pathlib import Path

import httpx
import pytest

from tests.gate3 import WORLDS, metric, needs_stack, refusals_made

LOGS = os.environ.get("GATE3_LOGS", "")
ENGINES = {"engine": "pips-world", "ashfall-engine": "ashfall"}            # the compose services that are engines, and their worlds
SERIOUS = ("ERROR", "CRITICAL")
ALLOWED: dict[str, str] = {}                                                 # a regex an ERROR line's message may match -> why it is expected
# The fake model answers every call "...": an agent's tick takes that as its words, but the narrator, which asks for a structured report,
# gets none it can use, by construction. Any other kind (unparseable, timeout, http, connection, other) is a failure.
EXPECTED_LLM_ERRORS = {"unusable": "the fake model's \"...\" is no structured report"}
HOOK_FAILURES = ("failed", "unreachable")
# A hook has 3 s of wall time (app/sandbox.py). While ZAP attacks both worlds and k6 loads one, both worlds' hooks share the runner's one
# CPU, as deployed, so a rare timeout is that load (locally, 2026-12-06: 11 of about 1,900 runs, on a shared host at load 15). More than
# this share is a finding: the runner can't keep up.
HOOK_TIMEOUTS_MAX = 0.01

pytestmark = [pytest.mark.verify, needs_stack, pytest.mark.skipif(not LOGS, reason="no stack logs (set GATE3_LOGS)")]


def engine_lines() -> dict[str, list[str]]:
    """Each engine's lines from `docker compose logs` ("<service>-<n>  | <line>"), by world."""
    out: dict[str, list[str]] = {w: [] for w in ENGINES.values()}
    for raw in Path(LOGS).read_text().splitlines():
        m = re.match(r"^([\w.-]+?)-\d+\s+\| (.*)$", raw)
        if m and m.group(1) in ENGINES:
            out[ENGINES[m.group(1)]].append(m.group(2))
    return out


@pytest.fixture(scope="module")
def lines():
    return engine_lines()


@pytest.fixture(scope="module", params=list(WORLDS))
def scraped(request):
    owner, _ = WORLDS[request.param]
    return request.param, httpx.get(f"{owner}/metrics").text, httpx.get(f"{owner}/healthz").json()


def test_every_engine_line_is_a_json_record(lines):
    for world, logged in lines.items():
        assert len(logged) > 10, f"{world} logged almost nothing: is GATE3_LOGS the stack's?"
        for line in logged:
            try:
                record = json.loads(line)
            except ValueError:
                pytest.fail(f"{world}: not JSON: {line[:300]}")
            assert {"time", "level", "logger", "message"} <= set(record), (world, line[:300])


def test_nothing_was_logged_at_error_or_above(lines):
    bad = [(world, r["logger"], r["message"][:300], r.get("exception", "")[-500:])
           for world, logged in lines.items() for r in map(json.loads, logged)
           if r["level"] in SERIOUS and not any(re.search(rx, r["message"]) for rx in ALLOWED)]
    assert bad == []


def test_every_agent_ticked_and_no_tick_raised(scraped):
    world, text, health = scraped
    for agent in (a["key"] for a in health["agents"]):
        assert metric(text, "world_ticks_total", agent=agent, outcome="ok") >= 1, (world, agent)
    assert metric(text, "world_ticks_total", outcome="error") == 0, world


def test_no_model_call_failed_but_for_what_the_fake_model_cannot_do(scraped):
    world, text, _ = scraped
    assert metric(text, "world_llm_calls_total") > 0, world
    kinds = set(re.findall(r'^world_llm_errors_total\{[^}]*kind="(\w+)"', text, re.M))
    for kind in kinds - set(EXPECTED_LLM_ERRORS):
        assert metric(text, "world_llm_errors_total", kind=kind) == 0, (world, kind)


def test_module_hooks_ran_ok_with_almost_no_timeouts(scraped):
    world, text, _ = scraped
    ran = metric(text, "world_module_hook_calls_total")
    assert metric(text, "world_module_hook_calls_total", outcome="ok") > 0, world
    for outcome in HOOK_FAILURES:
        assert metric(text, "world_module_hook_calls_total", outcome=outcome) == 0, (world, outcome)
    assert metric(text, "world_module_hook_calls_total", outcome="timeout") <= HOOK_TIMEOUTS_MAX * ran, world


def test_the_public_view_counted_the_refusals_the_tests_made(scraped):
    world, text, _ = scraped
    made = refusals_made().get(world, 0)
    assert made > 0, f"the end-to-end tests recorded no refusals for {world} (GATE3_OUT)"
    assert metric(text, "world_public_refusals_total", reason="not_allowed") >= made
