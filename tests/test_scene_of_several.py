"""A talk of several (docs/DESIGN-multi-agent.md, "A talk of several"): a talk between agents was between two, so a third who spoke to
one of them began a second talk beside the first, and each of the three answered in two places at once. Now speaking to someone in a
talk joins it: one scene, one timeline, each line heard by all, one speaker at a time."""
import asyncio
import json
import os
import time

import pytest

from app import loop, others, talk, world_pack as W
from app.config import Settings
from app.llm.fake import FakeBackend
from tests.test_agent_talk import QUIET, lines, opens, says, turn
from tests.test_agents import IVO, WREN, two

HESTER = {"key": "hester", "name": "Hester", "pronoun": "she", "kind": "a still-keeper"}
TOBIN = {"key": "tobin", "name": "Tobin", "pronoun": "he", "kind": "a runner"}


def build(tmp_path, monkeypatch, agents):
    os.makedirs(tmp_path / "data")
    d = two(tmp_path)
    pack = json.loads((d / "world.json").read_text())
    (d / "world.json").write_text(json.dumps({**pack, "agents": agents}))
    s = Settings(world_pack=str(d), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual",
                 tools=["say", "write_letter", "go_to"], talk_scenes="on", reflect_hour=99, min_tick_interval=0)
    w = loop.build(s, FakeBackend())
    for a in w.agents:
        a.state.update_agent(location="ruins")
    for a in w.agents:
        with a.acting():
            others.seen(a.state)
    for a in w.agents:
        a._wake.clear()
    w.waits, w.between = [], []

    async def wait(seconds):                                                # a talk's pauses, noted and not waited out; and what
        w.waits.append(seconds)                                            # a test has happen in each
        if w.between:
            w.between.pop(0)()
    monkeypatch.setattr(talk, "wait", wait)
    return w


@pytest.fixture
def world(tmp_path, monkeypatch):
    yield build(tmp_path, monkeypatch, [WREN, IVO, HESTER])
    W.set_active(W.load(Settings()))


def prompts(world):
    return [(c["system"].split("\n")[0], c["system"].split("\n\n")[-1], c["messages"][0]["content"]) for c in world.agents[0].backend.calls]


def talked(agent):
    return [e["data"] for e in reversed(agent.state.events(60)) if e["kind"] == "talk"]


def test_who_a_line_names_and_who_speaks_next():
    class A:
        def __init__(self, name):
            self.identity = type("I", (), {"name": name, "key": name.lower()})()
    wren, ivo, hester = A("Wren"), A("Ivo"), A("Hester")
    scene = talk.Scene([wren, ivo], "ruins")
    assert scene.key() == frozenset(("wren", "ivo")) and scene.place == "ruins" and scene.ever == [wren, ivo]
    assert talk.named("Well, Ivo, what do you say? And you, Wren?", scene.members, wren) is ivo         # not the speaker themself
    assert talk.named("Hester would know.", scene.members, wren) is None                                # she isn't in it
    assert talk.named("An ivory comb.", scene.members, wren) is None                                    # whole words only
    assert talk.named("wren, IVO: listen.", scene.members, hester) is wren                              # the first named, any case
    assert talk.next_up(scene, wren, "No.") is ivo and talk.next_up(scene, ivo, "Wren?") is wren       # two take turns
    scene.join(hester)
    assert scene.members == [wren, ivo, hester] == scene.ever and scene.key() == frozenset(("wren", "ivo", "hester"))
    scene.spoke(wren)
    scene.spoke(ivo)
    assert talk.next_up(scene, ivo, "So it goes.") is hester                                 # no one named: whoever has waited longest
    scene.spoke(hester)
    assert talk.next_up(scene, hester, "So it goes.") is wren
    assert talk.next_up(scene, hester, "What about you, Ivo?") is ivo                        # the one named answers
    scene.asked = wren                                                                       # someone spoke to her from outside a line
    assert talk.next_up(scene, hester, "What about you, Ivo?") is wren and scene.asked is None
    scene.leave(ivo)
    assert scene.members == [wren, hester] and scene.ever == [wren, ivo, hester] and scene.key() == frozenset(("wren", "hester"))
    assert talk.next_up(scene, hester, "Ivo?") is wren
    assert talk.names(["Ivo"]) == "Ivo" and talk.names(["Ivo", "Wren"]) == "Ivo and Wren" and talk.names(["A", "B", "C"]) == "A, B and C"


@pytest.mark.asyncio
async def test_speaking_to_someone_in_a_talk_joins_it_and_all_hear_each_line(world):
    wren, ivo, hester = world.agents
    backend = wren.backend
    seen = {}

    def hester_speaks():
        seen["answer"] = opens(hester, ivo, "Wire? I need a length for the still, Ivo.")
        seen["talks"] = (len(world.talks), world.talking_with(hester) is not None, sorted(a.identity.name for a in world.talking_among(hester)))
        seen["woken"] = (ivo._wake.is_set(), wren._wake.is_set())
    world.between = [hester_speaks]
    backend.script = [says("Some, by the river."), says("A length I can spare."), says("I'll take it."), says("Good. I'm off.", goodbye=True),
                      says("Bring it by tonight."), says("I will. Goodbye.", goodbye=True)]
    opens(ivo, wren, "Found any wire?")
    await turn(wren)
    assert seen["answer"] == "said it to Ivo; he heard you, and so did Wren: you are in their talk now"
    assert seen["talks"] == (1, True, ["Ivo", "Wren"]) and seen["woken"] == (False, False)
    who = [p[0] for p in prompts(world)]
    assert [w.split(",")[0].removeprefix("You are ").rstrip(".") for w in who] == ["Wren", "Ivo", "Hester", "Wren", "Ivo", "Hester"]
    # Wren answered Ivo; Hester spoke to Ivo, so he answers; then whoever has waited longest (Hester, then Wren, who says goodbye and
    # leaves the two of them to it, then Ivo)
    assert "face to face with Wren and Hester" in prompts(world)[1][1] and "talking with Wren and Hester." in prompts(world)[1][2]
    assert "face to face with Ivo and Wren" in prompts(world)[2][1]
    assert "face to face with Ivo," in prompts(world)[5][1] and "talking with Ivo." in prompts(world)[5][2]   # two again
    assert "With several talking, name the one you mean a line for" in prompts(world)[2][2]
    assert "With several talking" not in prompts(world)[5][2] and "With several talking" not in prompts(world)[0][2]
    assert lines(wren, "inbox") == [("Ivo", "Found any wire?"), ("Hester", "Wire? I need a length for the still, Ivo."),
                                    ("Ivo", "A length I can spare."), ("Hester", "I'll take it.")]       # all of it, until she left
    assert lines(hester, "inbox") == [("Ivo", "A length I can spare."), ("Wren", "Good. I'm off."), ("Ivo", "Bring it by tonight.")]
    assert lines(ivo, "inbox") == [("Wren", "Some, by the river."), ("Hester", "Wire? I need a length for the still, Ivo."),
                                   ("Hester", "I'll take it."), ("Wren", "Good. I'm off."), ("Hester", "I will. Goodbye.")]
    assert all(a.state.pending_inbox() == [] for a in world.agents)
    assert talked(wren) == [{"name": "Ivo", "among": ["Ivo", "Hester"], "turns": 4, "ended": "Wren", "agent": True}]
    assert talked(ivo) == [{"name": "Wren", "among": ["Wren", "Hester"], "turns": 6, "ended": "Hester", "agent": True}]
    assert talked(hester) == [{"name": "Wren", "among": ["Wren", "Ivo"], "turns": 6, "ended": "Hester", "agent": True}]
    assert world.talks == {} == world.among and world.talks_since == {}
    assert all(not a.talking.locked() for a in world.agents)
    now = time.time()
    with hester.acting():
        assert talk.parting(hester.state, "wren", now)["by"] == "Wren" and talk.parting(hester.state, "ivo", now)["by"] == "Hester"
    assert wren.state.meta("talked:hester") and wren.state.meta("talked:ivo") and hester.state.meta("company:wren")


async def three_talking(world, then):
    """Ivo opens to Wren, Hester joins in the first pause, and `then` happens in the second."""
    wren, ivo, hester = world.agents
    world.between = [lambda: opens(hester, ivo, "Morning, Ivo."), then]
    opens(ivo, wren, "Morning.")
    await turn(wren)


@pytest.mark.asyncio
async def test_a_talk_of_several_trails_off_only_when_each_other_has_had_nothing_to_say(world):
    wren, ivo, hester = world.agents
    wren.backend.script = [says("Morning."), says("Morning, both."), QUIET, says("Cold, though."), QUIET, QUIET, says("Never said.")]
    await three_talking(world, lambda: None)
    assert [t["ended"] for a in world.agents for t in talked(a)] == ["silence"] * 3          # one silence wasn't the end; two in a row were
    assert [t["turns"] for t in talked(wren)] == [6] and wren.backend.script == [says("Never said.")]
    assert not any(a._wake.is_set() for a in world.agents)                                # a silence: no one has anything to do


@pytest.mark.asyncio
async def test_one_of_several_who_walks_off_is_out_of_it_and_the_rest_go_on(world):
    wren, ivo, hester = world.agents

    def hester_leaves():
        hester.state.update_agent(location="shelter")
    wren.backend.script = [says("Morning."), says("Morning, both."), says("Where did she go?"), says("No idea. Bye.", goodbye=True)]
    await three_talking(world, hester_leaves)
    assert talked(hester) == [{"name": "Wren", "among": ["Wren", "Ivo"], "turns": 2, "ended": "parted", "agent": True}]
    assert hester._wake.is_set() and lines(hester, "inbox") == [("Ivo", "Morning, both.")]     # she heard none of the rest
    assert [(t["turns"], t["ended"]) for t in talked(wren) + talked(ivo)] == [(4, "Ivo"), (4, "Ivo")]
    with wren.acting():
        assert talk.parting(wren.state, "hester", time.time()) is None                         # she said no goodbye
    assert world.talks == {} == world.among


@pytest.mark.asyncio
async def test_one_of_several_whose_line_it_is_and_who_has_run_out_is_out_of_it(world, monkeypatch):
    wren, ivo, hester = world.agents
    wren.backend.script = [says("Morning."), says("Morning, both."), says("Well."), says("Bye.", goodbye=True)]
    await three_talking(world, lambda: monkeypatch.setattr(type(hester.state), "budget_exceeded", lambda self: self is hester.state))
    assert [t["ended"] for t in talked(hester)] == ["budget"] and [t["turns"] for t in talked(hester)] == [2]
    assert [t["ended"] for t in talked(wren)] == [talked(ivo)[0]["ended"]] and talked(wren)[0]["turns"] == 4


@pytest.mark.asyncio
async def test_what_one_says_between_lines_of_a_talk_of_several_is_heard_by_all_of_them(world):
    wren, ivo, hester = world.agents
    seen = {}

    def aside():
        seen["answer"] = opens(hester, wren, "And the gate's shut, Wren.")
        seen["woken"] = wren._wake.is_set() or ivo._wake.is_set()
    wren.backend.script = [says("Morning."), says("Morning, both."), says("Shut? Bye then.", goodbye=True), QUIET, QUIET]
    await three_talking(world, aside)
    assert seen == {"answer": "said it to Wren; she heard you", "woken": False}
    assert ("Hester", "And the gate's shut, Wren.") in lines(ivo, "inbox") and ("Hester", "And the gate's shut, Wren.") in lines(wren, "inbox")
    assert all(a.state.pending_inbox() == [] for a in world.agents)
    assert wren.backend.calls[2]["system"].startswith("You are Wren")                         # the one she spoke to has the next line


@pytest.mark.asyncio
async def test_one_spoken_to_by_someone_in_a_talk_joins_it_at_their_turn_and_answers(world):
    wren, ivo, hester = world.agents
    seen = {}

    async def hesters_turn():
        seen["answer"] = opens(ivo, hester, "Hester, come and hear this.")                      # he is in a talk; she isn't
        seen["woken"] = hester._wake.is_set()
        hester._wake.clear()
        with hester.acting():
            await hester.tick("event")                                                        # her turn joins it, with no call
        seen["calls"], seen["among"] = len(wren.backend.calls), sorted(a.identity.name for a in world.talking_among(hester))
        seen["tasks"] = len(world.talks)

    async def wait(seconds):
        if not seen:
            await hesters_turn()
    import app.talk as T
    T.wait, real = wait, T.wait
    try:
        wren.backend.script = [says("Morning."), says("Hear what?"), says("Nothing much. Bye.", goodbye=True), QUIET, QUIET]
        opens(ivo, wren, "Morning.")
        await turn(wren)
    finally:
        T.wait = real
    assert seen == {"answer": "said it to Hester; she heard you", "woken": True, "calls": 1, "among": ["Ivo", "Wren"], "tasks": 1}
    assert wren.backend.calls[1]["system"].startswith("You are Hester")                       # she answers what he said to her
    assert [t["ended"] for t in talked(hester)] != []


@pytest.mark.asyncio
async def test_who_can_join_a_talk(tmp_path, monkeypatch):
    world = build(tmp_path, monkeypatch, [WREN, IVO, HESTER, TOBIN])
    try:
        wren, ivo, hester, tobin = world.agents
        going = asyncio.Future()
        assert world.join(wren, hester) is False                                             # no talk to join
        world.talks[frozenset(("wren", "ivo"))] = going
        world.talks_since[frozenset(("wren", "ivo"))] = 5.0
        assert world.join(wren, hester) is False                                             # a talk the world knows no scene for
        scene = world.among[frozenset(("wren", "ivo"))] = talk.Scene([wren, ivo], "ruins")
        monkeypatch.setattr(talk, "SCENE_MOST", 3)
        assert world.join(ivo, hester) is True and scene.members == [wren, ivo, hester] and scene.asked is ivo
        key = frozenset(("wren", "ivo", "hester"))
        assert world.talks == {key: going} and world.talks_since == {key: 5.0} and world.among == {key: scene}
        assert world.talking_among(hester) == [wren, ivo] and world.talking_among(tobin) == [] and world.talking_with(hester) is wren
        assert world.join(wren, hester) is False and scene.members == [wren, ivo, hester]    # in one already (this one)
        assert world.join(wren, tobin) is False and tobin not in scene.members               # full
        monkeypatch.setattr(talk, "SCENE_MOST", 4)
        assert world.join(wren, tobin, asked=tobin) is True and scene.asked is tobin and len(scene.members) == 4
        assert talk.SCENE_MOST == 4
        scene.leave(tobin)
        world.rekey(frozenset(("wren", "ivo", "hester", "tobin")), scene)
        assert list(world.talks) == [key] == list(world.among)
        world.rekey(frozenset(("nobody",)), scene)                                           # nothing by that name: nothing changes
        assert list(world.talks) == [key]
        world.forget(scene)
        assert world.talks == {} == world.among and world.talks_since == {}
        going.cancel()
        done = asyncio.Future()
        done.set_result(None)
        world.talks[frozenset(("wren", "ivo"))], world.among[frozenset(("wren", "ivo"))] = done, talk.Scene([wren, ivo])
        assert world.join(wren, hester) is False and world.talking_among(wren) == []         # a talk that is over
    finally:
        W.set_active(W.load(Settings()))


def test_the_most_in_one_talk():
    assert talk.SCENE_MOST == 5


def test_why_one_of_several_is_out_of_a_talk(world, monkeypatch):
    from app import sleep as sleepmod, stats
    wren = world.agents[0]
    assert talk.out(wren.state, "ruins", True) is None and talk.out(wren.state, "ruins", False) is None
    assert talk.out(wren.state, "shelter", False) == "parted"
    monkeypatch.setattr(type(wren.state), "budget_exceeded", lambda self: True)
    assert talk.out(wren.state, "ruins", True) == "budget" and talk.out(wren.state, "ruins", False) is None
    monkeypatch.setattr(stats, "exhausted", lambda state: True)
    assert talk.out(wren.state, "ruins", True) == "too tired" and talk.out(wren.state, "ruins", False) is None
    monkeypatch.setattr(sleepmod, "asleep", lambda state: True)
    assert talk.out(wren.state, "ruins", True) == "asleep" == talk.out(wren.state, "ruins", False)
    assert talk.out(wren.state, "shelter", True) == "parted"


@pytest.mark.asyncio
async def test_a_line_holds_everyone_in_the_talk_or_no_one(world, monkeypatch):
    wren, ivo, hester = world.agents
    held = await talk.hold([wren, ivo, hester])
    assert [a.identity.key for a in held] == ["hester", "ivo", "wren"] and all(a.talking.locked() for a in world.agents)
    talk.release(held)
    assert not any(a.talking.locked() for a in world.agents)
    monkeypatch.setattr(talk, "LOCK_WAIT", 0.02)
    await ivo.talking.acquire()                                                              # a turn of his own
    assert await talk.hold([wren, ivo, hester]) is None
    assert not hester.talking.locked() and not wren.talking.locked() and ivo.talking.locked()


@pytest.mark.asyncio
async def test_the_world_turn_after_a_talk_of_several_says_who_it_was_with_and_who_left(world):
    wren, ivo, hester = world.agents
    wren.backend.script = [says("Morning."), says("Morning, both."), says("I'm off.", goodbye=True, then="fetch water"), QUIET, QUIET]
    await three_talking(world, lambda: None)
    for agent, line in ((hester, "- you talked with Wren and Ivo (3 lines; you said goodbye)"),
                        (wren, "- you talked with Ivo and Hester (4 lines; it trailed off)")):
        agent.backend.script = [QUIET]
        with agent.acting():
            await agent.tick("event")
        assert line in agent.backend.calls[-1]["messages"][0]["content"]
    with ivo.acting():
        ivo.state.log("talk", name="Wren", among=["Wren", "Hester"], turns=2, ended="Hester", agent=True)
        ivo.state.log("talk", name="Wren", turns=2, ended="Wren", agent=True)
        ivo.backend.script = [QUIET]
        await ivo.tick("event")
    seen = ivo.backend.calls[-1]["messages"][0]["content"]
    assert "- you talked with Wren and Hester (2 lines; Hester said goodbye)" in seen
    assert "- you talked with Wren (2 of your lines; Wren said goodbye)" in seen              # between two, as it was


@pytest.mark.asyncio
async def test_one_who_cant_join_a_full_talk_is_heard_only_by_the_one_spoken_to(world, monkeypatch):
    wren, ivo, hester = world.agents
    monkeypatch.setattr(talk, "SCENE_MOST", 2)
    seen = {}

    def hester_speaks():
        seen["answer"] = opens(hester, ivo, "Ivo, a word when you're done.")
        seen["asked"] = next(iter(world.among.values())).asked
    world.between = [hester_speaks]
    wren.backend.script = [says("Morning."), says("Bye.", goodbye=True)]
    opens(ivo, wren, "Morning.")
    await turn(wren)
    assert seen == {"answer": "said it to Ivo; he heard you", "asked": None}
    assert ("Hester", "Ivo, a word when you're done.") not in lines(wren, "inbox")           # not in it: not overheard
    assert [m["sender"] for m in ivo.state.pending_inbox()] == ["Hester"]                    # his to answer, after
