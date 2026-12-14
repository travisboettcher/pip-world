"""Hosting (docs/DESIGN-together.md, "Open to everyone"): a calendar entry with everyone, at a place and a time, posted where it is
put down if something to write on stands there. Whoever reads it and means to come puts down their own, with the host."""
import pytest

from app import calendar as cal, others, world_pack as W
from app.config import Settings
from tests.test_fixtures import act, build
from tests.test_together import outcomes, shown, step, tomorrow_at

TOOLS = ("say", "note_to_self", "resolve_note", "use_item", "leave", "pick_up", "go_to")


@pytest.fixture
def world(tmp_path):
    w = build(tmp_path, tools=TOOLS)
    for a in w.agents:
        with a.acting():
            others.seen(a.state)
        a._wake.clear()
    yield w
    W.set_active(W.load(Settings()))


async def put_down(agent, text, when="tomorrow 9:00", **more):
    return await act(agent, "note_to_self", section="calendar", text=text, when=when, **more)


@pytest.mark.asyncio
async def test_an_entry_open_to_everyone_is_posted_where_it_is_put_down_and_those_here_see_it(world):
    wren, ivo = world.agents
    due = tomorrow_at(9)
    assert await put_down(wren, "A swap of tins and wire", where="ruins", **{"with": "Everyone"}) == \
        f"in your calendar: {cal.say_when(due)}, at the ruins, open to everyone; posted on the notice board here; Ivo is here and saw you put it down"
    (m,) = wren.state.memories("calendar", status="open")
    assert m["person"] == "everyone" == cal.EVERYONE
    read = await act(ivo, "use_item", item="notice board", purpose="read")
    assert f"- Wren, just now: Open to everyone: {cal.say_when(due)}, at the ruins: A swap of tins and wire" in read
    assert [e["data"]["text"] for e in ivo.state.events(10) if e["kind"] == "saw_put_down"] == [f"{cal.say_when(due)}, at the ruins: A swap of tins and wire"]
    line = shown(wren, due - 7200)[1]
    assert line.startswith(f"- {cal.say_when(due)} (") and f") at the ruins, open to everyone: A swap of tins and wire (#{m['id']}" in line
    assert "put it down" not in line                                   # no one's calendar to look in
    assert await put_down(wren, "A reading", **{"with": "everyone"}) == "error: an entry open to everyone needs `where`: the place people are to come to"


@pytest.mark.asyncio
async def test_with_nothing_to_write_on_here_or_no_one_here_it_says_so(world):
    wren, ivo = world.agents
    ivo.state.update_agent(location="lockup")
    wren.state.update_agent(location="shelter")
    assert (await put_down(wren, "A swap", where="ruins", **{"with": "everyone"})).endswith(
        ", at the ruins, open to everyone; no one will know unless you tell them, or write it on something that stands where people pass")
    wren.state.update_agent(location="ruins")
    assert (await put_down(wren, "Reading aloud from the almanac", when="tomorrow 15:00", where="ruins", **{"with": "everyone"})).endswith(
        ", at the ruins, open to everyone; posted on the notice board here")


@pytest.mark.asyncio
async def test_it_is_met_when_anyone_came_and_no_one_came_otherwise(world):
    wren, ivo = world.agents
    due = tomorrow_at(9)
    await put_down(wren, "A swap of tins and wire", where="ruins", **{"with": "everyone"})
    await put_down(wren, "A reading", when="tomorrow 15:00", where="ruins", **{"with": "everyone"})
    assert (await put_down(ivo, "Wren's swap", where="ruins", **{"with": "Wren"})).startswith("in your calendar")   # a guest's own, with the host
    assert shown(wren, due)[1] == "- Now, here: A swap of tins and wire (#1, 9:00 am, open to everyone: Ivo is here)"
    wren._wake.clear()
    step(wren, due)
    step(ivo, due)
    assert wren._wake.is_set()                                                             # someone has come
    ivo.state.update_agent(location="lockup")
    assert "- Now, here: A reading (#2, 3:00 pm, open to everyone: no one has come yet)" in shown(wren, tomorrow_at(15))
    step(wren, tomorrow_at(15))
    for a in (wren, ivo):
        step(a, tomorrow_at(15) + cal.LATE + 1)
    assert outcomes(wren) == [("A swap of tins and wire", "met", "everyone"), ("A reading", "stood_up", "everyone")]
    assert outcomes(ivo) == [("Wren's swap", "met", "Wren")]
    told = shown(wren, tomorrow_at(15) + cal.LATE + 2)
    assert f"- No one came: A reading ({cal.say_when(tomorrow_at(15))}, at the ruins)" in told
    with wren.acting():
        assert cal.record(wren.state, "everyone") == "" and cal.together(wren.state, "everyone") is False
        ivo.state.update_agent(location="ruins")
        assert cal.together(wren.state, "everyone") is True


@pytest.mark.asyncio
async def test_calling_one_off_writes_to_no_one_and_crosses_it_out(world):
    wren, ivo = world.agents
    await put_down(wren, "A swap of tins and wire", where="ruins", **{"with": "everyone"})
    assert await act(wren, "resolve_note", id=1, outcome="rain") == "crossed off #1: called off"
    assert wren.state.memories("calendar", status="open") == []
