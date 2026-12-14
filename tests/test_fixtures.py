"""Fixtures (docs/DESIGN-logbooks.md, "Things that belong to a place"): a thing that stays where it is and is used there by whoever
comes by, with `use_item`: a notice board, a log at a gate. The world's data may start a place with some; an agent may leave a thing
to stay."""
import json
import os
import time

import pytest

from app import leaving, loop, tools, world_pack as W
from app.config import Settings
from app.llm.fake import FakeBackend
from tests.test_agents import two

BOARD = {"name": "notice board", "description": "a slab of door nailed to a post", "writable": True}


def build(tmp_path, fixtures=(BOARD,), tools=("say", "give", "use_item", "leave", "pick_up")):
    os.makedirs(tmp_path / "data", exist_ok=True)
    d = tmp_path / "ashfall"
    if not d.exists():
        two(tmp_path)
    places = json.loads((d / "places.json").read_text())
    places["start"][0]["fixtures"] = list(fixtures)
    (d / "places.json").write_text(json.dumps(places))
    W._data.cache_clear()                                                    # as a restart reads the pack's data again
    s = Settings(world_pack=str(d), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual",
                 tools=list(tools))
    w = loop.build(s, FakeBackend())
    for a in w.agents:
        a.state.update_agent(location="ruins")
    return w


@pytest.fixture
def world(tmp_path):
    yield build(tmp_path)
    W.set_active(W.load(Settings()))


async def act(agent, name, **args):
    with agent.acting():
        return (await tools.REGISTRY[name][1](agent.ctx, args)).text


def seen(agent):
    with agent.acting():
        return leaving.perception(agent.state)


def test_a_place_starts_with_the_fixtures_its_data_names_once(world, tmp_path):
    wren, ivo = world.agents
    assert seen(wren) == ["Here to use, where it stands (use_item):", "- notice board: a slab of door nailed to a post (you can write on it; blank)"]
    assert seen(ivo) == seen(wren)                                                           # the world's, not one agent's
    again = build(tmp_path, [BOARD, {"name": "Rain Gauge", "description": "a marked jar"}, {"name": ""}, "junk", {"name": "x" * 61}])
    assert seen(again.agents[0]) == ["Here to use, where it stands (use_item):", "- notice board: a slab of door nailed to a post (you can write on it; blank)",
                                    "- rain gauge: a marked jar"]                          # the board once; a new one joins it; junk doesn't
    wren.state.update_agent(location="shelter")
    assert seen(wren) == []


@pytest.mark.asyncio
async def test_whoever_is_there_writes_on_a_fixture_and_reads_it_and_nobody_carries_it_off(world):
    wren, ivo = world.agents
    assert await act(wren, "use_item", item="notice board", write="Wire wanted: ask Wren.") == "you write on the notice board here (1 entry on it now)"
    assert seen(ivo)[1] == "- notice board: a slab of door nailed to a post (you can write on it; 1 entry)"
    read = await act(ivo, "use_item", item="the notice board", purpose="read")
    assert read.startswith("the notice board here (1 entry, oldest first):\n- Wren, just now: Wire wanted: ask Wren.")
    assert await act(ivo, "use_item", item="notice board", write="Two lengths at the lock-up. Ivo.") == "you write on the notice board here (2 entries on it now)"
    assert (await act(wren, "use_item", item="notice board", purpose="check")).endswith("- Ivo, just now: Two lengths at the lock-up. Ivo.")
    assert await act(ivo, "pick_up", item="notice board") == "error: the notice board belongs here; use it where it stands (use_item)"
    assert await act(ivo, "use_item", item="notice board", purpose="lean on it") == \
        'the notice board stays where it is. You can write on it (use_item with write="...") and read it (purpose="read").'
    assert not ivo.state.items() or all(i["name"] != "notice board" for i in ivo.state.items())
    ivo.state.update_agent(location="shelter")
    assert (await act(ivo, "use_item", item="notice board", purpose="read")).startswith("error:")      # not from somewhere else
    assert [e["data"] for e in ivo.state.events(20) if e["kind"] == "wrote_here"] == [{"item": "notice board", "place": "ruins"}]


@pytest.mark.asyncio
async def test_what_is_carried_comes_before_a_fixture_of_the_same_name_and_a_plain_fixture_cant_be_written_on(tmp_path):
    world = build(tmp_path, [BOARD, {"name": "rain gauge", "description": "a marked jar"}])
    try:
        wren, _ = world.agents
        wren.state.add_item("notice board", 1, "tool", "a small one", {"writable": True})
        assert (await act(wren, "use_item", item="notice board", write="Mine.")).startswith("you write in your notice board")
        assert seen(wren)[1].endswith("(you can write on it; blank)")
        assert await act(wren, "use_item", item="rain gauge", write="Half full.") == "error: the rain gauge here isn't something you can write on"
        assert await act(wren, "use_item", item="rain gauge", purpose="read") == "you use the rain gauge here (it stays where it is)"
    finally:
        W.set_active(W.load(Settings()))


@pytest.mark.asyncio
async def test_a_thing_left_to_stay_is_used_by_anyone_there_and_taken_back_only_by_whoever_left_it(world):
    wren, ivo = world.agents
    wren.state.add_item("gate log", 1, "tool", "a ledger", {"writable": True, "pages": [{"text": "Dust at noon.", "by": "Wren", "at": time.time()}]})
    wren.state.add_item("rope", 2, "material", "frayed")
    assert await act(wren, "leave", item="gate log", stays=True) == \
        "you leave 1 x gate log at the ruins, to stay: anyone here can use it where it stands, and only you can take it back"
    assert await act(wren, "leave", item="rope", stays=True, **{"for": "Ivo"}) == "error: a thing left to stay is for everyone here: leave out `for`"
    assert "- gate log: a ledger, left here by Wren (you can write on it; 1 entry)" in seen(ivo)
    assert "- gate log: a ledger, left here by you (you can write on it; 1 entry)" in seen(wren)
    assert await act(ivo, "use_item", item="gate log", write="Ivo through, east.") == "you write on the gate log here (2 entries on it now)"
    assert await act(ivo, "pick_up", item="gate log") == "error: the gate log belongs here; use it where it stands (use_item) (Wren left it to stay, and only Wren can take it back)"
    assert await act(wren, "pick_up", item="gate log") == "you pick up 1 x gate log (you left it)"
    (log,) = [i for i in wren.state.items() if i["name"] == "gate log"]
    assert [p["text"] for p in log["attrs"]["pages"]] == ["Dust at noon.", "Ivo through, east."] and "fixed" not in log["attrs"]
    assert await act(wren, "pick_up", item="notice board") == "error: the notice board belongs here; use it where it stands (use_item)"


@pytest.mark.asyncio
async def test_what_someone_learned_and_wrote_on_a_fixture_is_taken_in_by_whoever_reads_it(world):
    from app import precedents as P
    wren, ivo = world.agents
    for a in world.agents:
        a.state.s.precedents = "on"
    with wren.acting():
        P.record(wren.state, "module:gathering", {"situation": "scavenging at the ruins after rain", "approach": "worked the cellars first",
                                                  "outcome": "good", "lesson": "the cellars flood last", "subject": "the ruins"}, None, time.time() - 86400)
    wrote = await act(wren, "use_item", item="notice board", write="After rain, work the cellars at the ruins first.")
    assert wrote.endswith('It carries what you learned: scavenging at the ruins after rain: "worked the cellars first" went well.')
    read = await act(ivo, "use_item", item="notice board", purpose="read")
    assert read.endswith('You take in what Wren learned: scavenging at the ruins after rain: "worked the cellars first" went well.')
    assert [p["source"] for p in ivo.state.precedents()] == ["told:Wren"]


@pytest.mark.asyncio
async def test_pips_world_has_a_notice_board_at_the_library_that_anyone_there_writes_on(tmp_path):
    s = Settings(db_path=str(tmp_path / "agent.db"), persona_path="/x", pacing="manual", tools=["use_item", "leave", "pick_up"])
    w = loop.build(s, FakeBackend())
    try:
        pip, oriel = w.agents[0], w.agents[1]
        for a in (pip, oriel):
            a.state.update_agent(location="library")
        assert seen(pip)[:2] == ["Here to use, where it stands (use_item):",
                                 "- notice board: a cork board by the library door, pinned thick with notes (you can write on it; blank)"]
        assert (await act(pip, "use_item", item="notice board", write="Looking for brass wire.")).startswith("you write on the notice board here")
        assert "Looking for brass wire." in await act(oriel, "use_item", item="notice board", purpose="read")
    finally:
        W.set_active(W.load(Settings()))


def test_the_leave_tool_says_a_thing_can_be_left_to_stay_and_use_item_that_it_works_on_what_stands_here():
    leave, use = tools.REGISTRY["leave"][0], tools.REGISTRY["use_item"][0]
    assert leave.parameters["properties"]["stays"] == {"type": "boolean", "description": "optional: true to leave it as part of this place: "
                                                       "anyone here can use it where it stands (use_item), and only you can take it back"}
    assert "Something that stands where you are (listed under \"Here to use\") is used the same way, there." in use.description


@pytest.mark.asyncio
async def test_a_fixtures_name_and_description_at_their_edges(tmp_path):
    world = build(tmp_path, [{"name": "n" * 60}, {"name": "post"}, {"name": "Post", "description": "a second one"}, {"name": "m" * 61}])
    try:
        wren, _ = world.agents
        assert seen(wren) == ["Here to use, where it stands (use_item):", "- " + "n" * 60, "- post"]     # sixty fits; named once; no words, none shown
        rows = wren.state.db.execute("SELECT name, kind, qty, description, left_by FROM left_things ORDER BY id").fetchall()
        assert [tuple(r) for r in rows] == [("n" * 60, "fixture", 1, "", ""), ("post", "fixture", 1, "", "")]
        with wren.acting():
            assert leaving.fixture(wren.state, "") is None and leaving.fixture(wren.state, "the post")["name"] == "post"
        wren.state.add_item("rope", 3, "material", "frayed")
        assert await act(wren, "leave", item="rope", quantity=2, stays=True) == \
            "you leave 2 x rope at the ruins, to stay: anyone here can use them where they stand, and only you can take them back"
    finally:
        W.set_active(W.load(Settings()))
