"""Agent._sleep and Agent.tick (app/loop.py): a forced wake is forced once, an event right after a tick waits out the minimum
interval, and the reason for a wake reaches the agent. Each was a surviving mutant (docs/BACKLOG-test-lattice.md)."""
import asyncio
import time

import pytest

from tests.test_agent import make


@pytest.mark.asyncio
async def test_a_forced_wake_is_forced_once(tmp_path):
    s, st, backend, agent = make(tmp_path)
    agent.request_wake(force=True)
    assert await asyncio.wait_for(agent._sleep(), timeout=3) == "forced"
    agent.request_wake()                                                  # the next one is an ordinary event again
    assert await asyncio.wait_for(agent._sleep(), timeout=3) == "event"


@pytest.mark.asyncio
async def test_an_event_just_after_a_tick_waits_out_the_minimum_interval(tmp_path):
    s, st, backend, agent = make(tmp_path)
    agent.s.min_tick_interval = 0.4
    agent.last_tick = time.time()
    agent.request_wake()
    t0 = time.monotonic()
    assert await asyncio.wait_for(agent._sleep(), timeout=3) == "event"
    assert 0.35 <= time.monotonic() - t0 < 2                              # held back, but not until the heartbeat


@pytest.mark.asyncio
async def test_an_event_long_after_the_last_tick_wakes_at_once(tmp_path):
    s, st, backend, agent = make(tmp_path)
    agent.s.min_tick_interval = 0.4
    agent.last_tick = time.time() - 60
    agent.request_wake()
    t0 = time.monotonic()
    assert await asyncio.wait_for(agent._sleep(), timeout=3) == "event"
    assert time.monotonic() - t0 < 0.3


@pytest.mark.asyncio
async def test_the_agent_is_told_why_it_woke(tmp_path):
    s, st, backend, agent = make(tmp_path)
    await agent.tick("event")
    assert "Woke because: event" in str(backend.calls[0]["messages"][0]["content"])
