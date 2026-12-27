"""The second world (docs/DESIGN-world-packs.md, phase 6b): Ashfall, a small wasteland pack in worlds/ashfall, as the test that the engine
has no Pip in it. A simulated day runs with fake models: every word sent to them (the agent's prompts and tools, the narrator's tasks) and
every chat command's answer is recorded, and none of it may name anything of Pip's world."""
import asyncio
import json
import re
import time
import os
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app import commands
from app import modules as M
from app import world_pack as W
from app.config import Settings
from app.llm.base import LLMResponse, ToolCall, Usage

ASHFALL = Path(__file__).resolve().parent.parent / "worlds" / "ashfall"
PIPS_WORLD = re.compile(r"\b(Pip|Pip's|workshop|gardens?|tomato\w*|carrot\w*|Marigold|junkyard|woods|brass|clockwork|cottage|library)\b", re.I)
MODULES = ["cutaway", "scrap-heap", "shed", "round-tree", "pine-tree", "bench", "standing-stones", "lighthouse", "stall", "well", "outdoors",
           "market", "gathering", "crafting", "trade", "shelter", "raids", "village", "healer", "bedside", "paper", "signs"]


class Recorder:
    """A fake model that keeps every word it is sent, and answers from a script (each a response, or a function of the tools offered)."""
    name, vision = "recorder", True

    def __init__(self, script=()):
        self.script, self.texts = list(script), []

    async def complete(self, system, messages, tools, max_tokens):
        self.texts.append("\n".join([system] + [m.get("content") if isinstance(m.get("content"), str) else json.dumps(m, default=str)
                                                for m in messages] + [f"{t.name}: {t.description} {json.dumps(t.parameters)}" for t in tools]))
        r = self.script.pop(0) if self.script else None
        return (r(tools) if callable(r) else r) or LLMResponse(text="...", usage=Usage(1, 1))


def act(tool, **args):
    return tool, args


class Day:
    """The agent's side of the day: each turn, the next of `plan` once its tool is offered and she isn't on the road (else she waits)."""
    def __init__(self, state, plan):
        self.state, self.plan = state, list(plan)

    def __call__(self, tools):
        sess = self.state.session()
        if not self.plan or (sess and sess["kind"] == "walk") or self.plan[0][0] not in {t.name for t in tools}:
            return None
        tool, args = self.plan.pop(0)
        return LLMResponse(text="", tool_calls=[ToolCall(id=f"c{time.time_ns()}", name=tool, arguments=args)], usage=Usage(1, 1))


DAY = [act("note_to_self", section="diary", text="The door seal is going again."), act("go_to", place="ruins"), act("gather", minutes=30),
       act("eat", item="tinned beans"), act("where_to", what="wire"), act("go_to", place="village"), act("say", to="Marta", text="Any work?"),
       act("go_to", place="home"), act("start_project", name="Door seal", goal="keep the ash out", steps=[{"name": "cut the rubber", "minutes": 30}]),
       act("recall", query="door"), act("feel", emotion="fear"),
       act("experiment", project="Door seal", hypothesis="tyre rubber seals better than cloth"),    # before the work: a good session finishes the project
       act("work_on", project="Door seal", minutes=30), act("set_activity", activity="mending", minutes=30),
       act("rest", minutes=60), act("sleep")]


@pytest.fixture
def ashfall():
    W.set_active(W.load(Settings(world_pack=str(ASHFALL))))
    yield W.active()
    W.set_active(W.load(Settings()))


def test_ashfall_is_a_world_of_its_own(ashfall):
    assert (ashfall.name, ashfall.agent.name, ashfall.agent.pronoun) == ("Ashfall", "Wren", "she")
    assert [n for _, n, _ in ashfall.modules] == MODULES and {w for w, _, _ in ashfall.modules} == {"std", "pack"}
    assert list(M.world_modules(Settings(world_pack=str(ASHFALL)))) == MODULES
    assert not PIPS_WORLD.search("\n".join(f.read_text() for f in ASHFALL.rglob("*") if f.is_file() and f.suffix in (".md", ".json")))


DAYS = [datetime(2026, 3, 9, 7), datetime(2026, 7, 21, 7), datetime(2026, 11, 2, 7)] + [
    datetime(2026, 1, 1, 7) + timedelta(days=12 * i) for i in range(int(os.environ.get("ASHFALL_MORE_DAYS", "0")))]   # more, by hand


@pytest.mark.parametrize("start", DAYS, ids=[d.date().isoformat() for d in DAYS])
async def test_a_day_in_ashfall_has_nothing_of_pips_world_in_it(tmp_path, ashfall, monkeypatch, start):
    from app.loop import Agent
    from app.pacing import get_policy
    from app.state import State
    clock = [start.timestamp()]
    monkeypatch.setattr(time, "time", lambda: clock[0])
    monkeypatch.delenv("TOOLS", raising=False)
    s = Settings(world_pack=str(ASHFALL), db_path=str(tmp_path / "a.db"), persona_path="/nonexistent", pacing="manual", min_tick_interval=0,
                 sleep=True, emotions="on", night_pass="apply", reflect_hour=21, modules="on", module_library="on", module_runner="local",
                 happenings="on", precedents="on")
    s.tools = Settings.from_env().tools + ["program"]
    st = State(s)
    narrator = Recorder()
    agent_llm = Recorder([Day(st, DAY * 3)] * 200)
    agent = Agent(s, st, agent_llm, get_policy(s), gm_backend=narrator)
    for step in range(48):                                   # a day, half an hour at a time
        clock[0] += 1800
        if step == 2:
            agent.receive("Morning. Did the ash get in last night?", "Travis")
        agent.check_world()
        await agent.resolve_world()
        await agent._tick("timer")
    assert {m["name"]: m["status"] for m in st.modules()} == {n: "live" for n in MODULES}
    did = {e["data"]["tool"] for e in st.events(1000) if e["kind"] == "tool"}
    assert {"go_to", "gather", "eat", "start_project", "work_on", "rest", "note_to_self"} <= did
    people = {c["name"]: (c["kind"], c["place"]) for c in st.characters()}
    assert people["Marta"] == ("villager", "village") and len(people) >= 1                 # villagers live at the village (one a day)
    said_to = [e["data"] for e in st.events(1000) if e["kind"] == "say" and e["data"].get("to_name") == "Marta"]
    results = [e["data"]["result"] for e in st.events(1000) if e["kind"] == "tool" and e["data"]["tool"] == "say"]
    assert said_to and any(r.startswith("said it to Marta") for r in results)               # in person, at the village
    assert len(agent_llm.texts) > 30 and narrator.texts
    said = agent_llm.texts + narrator.texts + [commands.answer(st, s, "/" + c) for c in commands._HANDLERS]
    leaks = sorted({PIPS_WORLD.search(t).group(0) + ": ..." + t[max(0, PIPS_WORLD.search(t).start() - 60): PIPS_WORLD.search(t).end() + 60]
                    for t in said if PIPS_WORLD.search(t)})
    assert leaks == []
    assert "Wren" in agent_llm.texts[0] and "health" in agent_llm.texts[0] and "radiation" in agent_llm.texts[0]
    # Precedents (docs/DESIGN-precedents.md), from two modules shaped differently: an outing (about the place) and an experiment on
    # a project (about its craft). Back at the ruins later in the day, the morning's outing comes to mind.
    tried = st.precedents()
    assert {"module:gathering", "module:crafting"} <= {p["source"] for p in tried}
    outing = next(p for p in tried if p["source"] == "module:gathering")
    assert outing["situation"].startswith("scavenging at the ruins") and outing["subject"] == "the ruins" and outing["place"] == "ruins"
    guess = next(p for p in tried if p["source"] == "module:crafting")
    assert guess["approach"] == "tyre rubber seals better than cloth" and guess["situation"] == "Door seal: an experiment"
    assert any("You've been here before:\n- " in t and "scavenging at the ruins" in t for t in agent_llm.texts)


# --- what a pack chooses, and the engine adapting to it -----------------------------------------------------------------------------
def pack(tmp_path, modules, own=()):
    from tests.test_world_pack import pack_dir
    d = pack_dir(tmp_path, modules=modules)
    for name in own:
        (d / "modules").mkdir(exist_ok=True)
        (d / "modules" / f"{name}.json").write_text(json.dumps({"name": name, "kind": "rule", "api": 1, "hooks": ["on_install"]}))
        (d / "modules" / f"{name}.py").write_text("def on_install(ctx):\n    return {}\n")
    return d


def test_a_pack_names_the_engines_modules_and_its_own(tmp_path):
    d = pack(tmp_path, ["std:sky", {"module": "ashfall:still", "params": {"rate": 2}}, {"module": "std:gathering", "params": {"speed": 3}}], ["still"])
    p = W.load(Settings(world_pack=str(d)))
    assert p.modules == (("std", "sky", {}), ("pack", "still", {"rate": 2}), ("std", "gathering", {"speed": 3}))
    assert p.module("still")[0]["name"] == "still" and "def on_install" in p.module("still")[1]
    pips = W.load(Settings()).modules                                               # Pip's world names its own: the engine's and its three
    assert [n for w, n, _ in pips if w == "pack"] == ["gallery-wall", "stall-pictures", "home"] and len(pips) == len(M.RULES) + 3
    bare = pack(tmp_path / "bare", None, [])
    assert W.load(Settings(world_pack=str(bare))).modules is None                    # a pack that names none: everything the engine ships
    try:
        W.set_active(p)
        got = M.world_modules(Settings(world_pack=str(d), work_speed=5.0, hemisphere="south"))
        assert list(got) == ["sky", "still", "gathering"]
        assert got["still"][0]["params"] == {"rate": 2} and got["gathering"][0]["params"]["speed"] == 3   # the pack's params over the settings'
        assert got["sky"][0]["params"]["hemisphere"] == "south"
    finally:
        W.set_active(W.load(Settings()))
    crafting = M.world_modules(Settings(work_speed=5.0))["crafting"][0]["params"]       # the settings' over the module's own, which stay
    assert crafting["speed"] == 5.0 and crafting["abilities"] == M.library("crafting")[0]["params"]["abilities"]
    try:
        W.set_active(p)
        assert got["gathering"][0]["belongings"]["gives"] == []                       # a pack with no items.json has no kinds of thing
    finally:
        W.set_active(W.load(Settings()))


EACH = ('each of `modules` is "std:<name>" (the engine\'s), "ashfall:<name>" (the pack\'s own, in modules/), or '
        '{"module": ..., "params": {...}}')


@pytest.mark.parametrize("modules,why", [
    ("std:sky", "`modules` is a list"), (["sky"], EACH), (["std:Sky"], EACH), (["other:sky"], EACH), ([{"module": "std:sky", "params": []}], EACH),
    ([3], EACH), (["std:nope"], "no module std:nope: the engine ships none by that name"),
    (["ashfall:still"], "no module ashfall:still: modules/still.json and .py are needed"), (["std:sky", "std:sky"], "each module once in `modules`")])
def test_a_pack_that_names_its_modules_wrongly_is_refused(tmp_path, modules, why):
    d = pack(tmp_path, modules)
    with pytest.raises(W.PackError) as e:
        W.load(Settings(world_pack=str(d)))
    assert str(e.value) == f"world pack {d}: {why}"


def test_a_pack_module_must_be_called_what_its_file_is(tmp_path):
    d = pack(tmp_path, ["ashfall:still"], ["still"])
    (d / "modules" / "still.json").write_text(json.dumps({"name": "other", "kind": "rule", "api": 1}))
    try:
        W.set_active(W.load(Settings(world_pack=str(d))))
        with pytest.raises(W.PackError, match="modules/still.json names itself 'other'"):
            M.world_modules(Settings(world_pack=str(d)))
    finally:
        W.set_active(W.load(Settings()))


def test_a_world_without_seeds_gathers_none_and_designs_nothing_for_crops(ashfall):
    from app import creations as cr
    got = M.world_modules(Settings(world_pack=str(ASHFALL)))
    assert got["gathering"][0]["belongings"] == {"takes": [], "gives": ["tool", "material", "food"], "most": 20}
    menu = "\n".join(cr.menu(False))
    assert "crop_ripe" not in menu and "hurry_crops" not in menu and "visitor (someone comes to talk to Wren)" in menu   # Pip's world's, not this one's


def test_a_stat_can_change_faster_away_from_home(tmp_path, ashfall):
    from app import stats as stats_mod
    from app.state import State
    d = stats_mod.declared(Settings(world_pack=str(ASHFALL)))["radiation"]
    assert stats_mod.rate(d, "idle", False) == -0.01 and stats_mod.rate(d, "idle", False, away=True) == 0.03
    assert stats_mod.rate({"per_hour": 0.1}, "idle", False, away=True) == 0.1
    s = Settings(world_pack=str(ASHFALL), db_path=str(tmp_path / "a.db"), persona_path="/x")
    st = State(s)
    st.update_agent(radiation=0.5, updated_at=time.time() - 3600)
    st.apply_decay()
    assert st.agent()["radiation"] == pytest.approx(0.49, abs=1e-3)                  # at home in the shelter it falls
    st.update_agent(location="ruins", updated_at=time.time() - 3600)
    st.apply_decay()
    assert st.agent()["radiation"] == pytest.approx(0.52, abs=1e-3)                  # out in the ruins it builds
    st.update_agent(location="shelter", updated_at=time.time() - 3600)
    st.start_session(0, 0, 10, time.time() + 600, kind="walk", target="ruins")
    st.apply_decay()
    assert st.agent()["radiation"] == pytest.approx(0.55, abs=1e-3)                  # and on the road


def test_the_guide_tells_of_stakes_only_where_a_stat_can_run_out(ashfall):
    from app import guide
    s = Settings(world_pack=str(ASHFALL), sleep=True)
    assert "Out here you can get hurt." in guide.render({"say"}, s, False)
    assert "Out here you can get hurt." not in guide.render({"say"}, Settings(world_pack=str(ASHFALL), stats={"health": {"at_zero": None},
                                                                                                     "radiation": {"at_zero": None}}), False)


def test_coming_home_is_never_a_first_in_any_world(tmp_path, ashfall):
    from app.state import State
    st = State(Settings(world_pack=str(ASHFALL), db_path=str(tmp_path / "a.db"), persona_path="/x"))
    st.log("arrived", place="shelter")
    assert "firsts" not in st.events(1)[0]["data"]
    st.log("arrived", place="ruins")
    assert [f["key"] for f in st.events(1)[0]["data"]["firsts"]] == ["place:ruins"]


def test_a_pack_modules_own_params_and_belongings_are_kept_to_the_world(tmp_path):
    d = pack(tmp_path, [{"module": "ashfall:still", "params": {"b": 2}}, "ashfall:bare", {"module": "std:sky"}], ["still", "bare"])
    (d / "modules" / "still.json").write_text(json.dumps({"name": "still", "kind": "rule", "api": 1, "params": {"a": 1, "b": 1},
                                                          "belongings": {"takes": ["food", "seed"], "gives": ["tool"], "most": 2}}))
    (d / "items.json").write_text(json.dumps({"kinds": ["food", "tool"]}))
    try:
        W.set_active(W.load(Settings(world_pack=str(d))))
        got = M.world_modules(Settings(world_pack=str(d)))
        assert got["still"][0]["params"] == {"a": 1, "b": 2} and got["still"][0]["belongings"] == {"takes": ["food"], "gives": ["tool"], "most": 2}
        assert "params" not in got["bare"][0] and "belongings" not in got["bare"][0]       # nothing added to a module that has none
        assert W.load(Settings(world_pack=str(d))).modules[2] == ("std", "sky", {})
    finally:
        W.set_active(W.load(Settings()))


async def test_a_world_that_doesnt_run_a_shipped_module_switches_it_off(tmp_path):
    from app.state import State
    from tests.test_modules import live, rule
    s = Settings(db_path=str(tmp_path / "a.db"), persona_path="/x", module_library="on", modules="on", module_runner="local")
    st = State(s)
    garden = live(st, {**M.library("garden")[0], "params": M.library("garden")[0]["params"]}, M.library("garden")[1], author=M.SHIPPED)
    gone = live(st, rule(name="retired"), "x", author=M.SHIPPED)
    own = live(st, rule(name="mine"), "x", author="world")
    thing = live(st, rule(kind="thing", name="clockwork", subject="Gear Clock"), "x", author=M.SHIPPED)
    try:
        W.set_active(W.load(Settings(world_pack=str(ASHFALL))))
        await M.offer_library(st, Settings(world_pack=str(ASHFALL), db_path=s.db_path, module_library="on", modules="on"), M.LocalRunner())
    finally:
        W.set_active(W.load(Settings()))
    status = {m["id"]: (m["status"], m.get("note")) for m in st.modules()}
    assert status[garden["id"]] == ("disabled", "this world doesn't include it")
    assert status[gone["id"]] == ("disabled", "the engine no longer ships it")
    assert status[own["id"]][0] == "live" and status[thing["id"]][0] == "live"         # the world's own, and a creation's workings, stay


def test_without_a_home_named_the_agent_is_home_at_home(tmp_path):
    from app.state import State
    from tests.test_world_pack import pack_dir
    d = pack_dir(tmp_path)
    (d / "stats.json").write_text(json.dumps({"dust": {"start": 0.5, "per_hour": 0.0, "away_per_hour": 0.1, "asleep_per_hour": -0.1}}))
    s = Settings(world_pack=str(d), db_path=str(tmp_path / "a.db"), persona_path="/x")
    try:
        W.set_active(W.load(s))
        st = State(s)
        st.update_agent(location="home", updated_at=time.time() - 3600)
        st.apply_decay()
        assert st.agent()["dust"] == pytest.approx(0.5, abs=1e-3)
        st.update_agent(activity="sleeping", updated_at=time.time() - 3600)
        st.apply_decay()
        assert st.agent()["dust"] == pytest.approx(0.4, abs=1e-3)
    finally:
        W.set_active(W.load(Settings()))


def test_the_menu_of_this_worlds_sensors_and_helpers_word_for_word(ashfall):
    from app import creations as cr
    m = cr.menu(False)
    assert m[3] == ("sensor: it notices something and reacts; `condition` is one of visitor (someone comes to talk to Wren), dawn, dusk, "
                    "hurt (Wren is badly hurt), dosed (Wren has taken in too much radiation), hungry (Wren is hungry); `alert` is a short line "
                    "describing how it reacts")
    assert m[4] == ("helper: it regularly helps in one of these ways (`effect`): find (it turns up small useful things; give `finds`: 2-4 kinds "
                    "of thing it would find), purify (it cleans water or air, so Wren takes in less radiation), mend (Wren feels a little patched "
                    "up); give `line` (one sentence describing what it does) and `every_minutes`")


@pytest.mark.asyncio
async def test_a_water_filter_wren_makes_keeps_the_radiation_down(tmp_path, ashfall):
    from app import creations as cr
    from tests.test_workings import NOW, workings
    caps = {"helper": {"effect": "purify", "line": "The filter drips clean water into the can.", "every_minutes": 240}}
    import random
    raw = {"name": "Water Filter", "description": "a filter", "capabilities": [{"type": "helper", **caps["helper"]}]}
    spec = cr.sanitize_spec(raw, {"name": "x"}, "sound", [], random.Random(1))[2]
    assert spec["capabilities"]["helper"] == {"effect": "purify", "line": "The filter drips clean water into the can.", "every_minutes": 240}
    s, st, agent, c, m = await workings(tmp_path, caps, world_pack=str(ASHFALL))
    st.update_agent(radiation=0.5)
    assert await M.step(st, s, None, NOW + 241 * 60) is False
    assert round(st.agent()["radiation"], 3) == 0.47 and M.perception(st) == ["Things in the world:", "- The filter drips clean water into the can."]
    assert cr.at_work(st, caps, NOW)["helper"] == {**caps["helper"], "does": "affect:radiation:-0.03", "can": True}


def test_what_a_happening_finds_or_needs_mending_is_this_worlds(tmp_path, ashfall):
    import random
    from app import happenings as H
    from app.state import State
    s = Settings(world_pack=str(ASHFALL), db_path=str(tmp_path / "a.db"), persona_path="/x")
    st = State(s)
    flats = {e[0] for e in json.loads((ASHFALL / "items.json").read_text())["finds"]["flats"]}
    for seed in range(20):
        (found,) = H.decide(st, s, {"category": "salvage", "tone": "good", "severity": "medium", "effects": [{"kind": "item"}]},
                            time.time(), random.Random(seed))["effects"]
        assert found["name"] in flats                                                  # what turns up is what the wild places have
    from app import finds
    materials = {e[0] for table in json.loads((ASHFALL / "items.json").read_text())["finds"].values() for e in table if e[1] == "material"}
    mend = finds.mending()                                                             # what a thing that broke may need: this world's materials
    assert mend["things"] and set(mend["things"]) <= materials and "brass wire" not in mend["things"] and mend["qty"][0] >= 1
    named = H.decide(st, s, {"category": "salvage", "tone": "good", "effects": [{"kind": "item", "name": "copper wire"}]}, time.time(), random.Random(1))
    assert named["effects"][0]["name"] == "copper wire"
    with pytest.raises(ValueError, match="nothing called brass wire is found in this world"):
        H.decide(st, s, {"category": "salvage", "tone": "good", "effects": [{"kind": "item", "name": "brass wire"}]}, time.time(), random.Random(1))


def test_a_world_with_nothing_to_find_finds_nothing(tmp_path):
    import random
    from app import happenings as H
    from app.state import State
    from tests.test_world_pack import pack_dir
    d = pack_dir(tmp_path)
    s = Settings(world_pack=str(d), db_path=str(tmp_path / "a.db"), persona_path="/x")
    try:
        W.set_active(W.load(s))
        st = State(s)
        with pytest.raises(ValueError, match="^nothing is found in this world$"):
            H.decide(st, s, {"category": "found", "tone": "good", "effects": [{"kind": "item"}]}, time.time(), random.Random(1))
    finally:
        W.set_active(W.load(Settings()))


def test_the_ruins_can_be_browsed_and_the_flats_cannot(tmp_path, ashfall):
    from app import places
    from app import tools as T
    from app.state import State
    s = Settings(world_pack=str(ASHFALL), db_path=str(tmp_path / "a.db"), persona_path="/x")
    st = State(s)
    reg = places.registry(st, s, None)
    assert reg["ruins"].kind == "yard" and reg["flats"].kind == "wild"
    assert T.listed_here("browse", reg["ruins"]) and not T.listed_here("browse", reg["flats"]) and not T.listed_here("browse", None)
    assert not T.listed_here("gather", reg["village"])                                 # it lists nothing to do
    assert "browse" in {t.name for t in T.specs_for({"browse": T.REGISTRY["browse"]}, "ruins", reg["ruins"])}


def test_a_wild_place_with_nothing_listed_has_nothing_to_find(tmp_path):
    from app import happenings as H
    from tests.test_world_pack import pack_dir
    d = pack_dir(tmp_path)
    (d / "places.json").write_text(json.dumps({"home": {"key": "camp"}, "start": [{"key": "dunes", "kind": "wild", "description": "dunes"},
                                                                                  {"key": "pit", "kind": "yard", "description": "a pit"}]}))
    (d / "items.json").write_text(json.dumps({"kinds": ["material"], "finds": {"pit": [["bolts", "material", 1, [1, 2], "bolts", {}]]}}))
    try:
        W.set_active(W.load(Settings(world_pack=str(d))))
        assert H._tables("wild") == [] and [e[0] for e in H._tables("yard")] == ["bolts"]
        assert [e[0] for e in H._tables("sight")] == ["bolts"]                         # none of that kind: anything the world has
    finally:
        W.set_active(W.load(Settings()))


def test_the_app_starts_ashfall_with_ashfalls_belongings(tmp_path):
    """Live, 2026-11-15: the app made its State before the agent set the active world, so Wren started with Pip's seeds."""
    from fastapi.testclient import TestClient
    from app.llm.fake import FakeBackend
    from app.main import create_app
    W.set_active(W.load(Settings()))                                            # whatever ran before: Pip's world
    s = Settings(world_pack=str(ASHFALL), db_path=str(tmp_path / "a.db"), persona_path="/x", pacing="manual")
    try:
        with TestClient(create_app(s, FakeBackend())) as c:
            st = c.app.state.agent.state
            assert sorted(i["name"] for i in st.items()) == ["crowbar", "notched stick", "rad pills", "slate", "tinned beans", "wind rag"]   # her slate is her own
            assert st.agent()["location"] == "shelter"
    finally:
        W.set_active(W.load(Settings()))


def test_ashfall_has_six_agents_and_each_has_a_home_and_a_view(tmp_path):
    from fastapi.testclient import TestClient
    from app.llm.fake import FakeBackend
    from app.main import create_app
    pack = W.load(Settings(world_pack=str(ASHFALL)))
    assert [a.key for a in pack.agents] == ["wren", "ivo", "hester", "tobin", "sela", "marta"] and pack.agent.name == "Wren"
    homes = {a.key: a.home_place.get("key") for a in pack.agents[2:]}
    assert homes == {"hester": "cooperage", "tobin": "loft", "sela": "stillroom", "marta": "gatehouse"}
    assert all(pack.persona(a).startswith(f"You are {a.name}, ") for a in pack.agents[2:])
    assert {a.key: a.role for a in pack.agents} == {"wren": "survivor", "ivo": "scavenger", "hester": "villager", "tobin": "villager", "sela": "villager", "marta": "villager"}
    rests = {a.key: dict(a.temperament) for a in pack.agents}
    assert rests["hester"]["anger"] > rests["sela"].get("anger", 8) and rests["tobin"]["trust"] > rests["hester"]["trust"]   # grumpy, sunny
    assert rests["sela"]["fear"] > rests["tobin"]["fear"] and not rests["wren"] and not rests["ivo"]                         # and anxious
    assert pack.agent_named("marta").was == "Marta" and [a.key for a in pack.agents if a.was] == ["marta"]                    # the gate's villager, become an agent
    assert {a.key: a.stamina for a in pack.agents} == {"wren": 2_500_000, "ivo": 3_000_000, "hester": 2_000_000, "tobin": 3_000_000, "sela": 2_000_000, "marta": 1_500_000}
    ivo = pack.agent_named("ivo")
    assert ivo.home_place["key"] == "lockup" and pack.persona(ivo).startswith("You are Ivo, a scavenger")
    os.makedirs(tmp_path / "data")
    s = Settings(world_pack=str(ASHFALL), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual")
    try:
        with TestClient(create_app(s, FakeBackend())) as c:
            assert c.get("/state?agent=ivo").json()["agent"]["location"] == "lockup"
            assert c.get("/state").json()["agent"]["location"] == "shelter"
            ivos = c.app.state.world.agents[1].state
            assert sorted(i["name"] for i in ivos.items()) == ["crowbar", "notched stick", "rad pills", "tinned beans", "wind rag"]
            for path in ("/world/scene", "/world/map", "/standing", "/events?limit=5"):
                assert c.get(f"{path}{'&' if '?' in path else '?'}agent=ivo").status_code == 200, path
            assert c.get("/world/scene?agent=ivo").json()["agent"]["name"] == "Ivo"
            assert c.get("/state?agent=hester").json()["agent"]["location"] == "cooperage"
            hester = c.app.state.world.agents[2].state
            assert hester.meta("met:tobin") and hester.meta("met:sela") and hester.meta("met:wren") is None   # neighbours; strangers met by chance
            assert [e["baseline"] for e in c.get("/emotions?agent=hester").json()["emotions"] if e["name"] == "anger"] == [25]
    finally:
        W.set_active(W.load(Settings()))


@pytest.mark.asyncio
async def test_both_homes_are_laid_out_and_on_the_map(tmp_path):
    from app import loop, world_view
    from app.llm.fake import FakeBackend
    os.makedirs(tmp_path / "data")
    s = Settings(world_pack=str(ASHFALL), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual",
                 module_library="on", modules="on")
    try:
        world = loop.build(s, FakeBackend())
        await world.step()
        world.check()
        wren, ivo, *_ = world.agents
        spots = wren.state.map_positions()
        assert spots["shelter"] == (0.0, 0.0) and spots["lockup"] != (0.0, 0.0)               # the middle is the first home's
        for a, home in ((wren, "shelter"), (ivo, "lockup")):
            with a.acting():
                scene = world_view.scene_view(a.state, s, None, home)
            assert scene["place"]["key"] == home and len(scene["layout"]["shapes"]) > 20, home     # Ashfall's shelter layout, for any home
    finally:
        W.set_active(W.load(Settings()))


@pytest.mark.asyncio
async def test_the_scene_of_another_agents_home_names_its_owner(tmp_path):
    """Issue 7: an agent's home laid out as a cottage said "Someone's cabinet": the scene carries its owner, who is not a character."""
    from app import loop, others, world_view
    from app.llm.fake import FakeBackend
    os.makedirs(tmp_path / "data")
    s = Settings(world_pack=str(ASHFALL), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual",
                 module_library="on", modules="on")
    try:
        world = loop.build(s, FakeBackend())
        await world.step()
        wren, ivo, *_ = world.agents
        with wren.acting():
            others.meet(wren.state, ivo)
            scene = world_view.scene_view(wren.state, s, None, "lockup")
        assert scene["place"]["key"] == "lockup"
        assert scene.get("owner") == {"name": "Ivo", "about": "a scavenger"}          # exactly: no look, the owner is never drawn
        assert scene["lives_here"] is None                                         # an agent is not a character who lives there
    finally:
        W.set_active(W.load(Settings()))


@pytest.mark.asyncio
async def test_the_scene_of_an_agents_own_home_names_them_as_its_owner(tmp_path):
    """Issue 7: the acting agent's own home, a home of their own or the world's home, is theirs too."""
    from app import loop, world_view
    from app.llm.fake import FakeBackend
    os.makedirs(tmp_path / "data")
    s = Settings(world_pack=str(ASHFALL), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual",
                 module_library="on", modules="on")
    try:
        world = loop.build(s, FakeBackend())
        await world.step()
        wren, ivo, *_ = world.agents
        with ivo.acting():
            lockup = world_view.scene_view(ivo.state, s, None, "lockup")
        with wren.acting():
            shelter = world_view.scene_view(wren.state, s, None, "shelter")
        assert lockup["place"]["key"] == "lockup" and lockup.get("owner") == {"name": "Ivo", "about": "a scavenger"}
        assert shelter["place"]["key"] == "shelter" and shelter.get("owner") == {"name": "Wren", "about": "a survivor"}
    finally:
        W.set_active(W.load(Settings()))


def test_the_scene_endpoint_names_the_owner_of_an_agents_home(tmp_path):
    """Issue 7, the browser's side: GET /world/scene for Ivo at home carries his name and what he is, for the cottage's "$resident"."""
    from fastapi.testclient import TestClient
    from app.llm.fake import FakeBackend
    from app.main import create_app
    os.makedirs(tmp_path / "data")
    s = Settings(world_pack=str(ASHFALL), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual")
    try:
        with TestClient(create_app(s, FakeBackend())) as c:
            scene = c.get("/world/scene?agent=ivo").json()
            assert scene["place"]["key"] == "lockup"
            assert scene.get("owner") == {"name": "Ivo", "about": "a scavenger"}
    finally:
        W.set_active(W.load(Settings()))


def test_every_owner_field_the_renderer_reads_is_in_the_scene_for_an_agents_home(tmp_path):
    """Issue 7, the contract between GET /world/scene and web/world/layout.js: each `latest.owner.<path>` the renderer reads exists,
    as a non-empty string, in the provider's real scene for an agent at home. Renaming the key on one side alone fails here."""
    from fastapi.testclient import TestClient
    from app.llm.fake import FakeBackend
    from app.main import create_app
    js = (Path(__file__).resolve().parent.parent / "web" / "world" / "layout.js").read_text()
    chains = re.findall(r"\blatest\s*\.\s*owner((?:\s*\??\.\s*[A-Za-z_$][\w$]*)+)", js)
    paths = sorted({tuple(re.findall(r"[A-Za-z_$][\w$]*", chain)) for chain in chains})
    assert paths, "layout.js reads no field of latest.owner; the contract would be vacuous"
    os.makedirs(tmp_path / "data")
    s = Settings(world_pack=str(ASHFALL), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual")
    try:
        with TestClient(create_app(s, FakeBackend())) as c:
            scene = c.get("/world/scene?agent=ivo").json()
    finally:
        W.set_active(W.load(Settings()))
    assert scene["place"]["key"] == "lockup"
    for path in paths:
        value = scene.get("owner")
        for field in path:
            assert isinstance(value, dict) and field in value, f"layout.js reads latest.owner.{'.'.join(path)}, missing from the scene: {scene.get('owner')!r}"
            value = value[field]
        assert isinstance(value, str) and value.strip(), f"latest.owner.{'.'.join(path)} is {value!r}, not a non-empty string"


@pytest.mark.asyncio
async def test_the_village_gate_is_a_market_where_salvage_sells(tmp_path, monkeypatch):
    """Live, 2026-11-16: Ivo stood at the gate for an hour and a half trying to sell copper wire to villagers who could only talk."""
    import datetime as dt
    from app import loop, places
    from app.llm.fake import FakeBackend
    from app.llm.base import ToolCall
    noon = dt.datetime.combine(dt.date.today(), dt.time(12)).timestamp()                 # the gate keeps hours
    monkeypatch.setattr(time, "time", lambda: noon)
    os.makedirs(tmp_path / "data")
    s = Settings(world_pack=str(ASHFALL), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual",
                 module_library="on", modules="on")
    try:
        world = loop.build(s, FakeBackend())
        await world.step()
        ivo = world.agents[1]
        ivo.state.update_agent(location="village")
        ivo.state.add_item("copper wire", 5, "material", "wire stripped from a wall")
        await ivo.step()
        with ivo.acting():
            assert places.kind_of(ivo.state, "village") == "market" and {"browse", "buy", "sell"} <= ivo.tool_names()
            wares = (await ivo._run_tool(ToolCall(id="1", name="browse", arguments={}), 0))["content"]
            sold = (await ivo._run_tool(ToolCall(id="2", name="sell", arguments={"item": "copper wire", "quantity": 5}), 0))["content"]
        assert wares.startswith("In stock at the village today: "), wares
        assert sold.startswith("you sold 5 copper wire for "), sold
        assert ivo.state.find_item("copper wire")[0] is None and ivo.state.coins() > 0
    finally:
        W.set_active(W.load(Settings()))


def test_the_village_never_brings_a_villager_who_is_an_agent_now():
    """Marta became an agent (0.66.0): in a world where she runs as one, the village brings the next villager, not a second Marta."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("village", ASHFALL / "modules" / "village.py")
    village = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(village)
    ctx = {"time": {"hour": 10, "minute": 0, "season": ""}, "now": 1000.0, "params": {"broadcast_hour": 19}, "state": {"next": 1e10},
           "people": [], "agents": [{"key": "wren", "name": "Wren"}]}
    assert village.on_time(ctx)["character"]["name"] == "Marta"
    ctx["agents"].append({"key": "marta", "name": "Marta"})
    out = village.on_time(ctx)
    assert out["character"]["name"] == "Ezra" and out["state"]["brought"] == ["Ezra"]
    assert "agents" in json.loads((ASHFALL / "modules" / "village.json").read_text())["reads"]


# --- two go out together (docs/DESIGN-together.md, "Joint plans"): the joint hooks, proved on gathering -----------------------------------
@pytest.fixture
def pair(tmp_path, monkeypatch):
    """Tobin and Sela, who know each other, at the ruins: the world's agents built as the engine builds them, with a fake model."""
    from app import loop
    from app.llm.fake import FakeBackend
    monkeypatch.delenv("TOOLS", raising=False)
    s = Settings(world_pack=str(ASHFALL), db_path=str(tmp_path / "a.db"), persona_path="/nonexistent", pacing="manual", min_tick_interval=0,
                 modules="on", module_library="on", module_runner="local", work_speed=10**6, reflect_hour=99, bedtime_hour=3, wake_hour=4)
    w = loop.build(s, FakeBackend())
    by = {a.identity.key: a for a in w.agents}
    yield w, by["tobin"], by["sela"]
    W.set_active(W.load(Settings()))


async def ready(w, *agents):
    """The world's modules offered and live for these agents, who stand at the ruins."""
    await w.step()
    for a in agents:
        a.state.update_agent(location="ruins")
        await a.step()


async def gather(agent, **args):
    with agent.acting():
        return (await agent._run_tool(ToolCall(id="1", name="gather", arguments=args), 0))["content"]


async def time_up(agent):
    agent.state.db.execute("UPDATE work_session SET ends_at = ?", (time.time() - 1,))
    agent.state.db.commit()
    await agent.step()


@pytest.mark.asyncio
async def test_two_go_scavenging_together_and_split_what_they_find(pair):
    from app import conversation as conv, joint
    w, tobin, sela = pair
    await ready(w, tobin, sela)
    t0 = time.time() - 5
    asked = await gather(tobin, minutes=40, **{"with": "Sela"})
    assert asked.startswith("you ask Sela to come scavenging at the ruins with you (40 min).") and tobin.state.session() is None
    with sela.acting():
        heard = conv.timeline(sela.state, "Tobin", t0, time.time() + 1)
    assert heard[-1].endswith("Tobin to you: (names you on a plan of theirs: scavenging at the ruins)")
    went = await gather(sela, **{"with": "tobin"})                           # going along is the yes
    assert went.startswith("you and Tobin set about scavenging at the ruins for 40 min.")
    mine, his = sela.state.session(), tobin.state.session()
    assert (mine["kind"], mine["target"]) == ("joint", "tobin") and (his["kind"], his["target"], his["party"]) == ("module", "gathering", "sela")
    before = {a: {i["name"]: i["qty"] for i in a.state.items()} for a in (tobin, sela)}
    await time_up(tobin)                                                      # his instance hears the end, once, and hands her her share
    await time_up(sela)
    assert tobin.state.session() is None and sela.state.session() is None
    got = {a: {n: q - before[a].get(n, 0) for n, q in ((i["name"], i["qty"]) for i in a.state.items()) if q - before[a].get(n, 0)}
           for a in (tobin, sela)}
    hauls = {a: [e["data"] for e in a.state.events(60) if e["kind"] == "haul"] for a in (tobin, sela)}
    assert len(hauls[tobin]) == 1 and len(hauls[sela]) == 1
    assert got[tobin] == {i["name"]: i["qty"] for i in hauls[tobin][0]["items"]} and got[tobin]
    assert got[sela] == {i["name"]: i["qty"] for i in hauls[sela][0]["items"]} and got[sela]
    for name in set(got[tobin]) | set(got[sela]):                             # split evenly: never more than one apart
        assert abs(got[tobin].get(name, 0) - got[sela].get(name, 0)) <= 1
    assert hauls[tobin][0]["read"]["line"].startswith("You and Sela spend about 40 minutes scavenging at the ruins and find ")
    assert hauls[sela][0]["read"]["line"].startswith("You and Tobin spend about 40 minutes scavenging at the ruins and find ")
    with sela.acting():
        rows = joint.ledger(sela.state, "tobin", "gathering", 1)
    assert sorted((r["who"], r["what"], r["minutes"]) for r in rows) == \
        [("sela", "went scavenging at the ruins", 40), ("tobin", "went scavenging at the ruins", 40)]
    with tobin.acting():
        assert [p for p in M.plans(tobin.state) if p["module"] == "gathering"] == []     # the outing is over: nothing left asked
    said = [asked, went] + [h["read"]["line"] for a in hauls for h in hauls[a]]
    assert not [t for t in said if PIPS_WORLD.search(t)]


@pytest.mark.asyncio
async def test_an_outing_together_ends_for_both_when_one_stops(pair):
    w, tobin, sela = pair
    await ready(w, tobin, sela)
    await gather(tobin, minutes=40, **{"with": "sela"})
    await gather(sela, **{"with": "Tobin"})
    with sela.acting():
        from app import tools as T
        assert await T.stop_working(sela.ctx) == " (you stopped out scavenging at the ruins early)"
    await tobin.step()
    assert tobin.state.session() is None
    (haul,) = [e["data"] for e in tobin.state.events(60) if e["kind"] == "haul"]
    assert haul["read"]["line"].endswith("(You cut it short.)")


@pytest.mark.asyncio
async def test_asking_someone_along_needs_them_here_and_going_alone_takes_it_back(pair):
    w, tobin, sela = pair
    await ready(w, tobin, sela)
    assert await gather(tobin, **{"with": "Nobody"}) == "error: there's no one called 'Nobody' to go with"
    assert await gather(tobin, **{"with": "Tobin"}) == "error: there's no one called 'Tobin' to go with"
    sela.state.update_agent(location="shelter")
    assert await gather(tobin, **{"with": "Sela"}) == "error: Sela isn't here"
    sela.state.update_agent(location="ruins")
    await gather(tobin, **{"with": "Sela"})
    with tobin.acting():
        assert [p["with"] for p in M.plans(tobin.state) if p["module"] == "gathering"] == [["sela"]]
    assert (await gather(tobin, minutes=30)).startswith("you set about scavenging at the ruins for 30 min.")       # alone after all
    with tobin.acting():
        assert [p for p in M.plans(tobin.state) if p["module"] == "gathering"] == []
    assert tobin.state.session()["party"] == ""
    asked = await gather(sela, **{"with": "Tobin"})                           # nothing to join: she asks him instead
    assert asked.startswith("you ask Tobin to come scavenging at the ruins with you (30 min).")


# --- signs: Ashfall's regularities, read with what its people carry (docs/DESIGN-regularities.md) ---------------------------------------
async def read(agent, **args):
    from app import tools as T
    with agent.acting():
        return (await T.REGISTRY["use_item"][1](agent.ctx, args)).text


@pytest.mark.asyncio
async def test_the_dust_is_read_anywhere_and_moves_by_its_own_slow_cycle(pair, monkeypatch):
    w, tobin, sela = pair
    await ready(w, tobin, sela)
    still = 31 * 3600 * 16000 + 5 * 3600                                    # a time its hidden cycle is at its lowest
    monkeypatch.setattr("time.time", lambda: still)
    assert await read(tobin, item="wind rag", purpose="hold it up") == "At the ruins, your wind rag shows the dust on the wind: still."
    monkeypatch.setattr("time.time", lambda: still + 15.5 * 3600)
    assert await read(sela, item="wind rag", purpose="hold it up", expect="thin") == \
        "At the ruins, your wind rag shows the dust on the wind: choking. You expected thin."
    (e,) = sela.state.expectations()
    assert (e["kind"], e["subject"], e["expected"], e["actual"], e["direction"]) == ("reading", "the dust on the wind", "thin", "choking", "higher")
    assert tobin.state.expectations() == []                                 # a mind's own
    assert [x["data"]["shown"] for x in tobin.state.events_of(["observed"], 5)] == [{"the dust on the wind": "still"}]


@pytest.mark.asyncio
async def test_the_reservoir_is_read_only_where_it_can_be_seen(pair, monkeypatch):
    w, tobin, sela = pair
    await ready(w, tobin, sela)
    low = 168 * 3600 * 3000 + 40 * 3600
    monkeypatch.setattr("time.time", lambda: low)
    assert await read(sela, item="notched stick", purpose="measure") == \
        "Your notched stick shows nothing here. It shows the reservoir at: village, stillroom."
    sela.state.update_agent(location="stillroom")
    assert await read(sela, item="notched stick", purpose="measure") == "At home, your notched stick shows the reservoir: low."
    monkeypatch.setattr("time.time", lambda: low + 84 * 3600)
    tobin.state.update_agent(location="village")
    assert await read(tobin, item="notched stick", purpose="measure") == "At the village, your notched stick shows the reservoir: high."


# --- know-how that travels: what one learned out scavenging, written on a slate and handed over ----------------------------------------
@pytest.mark.asyncio
async def test_what_tobin_learned_at_the_ruins_reaches_sela_on_a_slate(pair):
    from app import precedents as P, tools as T
    w, tobin, sela = pair
    await ready(w, tobin, sela)
    for a in (tobin, sela):
        a.state.s.precedents = "on"
    with tobin.acting():
        from app import others
        others.seen(tobin.state)
        P.record(tobin.state, "module:gathering", {"situation": "scavenging at the ruins after rain", "approach": "worked the cellars first",
                                                   "outcome": "good", "lesson": "the cellars flood last", "subject": "the ruins"}, None, time.time() - 5 * 86400)
        tobin.state.add_item("slate", 1, "tool", "a school slate", {"writable": True})
        wrote = (await T.REGISTRY["use_item"][1](tobin.ctx, {"item": "slate", "purpose": "note", "write": "After rain, work the cellars at the ruins first."})).text
        assert wrote.endswith('It carries what you learned: scavenging at the ruins after rain: "worked the cellars first" went well.')
        gave = (await T.REGISTRY["give"][1](tobin.ctx, {"to": "Sela", "item": "slate", "quantity": 1})).text
        assert "slate" in gave and not gave.startswith("error")
    with sela.acting():
        read = (await T.REGISTRY["use_item"][1](sela.ctx, {"item": "slate", "purpose": "read"})).text
        assert read.endswith('You take in what Tobin learned: scavenging at the ruins after rain: "worked the cellars first" went well.')
        (p,) = sela.state.precedents()
        assert (p["source"], p["subject"], p["place"]) == ("told:Tobin", "the ruins", "ruins")     # where she read it
        assert P.recall(sela.state, "the ruins", time.time() + 60)[1].startswith("- just now (the ruins), scavenging at the ruins after rain: Tobin wrote that they tried")


# --- a talk of several: three at the ruins in one talk, each hearing every line -----------------------------------------------------------
@pytest.mark.asyncio
async def test_marta_walks_up_to_tobin_and_sela_talking_and_the_three_talk_as_one(pair, monkeypatch):
    from app import others, talk
    w, tobin, sela = pair
    marta = next(a for a in w.agents if a.identity.key == "marta")
    await ready(w, tobin, sela, marta)
    for a in (tobin, sela, marta):
        a.s.talk_scenes = "on"
        with a.acting():
            others.seen(a.state)
        a._wake.clear()
    spoke = []

    async def wait(seconds):
        if not spoke:
            with marta.acting():
                spoke.append(others.say(marta.state, sela, "Sela, is the reservoir path clear?"))
    monkeypatch.setattr(talk, "wait", wait)

    def says(text, **more):
        return LLMResponse("", [ToolCall("s", "say", {"text": text, **more})], Usage(10, 5))
    tobin.backend.script = [says("The cellars are dry."), says("Clear as far as the pump, Marta."), says("Then I'll walk it. Tobin, come?"),
                            says("I will. Goodbye, Sela.", goodbye=True), LLMResponse("", [], Usage(1, 1)), LLMResponse("", [], Usage(1, 1))]
    with sela.acting():
        others.say(sela.state, tobin, "Anything in the cellars?")
    tobin._wake.clear()
    with tobin.acting():
        await tobin.tick("event")
    await asyncio.gather(*w.talks.values())
    assert spoke == ["said it to Sela; she heard you, and so did Tobin: you are in their talk now"]
    who = [c["system"].split("face to face with ")[1].split(",")[0] for c in tobin.backend.calls]
    assert who[:4] == ["Sela", "Tobin and Marta", "Sela and Tobin", "Marta and Sela"]      # Tobin, Sela (asked), Marta, Tobin (named)
    heard = [e["data"]["text"] for e in reversed(tobin.state.events(40)) if e["kind"] == "inbox" and e["data"].get("source") == "agent"]
    assert heard == ["Anything in the cellars?", "Sela, is the reservoir path clear?", "Clear as far as the pump, Marta.", "Then I'll walk it. Tobin, come?"]
    assert w.talks == {} and all(a.state.pending_inbox() == [] for a in (tobin, sela, marta))


# --- fixtures: the tally board at the village, where anyone chalks what they have and need ---------------------------------------------------
@pytest.mark.asyncio
async def test_the_village_has_a_tally_board_anyone_there_chalks_on(pair):
    from app import leaving, tools as T
    w, tobin, sela = pair
    for a in (tobin, sela):
        a.state.update_agent(location="village")
    with tobin.acting():
        assert leaving.perception(tobin.state)[:2] == [
            "Here to use, where it stands (use_item):",
            "- tally board: a board by the village well, chalked with what people have and what they need (you can write on it; blank)"]
        wrote = (await T.REGISTRY["use_item"][1](tobin.ctx, {"item": "tally board", "purpose": "post", "write": "Tobin: rope wanted, tins to trade."})).text
        assert wrote == "you write on the tally board here (1 entry on it now)"
    with sela.acting():
        assert "- Tobin, just now: Tobin: rope wanted, tins to trade." in (await T.REGISTRY["use_item"][1](sela.ctx, {"item": "tally board", "purpose": "read"})).text
        assert (await T.REGISTRY["pick_up"][1](sela.ctx, {"item": "tally board"})).text.startswith("error: the tally board belongs here")


# --- hosting: Marta calls a swap at the village, open to everyone, and it goes up on the tally board -------------------------------------
@pytest.mark.asyncio
async def test_marta_calls_a_swap_at_the_village_and_tobin_reads_of_it_on_the_tally_board(pair):
    from app import calendar as cal, others, tools as T
    w, tobin, sela = pair
    marta = next(a for a in w.agents if a.identity.key == "marta")
    marta.state.update_agent(location="village")
    with marta.acting():
        put = (await T.REGISTRY["note_to_self"][1](marta.ctx, {"section": "calendar", "text": "A swap at the well: bring what you can spare",
                                                              "when": "tomorrow 10:00", "where": "village", "with": "everyone"})).text
    assert put.endswith(", open to everyone; posted on the tally board here")
    tobin.state.update_agent(location="village")
    with tobin.acting():
        others.seen(tobin.state)
        read = (await T.REGISTRY["use_item"][1](tobin.ctx, {"item": "tally board", "purpose": "read"})).text
        assert "- Marta, just now: Open to everyone: " in read and "A swap at the well: bring what you can spare" in read
        mine = (await T.REGISTRY["note_to_self"][1](tobin.ctx, {"section": "calendar", "text": "Marta's swap at the well", "when": "tomorrow 10:00",
                                                               "where": "village", "with": "Marta"})).text
        assert mine.startswith("in your calendar") and ", with Marta" in mine
    (m,) = marta.state.memories("calendar", status="open")
    with marta.acting():
        assert "open to everyone: Tobin is here" in "\n".join(cal.lines(marta.state, marta.s, marta.library, m["due_at"]))


# --- striking out: Tobin scouts past the ruins, and the place is known only by where it lies -------------------------------------------
@pytest.mark.asyncio
async def test_tobin_scouts_beyond_the_ruins(pair):
    w, tobin, sela = pair
    tobin.state.update_agent(location="ruins")
    from app import tools as T
    with tobin.acting():
        said = (await T.REGISTRY["go_to"][1](tobin.ctx, {"place": "past the ruins"})).text
    assert said.startswith("you set off for beyond the ruins; you'll be there in about ")
    rec = tobin.state.place_row("beyond the ruins")
    assert rec["status"] == "heard" and rec["mentions"][0]["there"] == "somewhere beyond the ruins that no one has spoken of"
    assert tobin.state.session()["target"] == "beyond the ruins"


# --- the healer (2026-12-27): Halde, who is real, comes when asked, and says what is truly wrong ------------------------------------------------
def test_the_agents_read_says_who_is_poorly(pair):
    from app import others
    w, tobin, sela = pair
    names = lambda: {a["name"]: (a["low"], a["weak"], a["away"]) for a in others.read(tobin.state) if a["key"] in ("tobin", "sela")}  # noqa: E731
    assert names() == {"Tobin": ([], False, False), "Sela": ([], False, False)}
    sela.state.update_agent(hunger=0.9, radiation=0.7)                            # on their low side, as anyone could see
    sela.state.set_meta(stakes='{"outcome": "weak", "stat": "radiation", "label": "radiation"}')
    assert names() == {"Tobin": ([], False, False), "Sela": (["hunger", "radiation"], True, False)}
    sela.state.start_session(0, 0, 10, time.time() + 600, kind="walk", target="ruins")
    assert names()["Sela"][2] is True                                             # on the way somewhere: not at `where`


HEALER, BEDSIDE = "healer", "bedside"


def pack_module(name):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, ASHFALL / "modules" / f"{name}.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def someone(key, where, **kw):
    return {"key": key, "name": key.capitalize(), "where": where, "asleep": False, "away": False, "weak": False, "low": [], **kw}


HALDE = {"name": "Halde", "kind": "healer", "about": "", "home": "Halde's home", "writes": False}


def round_ctx(now, state, *agents, **extra):
    return {"now": now, "state": state, "people": [HALDE], "agents": list(agents), "params": {"pack_minutes": 25, "stay_minutes": 90, "wait_hours": 8}, **extra}


def test_halde_comes_into_the_world_once():
    h, now = pack_module(HEALER), 1_800_000_000
    ctx = {**round_ctx(now, {}, someone("wren", "shelter")), "people": []}
    out = h.on_install(ctx)
    assert (out["character"]["name"], out["character"]["kind"]) == ("Halde", "healer") and "home" not in out["character"]       # a house of her own
    assert len(out["character"]["persona"]) <= 800 and len(out["character"]["about"]) <= 160
    assert h.on_install(round_ctx(now, {})) == {} and h.on_install({**ctx, "agents": [someone("halde", "x")]}) == {}


def test_halde_goes_to_someone_who_cant_come_and_home_again():
    h, now, st = pack_module(HEALER), 1_800_000_000, {"calls": [], "visit": None}
    ask = lambda st, who, at=now, **kw: h.on_request(round_ctx(at, st, hester, request={"what": "visit", "args": {"who": who}, **kw}))  # noqa: E731
    hester = someone("hester", "shelter", weak=True)
    out = ask(st, "HESTER")
    assert out["schedule"] == now + 25 * 60 and out["reply"] == "she packs her bag to go to Hester"
    assert ask(out["state"], "Hester") == {"refuse": "she is seeing to Hester already"}
    assert ask(st, "Nobody") == {"refuse": "she knows of no one by that name to go to"} and ask(st, "") == ask(st, "Nobody")
    t = out["schedule"]
    gone = h.on_time(round_ctx(t, out["state"], hester))
    assert gone["whereabouts"] == {"Halde": {"at": "shelter", "doing": "there on a house call, sent for because Hester is too ill to come to her"}} and gone["schedule"] == t + 1800
    assert ask(gone["state"], "hester") == {"refuse": "she is seeing to Hester already"}
    still = h.on_time(round_ctx(t + 1800, gone["state"], hester))
    assert still["whereabouts"] == gone["whereabouts"]
    home = h.on_time(round_ctx(t + 5400, still["state"], hester))
    assert home["whereabouts"] == {} and home["state"] == {"calls": [], "visit": None} and "schedule" not in home
    left = h.on_time(round_ctx(t + 1800, gone["state"], {**hester, "where": "cooperage"}))                                 # she went home to bed
    assert left["whereabouts"] == {} and h.on_time(round_ctx(t + 60, gone["state"], {**hester, "away": True}))["whereabouts"] == {}
    assert h.on_time(round_ctx(t + 60, gone["state"]))["whereabouts"] == {}


def test_halde_waits_for_a_patient_who_is_asleep():
    h, t = pack_module(HEALER), 1_800_000_000
    st, asleep = {"calls": [{"who": "hester", "at": t}], "visit": None}, someone("hester", "shelter", asleep=True)
    got = h.on_time(round_ctx(t, st, asleep))
    later = h.on_time(round_ctx(t + 4 * 3600, got["state"], asleep))
    assert later["whereabouts"]                                                                  # well past a visit's length, and still by her
    assert h.on_time(round_ctx(t + 8 * 3600, got["state"], asleep))["whereabouts"] == {}
    woke = h.on_time(round_ctx(t + 5 * 3600, later["state"], someone("hester", "shelter")))
    assert woke["state"]["visit"]["seen"] == t + 5 * 3600 and woke["whereabouts"]
    dozed = h.on_time(round_ctx(t + 6 * 3600, woke["state"], asleep))
    assert dozed["whereabouts"] and h.on_time(round_ctx(t + 5 * 3600 + 5400, dozed["state"], asleep))["whereabouts"] == {}


def test_halde_goes_on_to_the_next_and_skips_one_who_came_to_her():
    h, t = pack_module(HEALER), 1_800_000_000
    hester, wren = someone("hester", "cooperage"), someone("wren", "shelter")
    st = {"calls": [{"who": "wren", "at": t}], "visit": {"who": "hester", "place": "cooperage", "since": t - 5400, "seen": t - 5400, "look": t}}
    out = h.on_time(round_ctx(t, st, hester, wren))
    assert out["whereabouts"]["Halde"]["at"] == "shelter" and out["state"]["calls"] == []
    asked = h.on_request(round_ctx(t, out["state"], hester, wren, request={"what": "visit", "args": {"who": "Hester"}}))
    assert asked["schedule"] == t + 1800 and [c["who"] for c in asked["state"]["calls"]] == ["hester"]                          # looks in on the way of her round
    busy = {"calls": [{"who": "wren", "at": t + 900}], "visit": None}
    assert h.on_time(round_ctx(t, busy, wren))["schedule"] == t + 900
    there = h.on_time(round_ctx(t + 900, busy, someone("wren", "Halde's home")))
    assert there["whereabouts"] == {} and there["state"]["calls"] == [] and "schedule" not in there
    walking = h.on_time(round_ctx(t + 900, busy, someone("wren", "shelter", away=True)))
    assert walking["whereabouts"] == {} and walking["schedule"] == t + 1500 and walking["state"]["calls"] == [{"who": "wren", "at": t + 1500}]


def bed_ctx(person, *others, state=None, at_home=False, now=1_800_000_000, items=(), people=(HALDE,), **extra):
    return {"now": now, "state": state or {}, "people": list(people), "agents": [person, *others], "items": [{"name": i} for i in items], "asking": 0,
            "agent": {"name": person["name"], "at_home": at_home, "where": person["where"]}, "time": {"hour": 19, "weekday": "Sunday"},
            "params": {"healer": "Halde", "remedies": "sela", "passes_hours": 24, "look_minutes": 3}, **extra}


def test_what_halde_finds_is_how_the_patient_truly_is():
    b = pack_module(BEDSIDE)
    well = b._look(bed_ctx(someone("wren", "shelter")))
    assert well["notes"]["Halde"].startswith("has looked Wren over: nothing is seriously wrong.") and "gone in a day" in well["notes"]["Halde"]
    assert "status" not in well and b._look(bed_ctx(someone("wren", "shelter"), state=well["state"])) == {}                # said once, until it changes
    sick = b._look(bed_ctx(someone("hester", "shelter", low=["radiation"]), state=well["state"]))["notes"]["Halde"]
    assert "it is the radiation and nothing else" in sick and "a rad pill if there is one to be had, go home" in sick
    abed = b._look(bed_ctx(someone("hester", "cooperage", low=["radiation", "health"]), at_home=True, items=["Rad pills"]))["notes"]["Halde"]
    assert "the radiation and hurts that haven't healed and nothing else" in abed and "a rad pill now, stay in and keep to bed" in abed
    assert all(n.endswith("Any complaint is that, says Halde by name, and goes as soon as it does.") for n in (sick, abed))       # the whole of it fits
    assert max(len(n) for n in (sick, abed)) <= 300
    assert b._look(bed_ctx(someone("wren", "shelter"), people=())) == {} and b._look({**bed_ctx(someone("wren", "x")), "agents": []}) == {}


def complain(b, person, data, state=None, **kw):
    return b._told(bed_ctx(person, *kw.pop("others", ()), state=state, answer={"purpose": "complaint", "text": "", "data": data}, **kw))


def test_a_small_complaint_ends_a_day_later():
    b, now, wren = pack_module(BEDSIDE), 1_800_000_000, someone("wren", "Halde's home")
    said = complain(b, wren, {"complaint": "A numb hand."})
    assert said["state"]["orders"] == [{"what": "numb hand", "until": now + 86400, "when": "Monday evening"}]
    shown = b._look(bed_ctx(wren, state=said["state"]))
    assert shown["status"]["lines"] == ["Halde on the numb hand: nothing serious. Salve, and keep it warm; it will be gone by Monday evening."]
    assert "The numb hand will be gone by Monday evening, as already said." in shown["notes"]["Halde"]
    assert "state" not in complain(b, wren, {"complaint": "hand going numb"}, state=shown["state"])                          # the same one, told again
    assert b._look(bed_ctx(wren, state=shown["state"], now=now + 86399)) == {}
    gone = b._look(bed_ctx(wren, state=shown["state"], now=now + 86400))
    assert gone["perceive"] == "The numb hand has gone: nothing is left of it, as Halde said." and gone["status"] == {} and gone["state"]["orders"] == []
    assert complain(b, wren, {"complaint": "drooping face, slurred speech"})["state"]["orders"][0]["what"] == "drooping face"      # the first of several
    for none in ({}, {"complaint": ""}, {"complaint": "None"}, None):
        assert complain(b, wren, none) == {}


def test_a_complaint_that_comes_of_the_radiation_goes_when_it_falls():
    b, hester = pack_module(BEDSIDE), someone("hester", "shelter", low=["radiation"], weak=True)
    heard = b._heard(bed_ctx(hester, state={}, message={"to": "Halde", "from": "Hester", "text": "My face droops."}))
    assert heard["state"]["orders"] == [{"ills": ["radiation"]}] and "My face droops." in heard["ask"]["prompt"]
    first = b._look(bed_ctx(hester, state=heard["state"]))["status"]["lines"]
    assert first == ["Halde looked you over: it is the radiation, nothing else. A rad pill if there is one to be had, go home, it only falls there, and to bed "
                     "until it does."]
    said = complain(b, hester, {"complaint": "drooping face"}, state=heard["state"])["state"]
    assert said["orders"] == [{"ills": ["radiation"], "what": "drooping face"}]
    assert b._look(bed_ctx(hester, state=said))["status"]["lines"][0].startswith("Halde on the drooping face: it is the radiation, nothing else.")
    again = b._heard(bed_ctx(hester, state=said, message={"to": "Halde", "from": "Hester", "text": "And my arm."}))
    assert "state" not in again                                                                 # looked over already
    both = complain(b, hester, {"complaint": "heavy arm"}, state=said)["state"]["orders"]
    assert both == [{"ills": ["radiation"], "what": "drooping face"}, {"ills": ["radiation"], "what": "heavy arm"}]
    well = b._look(bed_ctx({**hester, "low": [], "weak": False}, state=said))
    assert well["perceive"] == "The radiation has let go of you, and the drooping face has gone with it, as Halde said." and well["state"]["orders"] == []
    bare = b._look(bed_ctx({**hester, "low": []}, state=heard["state"]))
    assert bare["perceive"] == "The radiation has let go of you, as Halde said."


def test_halde_is_sent_for():
    b, marta, hester = pack_module(BEDSIDE), someone("marta", "Halde's home"), someone("hester", "shelter")
    out = complain(b, marta, {"come_to": "hester"}, others=[hester])
    assert out == {"request": {"module": "healer", "what": "visit", "args": {"who": "Hester"}}, "perceive": "Halde is packing the bag to go to Hester."}
    assert complain(b, marta, {"come_to": "Marta"}, others=[hester]) == {} == complain(b, marta, {"come_to": "Bo"}, others=[hester])
    assert complain(b, marta, {"come_to": "Hester"}, others=[{**hester, "where": "Halde's home"}]) == {}                        # she is right here
    asked = b._heard(bed_ctx(marta, hester, message={"to": "Halde", "from": "Marta", "text": "Hester can't walk. Come!"}))
    assert "one of Hester." in asked["ask"]["prompt"] and "state" not in asked
    assert "ask" not in b._heard({**bed_ctx(marta, hester, message={"to": "Halde", "from": "Marta", "text": "x"}), "asking": 3})


def test_sela_sees_how_someone_truly_is_at_her_stillroom():
    b, sela, hester, wren = pack_module(BEDSIDE), someone("sela", "stillroom"), someone("hester", "stillroom", low=["radiation"], weak=True), someone("wren", "stillroom")
    got = b._look(bed_ctx(sela, hester, wren, at_home=True))["status"]
    assert got["lines"] == [
        "Looking Hester over: it is the radiation and nothing else, and it has left them weak. What helps: a rad pill now, go home, it only falls there, and to "
        "bed until it does.",
        "Looking Wren over: nothing is seriously wrong. Any complaint is something small that rest and salve see off in a day."]
    assert "status" not in b._look(bed_ctx(sela, {**hester, "away": True}, {**wren, "where": "village"}, at_home=True))
    assert "status" not in b._look(bed_ctx({**sela, "where": "village"}, {**hester, "where": "village"}))                      # only at her stillroom
    assert "status" not in b._look(bed_ctx(someone("tobin", "loft"), {**wren, "where": "loft"}, at_home=True))


def test_halde_looks_every_few_minutes_and_at_once_after_a_word():
    """Every look is a run of the sandbox for each agent: every beat was too many for the one it shares (the load test, 2026-12-27)."""
    b, now, wren = pack_module(BEDSIDE), 1_800_000_000, someone("wren", "shelter")
    man = json.loads((ASHFALL / "modules" / "bedside.json").read_text())
    assert "on_tick" not in man["hooks"] and man["params"]["look_minutes"] == 3
    for first in (b.on_install, b.on_time):
        out = first(bed_ctx(wren))
        assert out["schedule"] == now + 180 and out["notes"]["Halde"].startswith("has looked Wren over")
        assert first({**bed_ctx(wren), "agents": []}) == {"schedule": now + 180}                                # and never stops looking
    said = b.on_message(bed_ctx(wren, message={"to": "Halde", "from": "Wren", "text": "My hand is numb."}))
    assert said["schedule"] == now and "ask" in said
    told = b.on_answer(bed_ctx(wren, answer={"purpose": "complaint", "text": "", "data": {"complaint": "numb hand"}}))
    assert told["schedule"] == now and told["state"]["orders"][0]["what"] == "numb hand"
    assert b.on_answer(bed_ctx(wren, answer={"data": {}})) == {"schedule": now}


@pytest.mark.asyncio
async def test_marta_fetches_halde_to_hester_and_the_radiation_is_named_for_what_it_is(pair, monkeypatch):
    """Live, 2026-12-23 to 27: thirty-four walks to a healer everyone spoke of and no one could find."""
    from app import places, stakes, tools
    w, _, _ = pair
    by = {a.identity.key: a for a in w.agents}
    hester, marta = by["hester"], by["marta"]
    prompts, answers = [], {"complaint": {}, "say": "I'll look."}

    async def ask(self, task, properties, required, purpose, *a, **kw):
        prompts.append((purpose, task))
        if "come_to" in properties:
            return answers["complaint"]
        return {"text": answers["say"]} if "text" in properties else None
    monkeypatch.setattr(type(marta.gm), "ask", ask)
    for _ in range(3):
        await w.step()
        await marta.step()
        await hester.step()
    assert next(c for c in marta.state.characters() if c["name"] == "Halde")["place"] == "Halde's home"
    def minutes_pass(agent):                                                       # until the next look
        with agent.acting():
            agent.state.update_module(M.live_named(agent.state, "bedside")["id"], due=time.time() - 1)
    hester.state.update_agent(location="shelter", radiation=1.0)
    minutes_pass(hester)
    await hester.step()
    assert stakes.weak(hester.state)

    async def run(agent, tool, **args):
        with agent.acting():
            return (await tools.REGISTRY[tool][1](agent.ctx, args)).text
    assert "set off" in await run(marta, "go_to", place="Halde")
    await time_up(marta)
    assert marta.state.agent()["location"] == "Halde's home"
    answers["complaint"] = {"come_to": "Hester"}
    assert (await run(marta, "say", to="Halde", text="Hester is at Wren's shelter and can't walk. Will you come?")).startswith("said it to Halde")
    await marta.step()
    await w.step()                                                                # the healer hears she is asked for
    healer = M.live_named(w.state, "healer")
    assert [c["who"] for c in healer["state"]["calls"]] == ["hester"], w.state.module_calls(healer["id"])
    w.state.update_module(healer["id"], due=time.time() - 1, state={**healer["state"], "calls": [{"who": "hester", "at": time.time() - 1}]})
    await w.step()
    with hester.acting():
        halde = next(c for c in hester.state.characters() if c["name"] == "Halde")
        assert places.place_of(hester.state, halde) == "shelter"
    prompts.clear()
    await hester.step()                                                           # she is greeted, by one who knows what ails her
    (greeting,) = [t for p, t in prompts if p == "speak_in_person"]
    assert "Halde has looked Hester over: it is the radiation and nothing else." in greeting and "Halde is there on a house call, sent for because Hester is too ill to come to her." in greeting
    answers["complaint"] = {"complaint": "droopy face"}
    assert (await run(hester, "say", to="Halde", text="My face droops. It's a stroke.")).startswith("said it to Halde")          # weak, and still able to
    await hester.step()
    await hester.step()
    with hester.acting():
        seen = hester._perception("timer", [])
    assert "Halde on the droopy face: it is the radiation, nothing else." in seen
    hester.state.update_agent(location="cooperage", radiation=0.4)
    minutes_pass(hester)
    await hester.step()
    with hester.acting():
        assert "The radiation has let go of you, and the droopy face has gone with it, as Halde said." in hester._perception("timer", [])
    assert not [t for t in (greeting, seen) if PIPS_WORLD.search(t)]
