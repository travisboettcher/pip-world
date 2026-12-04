"""/healthz's report (app/health.py): up is not enough; is each agent's loop still ticking when it should, given that it may be
asleep, resting, busy, in a talk or woken only on demand?"""
import time
from types import SimpleNamespace

from app import health
from app.config import Settings
from app.llm.fake import FakeBackend
from app.loop import Agent
from app.pacing import get_policy
from app.state import State

GRACE = 600


def make(tmp_path, name="t.db", world=None, **kw):
    s = Settings(db_path=str(tmp_path / name), world_db_path=str(tmp_path / "world.db"), persona_path="/x", heartbeat_seconds=300, **kw)
    return Agent(s, State(s), FakeBackend(), get_policy(s), world=world)


def ticked(agent, at):
    agent.last_tick = agent.last_tick_done = at
    return agent


def test_an_agent_that_ticked_on_time_is_ok(tmp_path):
    a = make(tmp_path)
    a.started = 999_000                                          # (the times are made up: 1970-01-12)
    ticked(a, 1_000_000)
    r = health.report(a.world, now=1_000_000 + 300 + GRACE, grace=GRACE)                  # due at +300, the grace not yet spent
    assert r["ok"] is True and r["status"] == "ok"
    assert r["last_tick_at"] == "1970-01-12T13:46:40+00:00" and r["last_tick_age"] == 900
    assert r["agents"] == [{"key": a.identity.key, "status": "ok", "last_tick_at": "1970-01-12T13:46:40+00:00",
                            "next_tick_due": "1970-01-12T13:51:40+00:00", "waiting_for": "timer"}]


def test_an_agent_past_its_tick_and_the_grace_is_overdue(tmp_path):
    a = make(tmp_path)
    t = ticked(a, a.started + 10).last_tick
    r = health.report(a.world, now=t + 300 + GRACE + 1, grace=GRACE)
    assert r["ok"] is True                                       # still up: a restart would not make it think
    assert r["status"] == "overdue" and r["agents"][0]["status"] == "overdue"


def test_an_agent_asleep_past_its_heartbeat_is_not_overdue(tmp_path):
    a = ticked(make(tmp_path), time.time())
    a.state.update_agent(activity="sleeping")
    a.state.set_meta(sleep_until=a.last_tick + 8 * 3600)
    r = health.report(a.world, now=a.last_tick + 2 * 3600, grace=GRACE)
    assert r["status"] == "ok" and r["agents"][0]["waiting_for"] == "asleep"
    assert health.report(a.world, now=a.last_tick + 8 * 3600 + GRACE + 1, grace=GRACE)["status"] == "overdue"   # but not waking is


def test_with_no_timer_nothing_is_overdue(tmp_path):
    a = make(tmp_path, pacing="manual")
    t = ticked(a, a.started + 10).last_tick
    r = health.report(a.world, now=t + 30 * 86400, grace=GRACE)
    assert r["status"] == "ok" and r["agents"][0]["next_tick_due"] is None and r["agents"][0]["waiting_for"] == "on_demand"


def test_before_the_first_tick_there_is_no_last_tick(tmp_path):
    a = make(tmp_path)
    r = health.report(a.world, now=a.started + 1, grace=GRACE)
    assert r["status"] == "ok" and r["last_tick_at"] is None and r["last_tick_age"] is None
    assert health.report(a.world, now=a.started + GRACE + 1, grace=GRACE)["status"] == "overdue"     # its first tick never came


def test_one_overdue_agent_makes_the_world_overdue_and_the_latest_tick_counts(tmp_path):
    a = make(tmp_path)
    t = ticked(a, a.started + 10).last_tick
    b = ticked(make(tmp_path, "b.db", world=a.world), t + 3600)
    r = health.report(a.world, now=t + 3600 + 60, grace=GRACE)
    assert [x["status"] for x in r["agents"]] == ["overdue", "ok"] and r["status"] == "overdue"
    assert r["last_tick_age"] == 60 and r["agents"][1]["key"] == b.identity.key


def test_the_public_report_leaves_out_each_agent(tmp_path):
    a = make(tmp_path)
    t = ticked(a, a.started + 10).last_tick
    r = health.report(a.world, now=t + 10, grace=GRACE)
    assert health.public(r) == {"ok": True, "status": "ok", "last_tick_at": r["last_tick_at"], "last_tick_age": 10}
    assert "agents" in r                                         # the owner's report is untouched


def test_a_report_that_cannot_be_made_says_unknown_but_up(caplog):
    broken = SimpleNamespace(agents=None)
    assert health.safe_report(broken, now=0, grace=GRACE) == {"ok": True, "status": "unknown"}
    assert [(r.levelname, r.getMessage(), r.exc_info is not None) for r in caplog.records] == \
        [("ERROR", "health report failed", True)]                         # a real failure is worth its traceback


def test_before_the_world_is_built_it_is_starting_and_quiet(caplog):
    """The container's healthcheck asks every 2 s while the app starts: that is expected, not an error to log each time."""
    assert health.safe_report(None, now=0, grace=GRACE) == {"ok": True, "status": "starting"}
    assert caplog.records == []


def test_the_grace_comes_from_the_environment(monkeypatch):
    assert Settings.from_env().tick_overdue_seconds == 900
    monkeypatch.setenv("TICK_OVERDUE_SECONDS", "1200")
    assert Settings.from_env().tick_overdue_seconds == 1200
