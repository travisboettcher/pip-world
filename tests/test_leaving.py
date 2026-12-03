"""Leaving things at a place and picking them up (docs/DESIGN-logbooks.md): what's left stays in the world's file at that place, for
anyone, or for one person (then only they, or the one who left it, can take it); agents there see it."""
import json
import os
import time

import pytest

from app import leaving, loop, stakes, tools, world_pack as W
from app.config import Settings
from app.llm.fake import FakeBackend
from tests.test_agents import two


@pytest.fixture
def world(tmp_path):
    os.makedirs(tmp_path / "data")
    s = Settings(world_pack=str(two(tmp_path)), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual",
                 tools=["say", "give", "use_item", "leave", "pick_up"])
    w = loop.build(s, FakeBackend())
    for a in w.agents:
        a.state.update_agent(location="ruins")
    yield w
    W.set_active(W.load(Settings()))


async def act(agent, name, **args):
    with agent.acting():
        return await tools.REGISTRY[name][1](agent.ctx, args)


def seen(agent):
    with agent.acting():
        return leaving.perception(agent.state)


@pytest.mark.asyncio
async def test_something_left_for_anyone_is_seen_and_picked_up_by_whoever_is_there(world):
    wren, ivo = world.agents
    wren.state.add_item("tinned beans", 3, "food", "dented tins")
    r = await act(wren, "leave", item="tinned beans", quantity=2)
    assert (r.text, r.followup) == ("you leave 2 x tinned beans at the ruins; anyone here can pick them up", False)
    assert wren.state.find_item("tinned beans")[0]["qty"] == 1
    assert seen(wren) == ["Left here (pick_up to take something):", "- 2 x tinned beans, left by you"]
    assert seen(ivo) == ["Left here (pick_up to take something):", "- 2 x tinned beans, left by Wren"]
    r = await act(ivo, "pick_up", item="beans", quantity=1)
    assert r.text == "you pick up 1 x tinned beans (left by Wren)"
    got = ivo.state.find_item("tinned beans")[0]
    assert (got["qty"], got["kind"], got["description"]) == (1, "food", "dented tins")
    r = await act(ivo, "pick_up", item="tinned beans")                                  # the rest, by default
    assert r.text == "you pick up 1 x tinned beans (left by Wren)" and ivo.state.find_item("tinned beans")[0]["qty"] == 2
    assert seen(wren) == seen(ivo) == []
    assert (await act(ivo, "pick_up", item="tinned beans")).text == "error: nothing called 'tinned beans' is left here"
    left = [e["data"] for e in wren.state.events(10) if e["kind"] == "left"]
    assert left == [{"item": "tinned beans", "qty": 2, "place": "ruins", "for_name": ""}]
    took = [e["data"] for e in reversed(ivo.state.events(10)) if e["kind"] == "picked_up"]
    assert took == [{"item": "tinned beans", "qty": 1, "place": "ruins", "left_by": "Wren"}] * 2


@pytest.mark.asyncio
async def test_something_left_for_one_person_is_theirs_or_the_leavers_to_take(world):
    """Marta holds notes for people at the gate; Hester wants a place her tools don't go missing from."""
    wren, ivo = world.agents
    wren.state.add_item("copper wire", 2, "material")
    r = await act(wren, "leave", item="copper wire", quantity=2, **{"for": "Ivo"})
    assert r.text == "you leave 2 x copper wire at the ruins for Ivo; only Ivo, or you, can pick them up"
    assert wren.state.find_item("copper wire")[0] is None
    assert seen(wren)[1:] == ["- 2 x copper wire, left by you for Ivo"] and seen(ivo)[1:] == ["- 2 x copper wire, left by Wren for you"]
    ivo.state.add_item("hooks", 1, "tool")
    r = await act(ivo, "leave", item="hooks", **{"for": "ivo"})
    assert r.text == "you leave 1 x hooks at the ruins for yourself; only you can pick it up"
    assert seen(wren)[1:] == ["- 2 x copper wire, left by you for Ivo", "- 1 x hooks, left by Ivo for himself (only he can take it)"]
    r = await act(wren, "pick_up", item="hooks")
    assert (r.text, r.followup) == ("error: that's left for Ivo, not you: only Ivo can pick it up", True)
    assert (await act(ivo, "pick_up", item="copper wire")).text == "you pick up 2 x copper wire (left by Wren for you)"
    assert (await act(ivo, "pick_up", item="hooks")).text == "you pick up 1 x hooks (you left it)"


@pytest.mark.asyncio
async def test_what_cant_be_left_or_picked_up_is_said(world):
    wren, ivo = world.agents
    wren.state.add_item("copper wire", 2, "material")
    wren.state.add_creation("Gear Clock", "a clock", None, "sound", {"capabilities": {}, "quirks": []}, {})
    for args, why in (({"item": "moonstone"}, "error: you don't have 'moonstone'"),
                      ({"item": "copper wire", "quantity": 5}, "error: you have only 2 x copper wire"),
                      ({"item": "copper wire", "quantity": 0}, "error: leave at least one"),
                      ({"item": "Gear Clock"}, "error: Gear Clock is yours to keep: only things you carry can be left"),
                      ({"item": "copper wire", "for": "Nobody"}, "error: there's no one called 'Nobody' to leave it for")):
        r = await act(wren, "leave", **args)
        assert (r.text, r.followup) == (why, True), args
    await act(wren, "leave", item="copper wire")
    assert (await act(ivo, "pick_up", item="copper wire", quantity=3)).text == "error: there's only 1 x copper wire left here"
    assert (await act(ivo, "pick_up", item="rope")).text == "error: nothing called 'rope' is left here (left here: copper wire)"
    wren.state.start_session(0, 0, 10, time.time() + 600, kind="walk", target="lockup")
    assert (await act(wren, "leave", item="copper wire")).text == "error: you're on your way somewhere: leave it when you get there"
    assert seen(wren) == []


@pytest.mark.asyncio
async def test_things_left_stay_at_their_place(world):
    wren, ivo = world.agents
    wren.state.add_item("copper wire", 1, "material")
    await act(wren, "leave", item="copper wire")
    ivo.state.update_agent(location="lockup")
    assert seen(ivo) == [] and (await act(ivo, "pick_up", item="copper wire")).text == "error: nothing called 'copper wire' is left here"


@pytest.mark.asyncio
async def test_a_writable_things_pages_stay_with_it_when_left_and_picked_up(world):
    wren, ivo = world.agents
    wren.state.add_item("gate log", 1, "tool", "", {"writable": True})
    await act(wren, "use_item", item="gate log", purpose="write", write="Ivo out at dawn")
    await act(wren, "leave", item="gate log", **{"for": "Ivo"})
    await act(ivo, "pick_up", item="gate log")
    r = await act(ivo, "use_item", item="gate log", purpose="read")
    assert r.text.splitlines()[1:] == ["- Wren, just now: Ivo out at dawn"]


def test_only_so_many_are_listed(world):
    wren, _ = world.agents
    for n in range(leaving.SHOWN + 3):
        wren.state.add_item(f"thing {n}", 1, "material")
        with wren.acting():
            leaving.leave(wren.state, wren.state.find_item(f"thing {n}")[0], 1, None)
    lines = seen(wren)
    assert len(lines) == leaving.SHOWN + 2 and lines[-1] == "- and 3 more things"


def test_the_perception_shows_what_is_left_here_when_the_agent_can_pick_it_up(world):
    wren, ivo = world.agents
    wren.state.add_item("copper wire", 1, "material")
    with wren.acting():
        leaving.leave(wren.state, wren.state.find_item("copper wire")[0], 1, None)
    with ivo.acting():
        assert "- 1 x copper wire, left by Wren" in ivo._perception("timer", [])
    ivo.tools.pop("pick_up")
    with ivo.acting():
        assert "copper wire" not in ivo._perception("timer", [])


def test_leaving_and_picking_up_are_in_the_default_tools_and_not_what_a_weak_agent_does(monkeypatch):
    monkeypatch.delenv("TOOLS", raising=False)
    assert {"leave", "pick_up"} <= set(Settings.from_env().tools)
    assert not {"leave", "pick_up"} & stakes.WEAK_TOOLS


def _left_by_someone_gone(agent, name, left_for, left_for_name):
    """A row left by someone no longer in the world (a pack that dropped an agent)."""
    agent.state.db.execute("INSERT INTO left_things (place, name, kind, qty, description, attrs, left_by, left_by_name, left_for, "
                           "left_for_name, left_at) VALUES ('ruins', ?, 'tool', 1, '', '{}', 'sal', 'Old Sal', ?, ?, ?)",
                           (name, left_for, left_for_name, time.time()))
    agent.state.db.commit()


@pytest.mark.asyncio
async def test_what_is_left_for_you_is_picked_up_before_your_own_and_then_anyones(world):
    wren, ivo = world.agents
    ivo.state.add_item("apple", 2, "food")
    wren.state.add_item("apple", 1, "food")
    await act(ivo, "leave", item="apple", quantity=1)
    await act(wren, "leave", item="apple", quantity=1)
    await act(ivo, "leave", item="apple", quantity=1, **{"for": "Wren"})
    got = [(await act(wren, "pick_up", item="apple")) for _ in range(3)]
    assert [(r.text, r.followup) for r in got] == [("you pick up 1 x apple (left by Ivo for you)", False),
                                                    ("you pick up 1 x apple (you left it)", False),
                                                    ("you pick up 1 x apple (left by Ivo)", False)]


@pytest.mark.asyncio
async def test_a_name_picks_the_thing_called_that_before_things_it_is_part_of(world):
    wren, ivo = world.agents
    for name in ("rope ladder", "rope"):
        wren.state.add_item(name, 1, "tool")
        await act(wren, "leave", item=name)
    r = await act(ivo, "pick_up", item="spade")
    assert (r.text, r.followup) == ("error: nothing called 'spade' is left here (left here: rope ladder, rope)", True)
    assert (await act(ivo, "pick_up", item="rope")).text == "you pick up 1 x rope (left by Wren)"
    assert (await act(ivo, "pick_up", item="long rope ladder")).text == "you pick up 1 x rope ladder (left by Wren)"
    wren.state.add_item("x", 1, "tool")
    await act(wren, "leave", item="x")
    with ivo.acting():
        assert leaving.pick_up(ivo.state, None, None) == ("error: nothing called None is left here (left here: x)", True)


@pytest.mark.asyncio
async def test_picking_up_too_few_or_too_many_is_refused(world):
    wren, ivo = world.agents
    wren.state.add_item("hooks", 2, "tool")
    await act(wren, "leave", item="hooks", quantity=2)
    with ivo.acting():
        assert leaving.pick_up(ivo.state, "hooks", 0) == ("error: pick up at least one", True)
        assert leaving.pick_up(ivo.state, "hooks", 3) == ("error: there's only 2 x hooks left here", True)
    assert ivo.state.find_item("hooks")[0] is None


@pytest.mark.asyncio
async def test_what_is_left_keeps_its_blank_description_and_who_it_was_for(world):
    wren, ivo = world.agents
    wren.state.add_item("hooks", 2, "tool")
    await act(wren, "leave", item="hooks", quantity=1)
    await act(wren, "leave", item="hooks", quantity=1, **{"for": "Ivo"})
    rows = wren.state.db.execute("SELECT left_for, left_for_name FROM left_things ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [("", ""), ("ivo", "Ivo")]
    left = [e["data"]["for_name"] for e in reversed(wren.state.events(10)) if e["kind"] == "left"]
    assert left == ["", "Ivo"]
    await act(ivo, "pick_up", item="hooks")
    assert ivo.state.find_item("hooks")[0]["description"] == ""


@pytest.mark.asyncio
async def test_something_left_by_someone_now_gone_says_so(world):
    wren, _ = world.agents
    wren.state.add_item("hooks", 1, "tool")
    await act(wren, "leave", item="hooks", **{"for": "Wren"})
    _left_by_someone_gone(wren, "lamp", "sal", "Old Sal")
    _left_by_someone_gone(wren, "spade", "ivo", "Ivo")
    assert seen(wren)[1:] == ["- 1 x hooks, left by you for yourself", "- 1 x lamp, left by Old Sal (not yours to take)",
                              "- 1 x spade, left by Old Sal for Ivo"]
    r = await act(wren, "pick_up", item="spade")
    assert (r.text, r.followup) == ("error: that's left for Ivo, not you: only Ivo, or Old Sal who left it, can pick it up", True)


@pytest.mark.parametrize("extra, last", [(0, "- 1 x thing 5, left by you"), (1, "- and 1 more thing"), (2, "- and 2 more things")])
def test_the_list_says_how_many_more_there_are(world, extra, last):
    wren, _ = world.agents
    for n in range(leaving.SHOWN + extra):
        wren.state.add_item(f"thing {n}", 1, "material")
        with wren.acting():
            leaving.leave(wren.state, wren.state.find_item(f"thing {n}")[0], 1, None)
    lines = seen(wren)
    assert len(lines) == leaving.SHOWN + 1 + (extra > 0) and lines[-1] == last


def test_someone_is_found_by_name_or_key(tmp_path):
    d = two(tmp_path)
    w = json.loads((d / "world.json").read_text())
    agents = [a if a.get("key") != "ivo" else {**a, "key": "scav"} for a in w["agents"]]
    (d / "world.json").write_text(json.dumps({**w, "agents": agents}))
    W.set_active(W.load(Settings(world_pack=str(d))))
    try:
        assert leaving.person(" Ivo ").key == leaving.person("scav").key == "scav"
        assert leaving.person(None) is None and leaving.person("") is None and leaving.person("iv") is None
    finally:
        W.set_active(W.load(Settings()))
