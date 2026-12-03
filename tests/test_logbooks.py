"""Writable things (docs/DESIGN-logbooks.md): an item marked `writable` holds pages that travel with it. Its holder writes in it and
reads it with use_item; handed over, posted, left somewhere or picked up, the pages go with it."""
import json
import os
import time

import pytest

from app import loop, others, tools, world_pack as W, writing
from app.config import Settings
from app.llm.fake import FakeBackend
from app.state import State
from tests.test_agent import make
from tests.test_agents import IVO, WREN, two


def use_item(agent, **args):
    return tools.REGISTRY["use_item"][1](agent.ctx, args)


def book(st, name="tide book", **attrs):
    return st.add_item(name, 1, "tool", "a cloth-bound log", {"writable": True, **attrs})


@pytest.mark.asyncio
async def test_the_holder_writes_in_a_writable_thing_and_reads_it_back(tmp_path):
    s, st, _, agent = make(tmp_path)
    book(st)
    before = time.time()
    r = await use_item(agent, item="tide book", purpose="note the tide", write="Low water 6:40, mud firm to the second stake")
    assert r.text == "you write in your tide book (1 entry in it now)" and not r.followup
    (page,) = st.find_item("tide book")[0]["attrs"]["pages"]
    assert page["text"] == "Low water 6:40, mud firm to the second stake" and page["by"] == W.active().agent.name
    assert before <= page["at"] <= time.time()
    await use_item(agent, item="tide book", purpose="write", write="  Heron on the far channel  ")
    r = await use_item(agent, item="tide book", purpose="read")
    name = W.active().agent.name
    assert r.followup and r.text == (f"your tide book (2 entries, oldest first):\n- {name}, just now: Low water 6:40, mud firm to the second "
                                     f"stake\n- {name}, just now: Heron on the far channel")
    assert st.find_item("tide book")[0]["qty"] == 1                                     # reading and writing use nothing up


@pytest.mark.asyncio
async def test_a_blank_one_says_how_to_write_in_it_and_other_uses_mention_it(tmp_path):
    s, st, _, agent = make(tmp_path)
    book(st)
    r = await use_item(agent, item="tide book", purpose="read it", write="")
    assert r.text == 'your tide book is blank: write in it with use_item(item="tide book", write="...")'
    r = await use_item(agent, item="tide book", purpose="press a flower")
    assert r.text == ('used your tide book (you keep it). You can write in it (use_item with write="...") and read it '
                      '(purpose="read").')


@pytest.mark.asyncio
async def test_writing_in_something_that_isnt_writable_is_refused(tmp_path):
    s, st, _, agent = make(tmp_path)
    st.add_item("brass", 2, "material")
    r = await use_item(agent, item="brass", purpose="write", write="hello")
    assert (r.text, r.followup) == ("error: your brass isn't something you can write in", True)
    assert st.find_item("brass")[0]["qty"] == 2 and "pages" not in st.find_item("brass")[0]["attrs"]
    book(st)
    r = await use_item(agent, item="tide book", purpose="write", write="   ")
    assert (r.text, r.followup) == ("error: write what? (nothing was written)", True)


@pytest.mark.asyncio
async def test_an_entry_is_kept_short_and_only_the_newest_pages_are_kept(tmp_path):
    s, st, _, agent = make(tmp_path)
    book(st)
    r = await use_item(agent, item="tide book", purpose="write", write="x" * (writing.ENTRY_CHARS + 50))
    assert r.text == f"you write in your tide book (1 entry in it now; cut to {writing.ENTRY_CHARS} characters)"
    assert len(st.find_item("tide book")[0]["attrs"]["pages"][0]["text"]) == writing.ENTRY_CHARS
    for n in range(writing.PAGES_KEPT + 5):
        await use_item(agent, item="tide book", purpose="write", write=f"entry {n}")
    pages = st.find_item("tide book")[0]["attrs"]["pages"]
    assert len(pages) == writing.PAGES_KEPT and pages[-1]["text"] == f"entry {writing.PAGES_KEPT + 4}" and pages[0]["text"] == "entry 5"
    r = await use_item(agent, item="tide book", purpose="read")
    lines = r.text.splitlines()
    assert lines[0] == f"your tide book (the last {writing.PAGES_SHOWN} of {writing.PAGES_KEPT} entries, oldest first; the oldest pages " \
                       "are worn away):"
    assert len(lines) == writing.PAGES_SHOWN + 1 and lines[-1].endswith(f": entry {writing.PAGES_KEPT + 4}")


def test_two_of_the_same_writable_thing_keep_both_sets_of_pages(tmp_path):
    s, st, *_ = make(tmp_path)
    book(st, pages=[{"text": "mine", "by": "A", "at": 2.0}])
    st.add_item("tide book", 1, "tool", "", {"writable": True, "pages": [{"text": "theirs", "by": "B", "at": 1.0}]})
    held = st.find_item("tide book")[0]
    assert held["qty"] == 2 and [p["text"] for p in held["attrs"]["pages"]] == ["theirs", "mine"]


@pytest.fixture
def world(tmp_path):
    os.makedirs(tmp_path / "data")
    s = Settings(world_pack=str(two(tmp_path)), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual",
                 tools=["say", "give", "use_item", "write_letter"])
    w = loop.build(s, FakeBackend())
    yield w
    W.set_active(W.load(Settings()))


async def act(agent, name, **args):
    with agent.acting():
        return await tools.REGISTRY[name][1](agent.ctx, args)


@pytest.mark.asyncio
async def test_pages_go_with_the_thing_when_it_is_handed_over_or_posted(world):
    wren, ivo = world.agents
    for a in (wren, ivo):
        a.state.update_agent(location="ruins")
    book(wren.state, "slate")
    await act(wren, "use_item", item="slate", purpose="write", write="Vent 3 clear")
    assert (await act(wren, "give", to="Ivo", item="slate")).text == "you hand Ivo 1 x slate"
    assert wren.state.find_item("slate")[0] is None
    await act(ivo, "use_item", item="slate", purpose="write", write="Wire under the stair")
    r = await act(ivo, "use_item", item="slate", purpose="read")
    assert r.text.splitlines()[1:] == ["- Wren, just now: Vent 3 clear", "- Ivo, just now: Wire under the stair"]
    with ivo.acting():
        others.meet(ivo.state, wren)
    r = await act(ivo, "write_letter", to="Wren", text="Your slate back", enclose="slate")
    assert "tucked inside" in r.text
    assert others.deliver(time.time() + 7 * 3600) == 1
    back = wren.state.find_item("slate")[0]
    assert back["attrs"]["writable"] and [p["by"] for p in back["attrs"]["pages"]] == ["Wren", "Ivo"]


def test_belongings_say_which_things_can_be_written_in(tmp_path):
    s, st, _, agent = make(tmp_path)
    agent.tools = tools.enabled_tools(Settings(tools=["use_item"]))
    book(st, pages=[{"text": "a", "by": "A", "at": 1.0}])
    assert "- tide book x1 (tool): a cloth-bound log (you can write in it; 1 entry)" in agent._belongings()


def _pack(tmp_path, items):
    d = two(tmp_path)
    w = json.loads((d / "world.json").read_text())
    (d / "world.json").write_text(json.dumps({**w, "agents": [{**WREN, "items": items}, IVO]}))
    return d


def test_a_writable_thing_new_to_an_agents_starting_belongings_reaches_an_install_that_already_began(tmp_path):
    """Oriel already carried her tide book, and Marta's gate log is new: a writable thing in an agent's own starting belongings is
    marked writable in what it holds, or given, once (if it's later given away, it doesn't come back)."""
    os.makedirs(tmp_path / "data")
    crowbar = {"name": "crowbar", "qty": 1, "kind": "tool"}
    s = Settings(world_pack=str(_pack(tmp_path / "before", [crowbar, {"name": "slate", "qty": 1, "kind": "tool", "description": "a school slate"}])),
                 db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x")
    W.set_active(W.load(s))
    try:
        State(s).db.close()                                                     # began before the slate was writable
        s = Settings(world_pack=str(_pack(tmp_path / "now", [crowbar, {"name": "slate", "qty": 1, "kind": "tool", "attrs": {"writable": True}},
                                                     {"name": "gate log", "qty": 1, "kind": "tool", "attrs": {"writable": True}}])),
                     db_path=s.db_path, persona_path="/x")
        W.set_active(W.load(s))
        st = State(s)
        held = {i["name"]: (i["qty"], i["attrs"]) for i in st.items()}
        assert held == {"crowbar": (1, {}), "slate": (1, {"writable": True}), "gate log": (1, {"writable": True})}
        st.take_item(st.find_item("gate log")[0]["id"])
        st.db.close()
        st = State(s)
        assert st.find_item("gate log")[0] is None and st.find_item("slate")[0]["qty"] == 1
    finally:
        W.set_active(W.load(Settings()))


def test_a_new_install_starts_with_its_writable_things_once(tmp_path):
    os.makedirs(tmp_path / "data")
    s = Settings(world_pack=str(_pack(tmp_path, [{"name": "gate log", "qty": 1, "kind": "tool", "attrs": {"writable": True}}])),
                 db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x")
    W.set_active(W.load(s))
    try:
        st = State(s)
        assert [(i["name"], i["qty"], i["attrs"]) for i in st.items()] == [("gate log", 1, {"writable": True})]
    finally:
        W.set_active(W.load(Settings()))


def test_the_worlds_records_are_writable():
    """Marta keeps the gate log and holds notes at the gate (Ashfall); Oriel keeps a tide book (Pip's world); Wren wanted a slate."""
    def items(pack, key):
        return {i["name"]: i for i in W.load(Settings(world_pack=str(W.DEFAULT.parent / pack))).agent_named(key).starting_items}
    ashfall_start = [i["name"] for i in W.load(Settings(world_pack=str(W.DEFAULT.parent / "ashfall"))).data("items")["start"]]
    for key, book in (("marta", "gate log"), ("wren", "slate")):
        own = items("ashfall", key)
        assert own[book]["attrs"] == {"writable": True} and set(ashfall_start) < set(own)      # and the world's starting things
    assert items("pip", "oriel")["tide book"]["attrs"] == {"writable": True}
    assert "attrs" not in items("pip", "tansy")["sketchbook"]                                    # a drawing book, not a log


def test_merging_writable_things_keeps_it_writable_and_carries_worn_pages():
    assert writing.merged({"colour": "red"}, {"note": 1}) == {"colour": "red"}                   # not writable: unchanged
    assert writing.merged({"colour": "red"}, {"writable": True}) == {"colour": "red", "writable": True}   # no pages to keep yet
    assert writing.merged({}, {"writable": True, "worn": True}) == {"writable": True, "worn": True}
    mine, theirs = {"text": "mine", "at": 2.0}, {"text": "theirs", "at": 1.0}
    assert writing.merged({"pages": [mine]}, {"writable": True, "pages": [theirs]}) == {"writable": True, "pages": [theirs, mine]}
    assert writing.merged({"pages": [mine]}, {"writable": True, "worn": True}) == {"writable": True, "worn": True, "pages": [mine]}


def test_pages_are_kept_in_the_order_written_and_worn_only_past_the_limit():
    undated, dated = {"text": "undated"}, {"text": "dated", "at": 0.5}
    assert writing._kept({}, [dated, undated]) == {"pages": [undated, dated]}                    # a page with no time is the oldest
    full = [{"text": str(n), "at": float(n)} for n in range(writing.PAGES_KEPT)]
    assert writing._kept({}, full) == {"pages": full}                                            # exactly full: nothing worn away
    assert writing._kept({"worn": True}, full[:1]) == {"worn": True, "pages": full[:1]}          # once worn, always worn


def test_writing_nothing_at_all_is_refused_and_counts_are_plural(tmp_path):
    s, st, *_ = make(tmp_path)
    book(st)
    item = st.find_item("tide book")[0]
    now = time.time()
    assert writing.write(st, item, None, now) == ("error: write what? (nothing was written)", True)
    assert writing.write(st, item, "x" * writing.ENTRY_CHARS, now) == ("you write in your tide book (1 entry in it now)", False)
    item = st.find_item("tide book")[0]
    assert writing.write(st, item, "again", now) == ("you write in your tide book (2 entries in it now)", False)


def test_reading_says_when_and_by_whom_each_page_was_written():
    now = time.time() + 3 * 86400                                       # not the real clock: the times are read against `now`
    one = {"name": "slate", "attrs": {"pages": [{"text": "Vent 3 clear", "by": "Wren", "at": now - 2 * 3600}]}}
    assert writing.read(one, now) == "your slate (1 entry, oldest first):\n- Wren, 2 hours ago: Vent 3 clear"
    odd = {"name": "slate", "attrs": {"pages": [{}]}}
    assert writing.read(odd, now) == "your slate (1 entry, oldest first):\n- someone, just now: "


def test_the_belongings_hint_counts_entries():
    assert writing.hint({"attrs": {}}) == " (you can write in it; blank)"
    assert writing.hint({"attrs": {"pages": [{}]}}) == " (you can write in it; 1 entry)"
    assert writing.hint({"attrs": {"pages": [{}, {}]}}) == " (you can write in it; 2 entries)"
