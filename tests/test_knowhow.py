"""Know-how that travels (docs/DESIGN-precedents.md, "Passing them on"): a page written about something the agent learned carries it,
and whoever reads the page holds it as told: a precedent of their own, with whose it was, weighed a little under what they lived."""
import asyncio
import os
import time

import pytest

from app import loop, precedents as P, tools as T, world_pack as W, writing
from app.config import Settings
from app.llm.fake import FakeBackend
from tests.test_agents import two

DAY = 86400.0
NOW = time.time()
CANE = {"situation": "bending the cane for the kite frame", "approach": "soaked the cane overnight first", "outcome": "good",
        "lesson": "wet cane bends", "subject": "kites"}
BOOK = {"writable": True}


@pytest.fixture
def world(tmp_path):
    os.makedirs(tmp_path / "data")
    s = Settings(world_pack=str(two(tmp_path)), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual",
                 tools=["say", "use_item", "recall"], reflect_hour=99, min_tick_interval=0, precedents="on")
    w = loop.build(s, FakeBackend())
    wren, ivo = w.agents
    wren.state.add_item("slate", 1, "tool", "", dict(BOOK))
    yield w
    W.set_active(W.load(Settings()))


def use(agent, **args):
    with agent.acting():
        return asyncio.run(T.REGISTRY["use_item"][1](agent.ctx, args)).text


def learned(agent, p=CANE, age_days=12.0, **kw):
    with agent.acting():
        return P.record(agent.state, "module:crafting", {**p, **kw}, None, NOW - age_days * DAY)


def pass_on(giver, taker, name="slate"):
    item = giver.state.find_item(name)[0]
    taker.state.add_item(item["name"], 1, item["kind"], item["description"], item["attrs"])
    giver.state.take_item(item["id"], 1)


def test_a_page_about_something_learned_carries_it(world):
    wren, ivo = world.agents
    learned(wren)
    learned(wren, situation="fitting the escapement", approach="filed before fitting", lesson="", subject="clocks")
    out = use(wren, item="slate", purpose="note", write="Soak the cane overnight before bending it.")
    assert out == ('you write in your slate (1 entry in it now). It carries what you learned: bending the cane for the kite frame: '
                   '"soaked the cane overnight first" went well.')
    (page,) = writing.pages(wren.state.find_item("slate")[0])
    assert page["knows"] == {**CANE, "from": "Wren"} and page["text"] == "Soak the cane overnight before bending it."


def test_a_page_about_nothing_learned_is_just_a_page(world):
    wren, ivo = world.agents
    learned(wren)
    assert use(wren, item="slate", purpose="note", write="Rain again. The cane is damp.") == "you write in your slate (1 entry in it now)"
    assert "knows" not in writing.pages(wren.state.find_item("slate")[0])[0]


def test_the_page_carries_the_one_most_like_what_was_written_and_the_newer_of_equals(world):
    wren, ivo = world.agents
    learned(wren, approach="soaked the cane a week", age_days=20)
    best = learned(wren, age_days=5)
    learned(wren, situation="mending the pump", approach="soaked the leather washer overnight", subject="pumps", age_days=1)
    use(wren, item="slate", purpose="note", write="bending cane for a frame: soak it overnight first")
    assert writing.pages(wren.state.find_item("slate")[0])[0]["knows"]["approach"] == wren.state.precedent(best)["approach"]


def test_whoever_reads_it_holds_it_as_told(world):
    wren, ivo = world.agents
    learned(wren)
    use(wren, item="slate", purpose="note", write="Soak the cane overnight before bending it.")
    use(wren, item="slate", purpose="note", write="Rain again.")
    assert use(wren, item="slate", purpose="read").count("\n") == 2          # her own page teaches her nothing new
    assert len(wren.state.precedents()) == 1
    pass_on(wren, ivo)
    out = use(ivo, item="slate", purpose="read")
    assert out.endswith('\nYou take in what Wren learned: bending the cane for the kite frame: "soaked the cane overnight first" went well.')
    (p,) = ivo.state.precedents()
    assert (p["source"], p["situation"], p["approach"], p["outcome"], p["lesson"], p["subject"], p["event"]) == \
        ("told:Wren", CANE["situation"], CANE["approach"], "good", "wet cane bends", "kites", None)
    assert "You take in" not in use(ivo, item="slate", purpose="read") and len(ivo.state.precedents()) == 1    # once


def test_what_was_told_reads_as_theirs_and_weighs_a_little_less(world):
    wren, ivo = world.agents
    learned(wren)
    use(wren, item="slate", purpose="note", write="Soak the cane overnight before bending it.")
    pass_on(wren, ivo)
    use(ivo, item="slate", purpose="read")
    with ivo.acting():
        (told,) = ivo.state.precedents()
        assert P.line(told, told["ts"] + 60) == ('- just now (kites), bending the cane for the kite frame: Wren wrote that they tried '
                                                '"soaked the cane overnight first", and it went well. They learned: wet cane bends')
        face = {"module": "crafting", "situation": "bending the cane for the weathervane frame", "subject": "kites", "hard": False}
        later = told["ts"] + 3 * DAY
        assert P.choose(ivo.state, ivo.s, face, later)[0]["score"] == round(1.5 * P.TOLD_WEIGHT, 3)
    with wren.acting():
        assert P.choose(wren.state, wren.s, face, later)[0]["score"] == 1.5      # lived


def test_what_was_told_isnt_passed_on_as_ones_own_and_makes_no_group(world):
    wren, ivo = world.agents
    learned(wren)
    use(wren, item="slate", purpose="note", write="Soak the cane overnight before bending it.")
    pass_on(wren, ivo)
    use(ivo, item="slate", purpose="read")
    ivo.state.add_item("ledger", 1, "tool", "", dict(BOOK))
    assert use(ivo, item="ledger", purpose="note", write="Soak the cane overnight before bending it.") == "you write in your ledger (1 entry in it now)"
    with ivo.acting():
        assert P.groups(ivo.state, 0) == []


def test_a_reading_teaches_three_at_most_and_only_whole_ones(world):
    wren, ivo = world.agents
    item = wren.state.find_item("slate")[0]
    pages = [{"text": f"note {i}", "by": "Wren", "at": NOW + i, "knows": {**CANE, "approach": f"way {i}", "from": "Wren"}} for i in range(5)]
    pages += [{"text": "odd", "by": "Wren", "at": NOW + 9, "knows": {"situation": "s", "outcome": "fine"}},
              {"text": "odd", "by": "Wren", "at": NOW + 10, "knows": "soak it"}]
    wren.state.set_item_attrs(item["id"], {"writable": True, "pages": pages})
    pass_on(wren, ivo)
    out = use(ivo, item="slate", purpose="read")
    assert out.count("You take in what Wren learned") == 1 and out.count('" went well') == 3
    assert sorted(p["approach"] for p in ivo.state.precedents()) == ["way 2", "way 3", "way 4"]     # the newest of what is shown
    use(ivo, item="slate", purpose="read")
    assert len(ivo.state.precedents()) == 5                                  # the rest another time


def test_with_precedents_off_pages_carry_and_teach_nothing(world):
    wren, ivo = world.agents
    learned(wren)
    wren.state.s.precedents = "off"
    assert use(wren, item="slate", purpose="note", write="Soak the cane overnight before bending it.") == "you write in your slate (1 entry in it now)"
    wren.state.s.precedents = "on"
    use(wren, item="slate", purpose="note", write="Soak the cane overnight before bending it.")
    pass_on(wren, ivo)
    ivo.state.s.precedents = "off"
    assert "You take in" not in use(ivo, item="slate", purpose="read") and ivo.state.precedents() == []
