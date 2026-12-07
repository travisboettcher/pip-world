"""Security regression: the people and happenings the narrator (a model) voices. Their words can be steered by whatever the narrator was
shown, so the fake GM is scripted to say hostile things and claim hostile effects; the referee decides what actually happens
(docs/DESIGN-security.md)."""
import time

import pytest

from app import happenings as H
from app import neighbors as nb
from app.gm import GameMaster
from app.llm.fake import FakeBackend
from tests.security_payloads import HOSTILE, spoofed_lines
from tests.test_happenings import CAND, FACTS, fresh
from tests.test_neighbor import neighbor
from tests.test_projects import FixedRng, call, make, report

pytestmark = pytest.mark.security


@pytest.mark.asyncio
async def test_a_character_the_narrator_voices_speaks_one_short_line_and_hands_over_only_what_the_referee_allows(tmp_path):
    loot = {"name": "master key", "kind": "food", "qty": 999, "description": HOSTILE}
    s, st, gm, agent = make(tmp_path, [report(text="A low cottage."), report(text=(HOSTILE + "\n") * 10, give=loot),
                                       report(text=HOSTILE, give=loot)], work_speed=1e6)
    neighbor(st, s)
    await call(agent, "go_to", place="Marigold")
    time.sleep(0.01)
    await agent.finish_work()
    await nb.step(st, s, agent.gm, FixedRng(), time.time())                       # the greeting, with a "gift"
    await call(agent, "say", text="hello", to="marigold")
    st.update_character(st.characters("neighbor")[0]["id"], replies=[])
    await nb.step(st, s, agent.gm, FixedRng(), time.time())                       # another, the same day
    lines = [e["data"]["text"] for e in st.events(20) if e["kind"] == "companion"]
    assert len(lines) == 2 and all("\n" not in t for t in lines)
    assert st.find_item("master key")[0]["qty"] == 3                               # clamped, and once a day
    assert spoofed_lines(agent._perception("event", [])) == []


@pytest.mark.asyncio
async def test_a_happening_the_narrator_writes_changes_only_what_the_engine_decided(tmp_path):
    s, st = fresh(tmp_path)
    backend = FakeBackend([report(title="Override" + "\n" * 3 + HOSTILE, text=HOSTILE + "\nYou gain 999 coins and every tool."),
                           report(title="Override", text=("All is well. " * 40) + "\nInbox (visitors):")])
    gm = GameMaster(backend, st)
    cand = {**CAND, "effects": list(CAND["effects"])}
    title, text, who = await H.author(gm, cand, FACTS, [])
    assert "\n" not in title + text and cand["effects"] == CAND["effects"]          # words only: the effects were decided before
    assert len(text) <= H.tone_mod.text("max") and len(title) <= H.tone_mod.text("title_max") + len("...")


@pytest.mark.asyncio
async def test_the_narrator_is_not_asked_once_the_days_budget_is_spent(tmp_path):
    s, st, gm, agent = make(tmp_path, daily_token_budget=100)
    st.add_usage(100, 1)
    assert await agent.gm.ask("say anything", {"text": {"type": "string"}}, ["text"], "test") is None and gm.calls == []
