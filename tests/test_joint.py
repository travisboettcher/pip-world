"""Joint plans (docs/DESIGN-together.md, "Joint plans"): a plan a module publishes may have parties, and the engine carries work between
them. It names no feature: the hooks are `plans[].with` / `open` / `brief`, the `joint` read, a `request` with `to`, a `session` with
someone, and the ledger of contributions. Proved here on a small module of the test's own; on gathering in the Ashfall day
(tests/test_ashfall.py) and on crafting in Pip's world (tests/test_crafting.py)."""
import os
import time

import pytest

from app import conversation as conv
from app import joint, loop, modules as M, others, world_pack as W
from app import tools as T
from app.config import Settings
from app.llm.fake import FakeBackend
from tests.test_agents import two

SOURCE = '''
def on_action(ctx):
    a = ctx["args"]
    do = a.get("do")
    if do == "invite":
        return {"publish": {"plans": [{"id": 1, "name": "a trip out", "status": "active", "with": a.get("names") or [],
                                        "open": a.get("open") is True, "brief": "bring a sack", "last_touched": ctx["now"]}]},
                "reply": "asked"}
    if do == "join":
        s = {"minutes": 30, "label": "out on a trip", "with": a["who"], "plan": 1}
        if a.get("via"):
            s["about"] = a["via"]
        return {"session": s, "reply": "off"}
    if do == "ask":
        return {"request": {"module": a.get("via") or "outing", "what": "share", "args": {"n": 2}, "to": a["who"], "plan": 1},
                "reply": "sent"}
    if do == "credit":
        return {"contribution": {"plan": a.get("plan") or 1, "who": a["who"], "what": "carried the sack", "minutes": 20},
                "reply": "noted"}
    if do == "make":
        return {"creation": {"name": "Rain Gauge", "description": "a tin gauge on a post", "quality": "sound",
                             "made_of": {"name": "gauge", "difficulty": 2}, "made_with": {"plan": 1, "who": "all" if a.get("open") else a.get("names") or []}},
                "reply": "made"}
    return {"state": {"joint": ctx["joint"]}, "reply": "looked"}


def on_time(ctx):
    s = ctx.get("session")
    return {"state": {"ended": s, "times": ctx["state"].get("times", 0) + 1}} if s else {}


def on_request(ctx):
    return {"state": {"asked": ctx["request"]}}
'''
MANIFEST = {"name": "outing", "kind": "rule", "api": 2, "hooks": ["on_action", "on_time", "on_request"], "reads": ["agent", "joint"],
            "proposes": ["state", "publish", "session", "request", "contribution", "creation"], "answers": {"share": "takes a share: {n}"},
            "tools": [{"name": "trip", "help": "Go on a trip.", "params": {"type": "object", "properties": {
                "do": {"type": "string"}, "who": {"type": "string"}, "plan": {"type": "integer"}, "via": {"type": "string"},
                "open": {"type": "boolean"}, "names": {"type": "array", "items": {"type": "string"}}}, "required": []}}]}
OTHER = {**MANIFEST, "name": "errands", "tools": [{**MANIFEST["tools"][0], "name": "errand"}]}


@pytest.fixture
def world(tmp_path):
    os.makedirs(tmp_path / "data")
    s = Settings(world_pack=str(two(tmp_path)), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual",
                 tools=["say", "rest", "go_to"], talk_scenes="on", reflect_hour=99, min_tick_interval=0, modules="on", module_runner="local")
    w = loop.build(s, FakeBackend())
    wren, ivo = w.agents
    for a in w.agents:
        a.state.update_agent(location="ruins")
    with wren.acting():
        others.seen(wren.state)
        for man in (MANIFEST, OTHER):
            wren.state.add_module(name=man["name"], kind="rule", author="world", api=2, subject="", manifest=M.check_manifest(man, "world"),
                                  source=SOURCE.replace('"outing"', f'"{man["name"]}"'), status="live", created_at=time.time(), state={})
    for a in w.agents:
        a._wake.clear()
    yield w
    W.set_active(W.load(Settings()))


async def use(agent, module="outing", **args):
    with agent.acting():
        m = M.live_named(agent.state, module)
        return (await M.use_tool(agent.state, agent.s, M.runner_for(agent.s), m, m["manifest"]["tools"][0], args))[0]


def mod(agent, module="outing"):
    with agent.acting():
        return M.live_named(agent.state, module)


async def steps(agent):
    with agent.acting():
        await joint.step(agent.state, agent.s, M.runner_for(agent.s))
        await M.step(agent.state, agent.s, M.runner_for(agent.s), scope="agent")


# --- parties -----------------------------------------------------------------------------------------------------------------------

def test_parties_are_met_agents_and_at_most_four():
    assert joint.parties(["ivo", "sela", "ivo", "marta", 7, None], {"ivo", "sela"}) == ["ivo", "sela"]      # known, once each, in order
    assert joint.parties(["a", "b", "c", "d", "e"], set("abcde")) == ["a", "b", "c", "d"] and joint.PARTIES_MAX == 4
    assert joint.parties("ivo", {"ivo"}) == [] and joint.parties(None, {"ivo"}) == []


@pytest.mark.asyncio
async def test_a_plan_is_published_with_its_parties(world):
    wren, ivo = world.agents
    assert await use(wren, do="invite", names=["ivo", "wren", "marta"]) == "asked"
    with wren.acting():
        (p,) = [p for p in M.plans(wren.state) if p["module"] == "outing"]
    assert (p["with"], p["open"], p["brief"]) == (["ivo"], False, "bring a sack")
    await use(wren, do="invite", open=True)
    with wren.acting():
        (p,) = [p for p in M.plans(wren.state) if p["module"] == "outing"]
    assert (p["with"], p["open"]) == ([], True)


@pytest.mark.asyncio
async def test_one_named_on_a_plan_hears_it_as_words_when_together(world):
    wren, ivo = world.agents
    t0 = time.time() - 5
    await use(wren, do="invite", names=["ivo"])
    with ivo.acting():
        theirs = conv.timeline(ivo.state, "Wren", t0, time.time() + 1)
    with wren.acting():
        mine = conv.timeline(wren.state, "Ivo", t0, time.time() + 1)
    assert theirs[-1].endswith("Wren to you: (names you on a plan of theirs: a trip out)")
    assert mine[-1].endswith("You to Ivo: (name them on a plan of yours: a trip out)")
    await use(wren, do="invite", names=["ivo"])                              # named already: said once
    with ivo.acting():
        assert len([l for l in conv.timeline(ivo.state, "Wren", t0, time.time() + 1) if "names you" in l]) == 1


@pytest.mark.asyncio
async def test_one_named_while_away_hears_nothing(world):
    wren, ivo = world.agents
    ivo.state.update_agent(location="lockup")
    await use(wren, do="invite", names=["ivo"])
    assert ivo.state.events_of(("named_by",)) == [] and wren.state.events_of(("named",)) == []


# --- the joint read ----------------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_the_joint_read_shows_plans_that_name_the_agent(world):
    wren, ivo = world.agents
    await use(ivo, do="look")
    assert mod(ivo)["state"]["joint"] == []
    await use(wren, do="invite", names=["ivo"])
    await use(ivo, do="look")
    (j,) = mod(ivo)["state"]["joint"]
    assert j == {"owner": "wren", "owner_name": "Wren", "plan": 1, "name": "a trip out", "status": "active", "progress": None,
                 "about": "", "brief": "bring a sack", "together": True, "done": []}
    await use(wren, do="look")
    assert mod(wren)["state"]["joint"] == []                                 # one's own plans aren't joint ones
    await use(ivo, "errands", do="look")
    assert mod(ivo, "errands")["state"]["joint"] == []                       # another module's plans don't cross
    ivo.state.update_agent(location="lockup")
    await use(ivo, do="look")
    assert mod(ivo)["state"]["joint"][0]["together"] is False


@pytest.mark.asyncio
async def test_an_open_plan_is_for_anyone_the_owner_has_met(world):
    wren, ivo = world.agents
    await use(wren, do="invite", open=True)
    await use(ivo, do="look")
    assert [j["plan"] for j in mod(ivo)["state"]["joint"]] == [1]
    wren.state.db.execute("DELETE FROM meta WHERE key = 'met:ivo'")
    await use(ivo, do="look")
    assert mod(ivo)["state"]["joint"] == []
    await use(wren, do="invite")                                             # neither open nor naming him
    with wren.acting():
        others.seen(wren.state)
    await use(ivo, do="look")
    assert mod(ivo)["state"]["joint"] == []


# --- a request to another agent's instance ------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_party_asks_the_owners_instance_and_the_owner_a_partys(world):
    wren, ivo = world.agents
    await use(wren, do="invite", names=["ivo"])
    assert await use(ivo, do="ask", who="wren") == "sent"
    assert "asked" not in mod(wren)["state"] and "asked" not in mod(ivo)["state"]
    await steps(wren)
    asked = mod(wren)["state"]["asked"]
    assert {k: asked[k] for k in ("what", "args", "from", "from_agent", "plan", "apply")} == \
        {"what": "share", "args": {"n": 2}, "from": "outing", "from_agent": "ivo", "plan": 1, "apply": True}
    assert await use(wren, do="ask", who="ivo") == "sent"                    # the owner asks a party
    await steps(ivo)
    assert mod(ivo)["state"]["asked"]["from_agent"] == "wren"


@pytest.mark.asyncio
async def test_a_request_to_someone_is_refused_for_a_non_party_a_stranger_and_another_module(world):
    wren, ivo = world.agents
    await use(wren, do="invite")
    assert await use(ivo, do="ask", who="wren") == "error: Ivo and Wren aren't together on plan 1"
    assert await use(ivo, do="ask", who="marta") == "error: there is no one called 'marta' to ask"
    assert await use(ivo, do="ask", who="ivo") == "error: there is no one called 'ivo' to ask"
    await use(wren, do="invite", names=["ivo"])
    assert await use(ivo, do="ask", who="wren", via="errands") == \
        "error: a `request` with `to` asks the same module of someone else's (outing)"
    await steps(wren)
    assert "asked" not in mod(wren)["state"] and "asked" not in mod(wren, "errands")["state"]


@pytest.mark.asyncio
async def test_requests_between_a_pair_are_capped_a_day(world, monkeypatch):
    wren, ivo = world.agents
    assert joint.JOINT_REQUESTS_PER_DAY == 24
    monkeypatch.setattr(joint, "JOINT_REQUESTS_PER_DAY", 3)                  # (a world's module has 24 requests a day of any kind)
    await use(wren, do="invite", names=["ivo"])
    for _ in range(3):
        assert await use(ivo, do="ask", who="wren") == "sent"
    assert await use(ivo, do="ask", who="wren") == "error: it has asked Wren 3 times today"
    assert await use(wren, do="ask", who="ivo") == "sent"                    # the other way is its own count
    with ivo.acting():
        assert joint.asked(ivo.state, "wren", time.time()) == 3 and joint.asked(ivo.state, "wren", time.time() + 2 * 86400) == 0


# --- a session with someone ---------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_party_joins_and_both_are_busy(world):
    wren, ivo = world.agents
    await use(wren, do="invite", names=["ivo"])
    assert await use(ivo, do="join", who="wren") == "off"
    mine, theirs = ivo.state.session(), wren.state.session()
    assert (theirs["kind"], theirs["target"], theirs["party"], theirs["expect"]) == ("module", "outing", "ivo", "out on a trip")
    assert (mine["kind"], mine["target"], mine["party"], mine["expect"]) == ("joint", "wren", "", "out on a trip")
    assert mine["ends_at"] == theirs["ends_at"] and mine["minutes"] == 30
    with ivo.acting():
        assert M.busy_line(ivo.state, mine["ends_at"] - 600) == \
            "you're out on a trip with Wren (about 10 min left); rest, or going somewhere, stops it early"
    with wren.acting():
        assert M.busy_line(wren.state, mine["ends_at"] - 600) == \
            "you're out on a trip with Ivo (about 10 min left); rest, or going somewhere, stops it early"


@pytest.mark.asyncio
async def test_a_session_with_someone_is_refused_apart_busy_or_uninvited(world):
    wren, ivo = world.agents
    assert await use(ivo, do="join", who="wren") == "error: Ivo isn't part of plan 1 of Wren's"
    await use(wren, do="invite", names=["ivo"])
    assert await use(ivo, do="join", who="marta") == "error: there is no one called 'marta' here"
    ivo.state.update_agent(location="lockup")
    assert await use(ivo, do="join", who="wren") == "error: Wren isn't here"
    ivo.state.update_agent(location="ruins")
    wren.state.start_session(0, 0, 30, time.time() + 1800, kind="module", target="errands", expect="busy")
    assert await use(ivo, do="join", who="wren") == "error: Wren is busy with something else"
    wren.state.end_session()
    wren.state.update_agent(activity="sleeping")
    assert await use(ivo, do="join", who="wren") == "error: Wren is asleep"
    assert ivo.state.session() is None and wren.state.session() is None


@pytest.mark.asyncio
async def test_its_end_is_heard_once_in_the_owners_instance(world):
    wren, ivo = world.agents
    await use(wren, do="invite", names=["ivo"])
    await use(ivo, do="join", who="wren")
    with wren.acting():
        await M.end_session(wren.state, wren.s, M.runner_for(wren.s))
    ended = mod(wren)["state"]
    assert ended["times"] == 1 and ended["ended"]["parties"] == ["ivo"] and ended["ended"]["plan"] == 1
    assert ended["ended"]["interrupted"] is False and ended["ended"]["label"] == "out on a trip"
    assert ivo.state.session()["kind"] == "joint"                            # until his next step...
    await steps(ivo)
    assert ivo.state.session() is None and "ended" not in mod(ivo)["state"]  # ...which frees him, and his instance hears nothing
    await steps(wren)
    assert mod(wren)["state"]["times"] == 1


@pytest.mark.asyncio
async def test_it_ends_for_both_when_the_one_who_joined_leaves(world):
    wren, ivo = world.agents
    await use(wren, do="invite", names=["ivo"])
    await use(ivo, do="join", who="wren")
    await steps(wren)
    assert wren.state.session() is not None                                  # both still at it: nothing to settle
    with ivo.acting():
        assert await T.stop_working(ivo.ctx) == " (you stopped out on a trip early)"
    assert ivo.state.session() is None
    await steps(wren)
    assert wren.state.session() is None
    ended = mod(wren)["state"]
    assert ended["times"] == 1 and ended["ended"]["interrupted"] is True and ended["ended"]["parties"] == ["ivo"]


@pytest.mark.asyncio
async def test_it_ends_for_both_when_the_owner_stops(world):
    wren, ivo = world.agents
    await use(wren, do="invite", names=["ivo"])
    await use(ivo, do="join", who="wren")
    with wren.acting():
        assert await T.stop_working(wren.ctx) == " (you stopped out on a trip early)"
    assert mod(wren)["state"]["ended"]["interrupted"] is True
    ivo._wake.clear()
    await steps(ivo)
    assert ivo.state.session() is None and ivo._wake.is_set()                # freed, and woken to it
    (e,) = ivo.state.events_of(("joint_ended",))
    assert e["data"] == {"with": "Wren", "text": "out on a trip"}


@pytest.mark.asyncio
async def test_a_session_of_ones_own_is_left_alone(world):
    wren, ivo = world.agents
    wren.state.start_session(0, 0, 30, time.time() + 1800, kind="module", target="outing", expect="alone")
    ivo.state.start_session(0, 0, 30, time.time() + 1800, kind="walk", target="lockup")
    await steps(wren)
    with ivo.acting():
        await joint.step(ivo.state, ivo.s, M.runner_for(ivo.s))
    assert wren.state.session()["expect"] == "alone" and ivo.state.session()["kind"] == "walk"


# --- the ledger ---------------------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_contributions_are_kept_for_parties_and_shown_to_them(world):
    wren, ivo = world.agents
    await use(wren, do="invite", names=["ivo"])
    assert await use(wren, do="credit", who="ivo") == "noted"
    assert await use(wren, do="credit", who="wren") == "noted"               # the owner's own work counts too
    with wren.acting():
        rows = joint.ledger(wren.state, "wren", "outing", 1)
    assert [(r["who"], r["what"], r["minutes"]) for r in rows] == [("ivo", "carried the sack", 20), ("wren", "carried the sack", 20)]
    await use(ivo, do="look")
    done = mod(ivo)["state"]["joint"][0]["done"]
    assert [(d["who"], d["what"], d["minutes"]) for d in done] == [("ivo", "carried the sack", 20), ("wren", "carried the sack", 20)]
    assert set(done[0]) == {"who", "what", "minutes", "ts"}
    with ivo.acting():
        assert joint.ledger(ivo.state, "wren", "outing", 1) == rows     # the world's, whoever reads it
        assert joint.ledger(ivo.state, "ivo", "outing", 1) == [] and joint.ledger(ivo.state, "wren", "errands", 1) == []


@pytest.mark.asyncio
async def test_a_contribution_is_refused_for_one_who_isnt_a_party_or_a_plan_that_isnt_there(world):
    wren, ivo = world.agents
    await use(wren, do="invite")
    assert await use(wren, do="credit", who="ivo") == "error: `contribution.who` is the plan's owner or one of its parties"
    await use(wren, do="invite", names=["ivo"])
    assert await use(wren, do="credit", who="ivo", plan=7) == "error: `contribution.plan` is one of the plans it publishes"
    assert await use(wren, do="credit", who="marta") == "error: `contribution.who` is the plan's owner or one of its parties"
    assert await use(ivo, do="credit", who="ivo") == "error: `contribution.plan` is one of the plans it publishes"   # not his plan
    with wren.acting():
        assert joint.ledger(wren.state, "wren", "outing", 1) == []
    await use(wren, do="invite", open=True)
    assert await use(wren, do="credit", who="ivo") == "noted"                # open: anyone the owner has met


# --- minds stay private ---------------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_only_the_published_line_crosses(world):
    wren, ivo = world.agents
    with wren.acting():
        wren.state.add_memory("Ivo waters the trade wire. Don't tell him I know.", "diary")
        wren.state.add_memory("Meet nobody", "calendar", due_at=time.time() + 3600)
        m = M.live_named(wren.state, "outing")
        wren.state.update_module(m["id"], state={"secret": "the cache under the slab"})
    await use(wren, do="invite", names=["ivo"])
    with ivo.acting():
        ctx = M.context(ivo.state, ivo.s, M.live_named(ivo.state, "outing"), time.time())
    assert "cache under the slab" not in repr(ctx) and "waters the trade wire" not in repr(ctx) and "Meet nobody" not in repr(ctx)
    assert set(ctx["joint"][0]) == {"owner", "owner_name", "plan", "name", "status", "progress", "about", "brief", "together", "done"}


def test_a_world_rule_doesnt_read_joint_plans():
    from app import builder
    assert "joint" in M.READS and "joint" not in builder.RULE_READS and "contribution" in M.PROPOSES
    assert "contribution" not in builder.RULE_PROPOSES and "joint" not in M.AGENT_READS and "contribution" not in M.AGENT_PROPOSES


# --- what a party is shown ------------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_an_agent_is_shown_the_plans_of_others_it_is_part_of(world):
    from app import nightpass
    wren, ivo = world.agents
    with ivo.acting():
        assert joint.lines(ivo.state) == []
    await use(wren, do="invite", names=["ivo"])
    with ivo.acting():
        assert joint.lines(ivo.state) == ["Plans of others you're part of:", "- Wren's a trip out: bring a sack; Wren is here"]
    await use(wren, do="credit", who="ivo")
    await use(wren, do="credit", who="wren")
    ivo.state.update_agent(location="lockup")
    with ivo.acting():
        lines = joint.lines(ivo.state, time.time() + 2 * 3600)
        assert lines[1] == "- Wren's a trip out: bring a sack; so far: you carried the sack (2 hours ago), Wren carried the sack (2 hours ago)"
        assert joint.lines(ivo.state)[1].endswith("so far: you carried the sack (just now), Wren carried the sack (just now)")
        assert joint.lines(ivo.state)[1] in ivo._perception("timer", []).splitlines()
        f = nightpass.facts(ivo.state, ivo.s, time.time() + 2 * 3600)
        assert f["joint_lines"] == lines[1:] and f["plans"] == {}             # shown as facts: not a plan of his to pause or resume
        assert "Plans of others you're part of (theirs to run; you can lend a hand):\n" + lines[1] in nightpass._task(ivo.state, ivo.s, time.time(), {"summary": "A day."}, f, [], [])
    with wren.acting():
        assert joint.lines(wren.state) == []                                  # her own plan is her module's to show


# --- a thing made together ------------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_a_thing_is_made_with_the_parties_the_ledger_knows(world):
    from app import creations as cr
    wren, ivo = world.agents
    await use(wren, do="invite", names=["ivo"])
    await use(wren, do="credit", who="ivo")
    await use(wren, do="credit", who="wren")
    assert await use(wren, do="make", names=["ivo", "marta", "wren"]) == "made"
    (c,) = wren.state.creations()
    assert c["spec"]["made_with"] == ["Ivo"] and cr.describe(c).endswith(" - made with Ivo")      # it stays with its maker
    assert ivo.state.creations() == []
    (mine,) = wren.state.events_of(("made_together",))
    (his,) = ivo.state.events_of(("made_together",))
    assert {k: mine["data"][k] for k in ("name", "with", "maker")} == {"name": "Rain Gauge", "with": ["Ivo"], "maker": ""}
    assert {k: his["data"][k] for k in ("name", "with", "maker")} == {"name": "Rain Gauge", "with": ["Wren"], "maker": "Wren"}
    for a in (wren, ivo):
        (row,) = a.state.db.execute("SELECT label FROM facets WHERE key = 'made_together'").fetchall()
        assert row["label"] == "the first time you made something with someone"


@pytest.mark.asyncio
async def test_a_thing_isnt_made_with_one_who_did_nothing(world):
    wren, ivo = world.agents
    await use(wren, do="invite", names=["ivo"])
    assert await use(wren, do="make", names=["ivo"]) == "made"                # named, but the ledger has nothing of his
    (c,) = wren.state.creations()
    assert "made_with" not in c["spec"] and wren.state.events_of(("made_together",)) == [] and ivo.state.events_of(("made_together",)) == []
    assert await use(wren, do="make", open=True) == \
        "error: `creation.made_with` is {plan, who}: a plan it publishes and the keys of those it was made with"


# --- edges --------------------------------------------------------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_the_shapes_the_referee_holds_the_joint_proposals_to(world):
    wren, ivo = world.agents
    await use(wren, do="invite", names=["ivo"])
    with wren.acting():
        m = M.live_named(wren.state, "outing")
        row = {"plan": 1, "who": "ivo", "what": "carried the sack"}
        assert M._contribution(wren.state, m, [row, {**row, "minutes": 1440}]) == [
            {"plan": 1, "who": "ivo", "what": "carried the sack", "minutes": 0.0}, {"plan": 1, "who": "ivo", "what": "carried the sack", "minutes": 1440.0}]
        assert M._contribution(wren.state, m, {**row, "what": "x" * 200})[0]["what"] == "x" * 80
        assert len(M._contribution(wren.state, m, [row] * 5)) == 5
        for bad in ([], [row] * 6, {**row, "what": " "}, {**row, "minutes": 1441}, {**row, "minutes": -1}, {**row, "who": 7}, {**row, "extra": 1},
                    {"plan": 1, "who": "ivo"}, "ivo"):
            with pytest.raises(M.Refused, match=r"^`contribution` is \{plan, who, what, minutes\?\}, or a list of them$"):
                M._contribution(wren.state, m, bad)
        ok = {"module": "outing", "what": "share", "to": "ivo", "plan": 1}
        assert M._request(wren.state, m, ok) == {"module": "outing", "what": "share", "args": {}, "to": "ivo", "plan": 1}
        for bad in ({k: v for k, v in ok.items() if k != "plan"}, {k: v for k, v in ok.items() if k != "to"}, {**ok, "plan": "trip"}, {**ok, "plan": 0}):
            with pytest.raises(M.Refused, match=r"^`request` is \{module, what, args\?\}, or \{module, what, args\?, to, plan\} to the same module of another's$"):
                M._request(wren.state, m, bad)
        with pytest.raises(M.Refused, match="^outing answers: share$"):
            M._request(wren.state, m, {**ok, "what": "steal"})
    with ivo.acting():
        m = M.live_named(ivo.state, "outing")
        base = {"minutes": 30, "label": "out"}
        assert M._session(ivo.state, base, m) == {"minutes": 30.0, "label": "out", "working": False, "about": ""}
        assert M._session(ivo.state, {**base, "with": "wren", "plan": 1}, m) == {"minutes": 30.0, "label": "out", "working": False, "about": "",
                                                                                "with": "wren", "plan": 1}
        for bad in ({**base, "with": "wren"}, {**base, "plan": 1}, {**base, "with": "wren", "plan": "trip"}):
            with pytest.raises(M.Refused, match=r"^`session` is \{minutes \(1 to 240\), label, working\?, about\?, with\?, plan\?\}"):
                M._session(ivo.state, bad, m)


@pytest.mark.asyncio
async def test_a_party_is_shown_the_ledgers_latest(world):
    wren, ivo = world.agents
    await use(wren, do="invite", names=["ivo"])
    with wren.acting():
        for i in range(12):
            wren.state.add_contribution("wren", "outing", "1", "ivo", f"did thing {i}", i, time.time())
    await use(ivo, do="look")
    done = mod(ivo)["state"]["joint"][0]["done"]
    assert [d["what"] for d in done] == [f"did thing {i}" for i in range(2, 12)] and joint.DONE_SHOWN == 10
    with ivo.acting():
        line = joint.lines(ivo.state)[1]
    assert "so far: you did thing 9 (just now), you did thing 10 (just now), you did thing 11 (just now)" in line and "thing 8" not in line


@pytest.mark.asyncio
async def test_a_session_whose_time_is_up_ends_as_any_does_though_the_other_went_first(world):
    wren, ivo = world.agents
    await use(wren, do="invite", names=["ivo"])
    await use(ivo, do="join", who="wren")
    ends = wren.state.session()["ends_at"]
    ivo.state.end_session()                                                   # his mirror ended on time, a beat before hers
    with wren.acting():
        assert await joint.step(wren.state, wren.s, M.runner_for(wren.s), now=ends) is False
        assert wren.state.session() is not None                               # left for the end of a session, not cut short
        assert await joint.step(wren.state, wren.s, M.runner_for(wren.s), now=ends - 1) is True
    assert mod(wren)["state"]["ended"]["interrupted"] is True and wren.state.session() is None
    with wren.acting():
        assert await joint.step(wren.state, wren.s, M.runner_for(wren.s)) is False      # nothing on: nothing to do


@pytest.mark.asyncio
async def test_the_one_who_joined_is_woken_and_no_one_else(world):
    wren, ivo = world.agents
    await use(wren, do="invite", names=["ivo"])
    await use(ivo, do="join", who="wren")
    wren.state.end_session()
    wren._wake.clear(), ivo._wake.clear()
    with ivo.acting():
        assert await joint.step(ivo.state, ivo.s, M.runner_for(ivo.s)) is True
    assert ivo._wake.is_set() and not wren._wake.is_set()


@pytest.mark.asyncio
async def test_only_one_met_and_here_hears_they_were_named(world):
    wren, ivo = world.agents
    wren.state.db.execute("DELETE FROM meta WHERE key = 'met:ivo'")
    with wren.acting():
        assert joint.tell_named(wren.state, {}, {"plans": [{"id": 1, "name": "a trip out", "with": ["ivo", "nobody"]}]}) == 0     # not met
        others.meet(wren.state, ivo)
        assert joint.tell_named(wren.state, None, {"plans": [{"id": 1, "name": "a trip out", "with": ["ivo", "nobody", 7]}, "x", {"id": None}]}) == 1
        assert joint.tell_named(wren.state, {"plans": [{"id": 1, "name": "a trip out", "with": ["ivo"]}]},
                                {"plans": [{"id": 1, "name": "a trip out", "with": ["ivo"]}, {"id": 2, "name": "another", "with": ["ivo"]}]}) == 1
        assert joint.tell_named(wren.state, {}, {"plans": "none"}) == 0 and joint.tell_named(wren.state, {}, {"plans": [{"id": 3, "with": "ivo"}]}) == 0
    assert [e["data"]["text"] for e in reversed(ivo.state.events_of(("named_by",)))] == ["a trip out", "another"]
    assert joint.name_of("ivo") == "Ivo" and joint.name_of("nobody") == "nobody"


# --- edges the mutants found --------------------------------------------------------------------------------------------------------

async def stepped(agent, now=None):
    with agent.acting():
        return await joint.step(agent.state, agent.s, M.runner_for(agent.s), now)


@pytest.mark.asyncio
async def test_the_step_says_whether_it_ended_anything(world):
    wren, ivo = world.agents
    assert await stepped(wren) is False                                       # nothing on
    await use(wren, do="invite", names=["ivo"])
    await use(ivo, do="join", who="wren")
    assert await stepped(wren) is False and await stepped(ivo) is False       # both at it
    assert wren.state.session()["party"] == "ivo" and ivo.state.session()["kind"] == "joint"
    ivo.state.end_session()
    assert await stepped(wren) is True and wren.state.session() is None
    wren.state.start_session(0, 0, 30, time.time() + 1800, kind="walk", target="lockup")
    assert await stepped(wren) is False


@pytest.mark.asyncio
async def test_a_session_with_someone_who_is_no_longer_in_the_world_ends(world):
    wren, ivo = world.agents
    wren.state.start_session(0, 0, 30, time.time() + 1800, kind="module", target="outing", expect="out", party="ghost", plan="1")
    ivo.state.start_session(0, 0, 30, time.time() + 1800, kind="joint", target="ghost", expect="out")
    assert await stepped(wren) is True and await stepped(ivo) is True
    assert wren.state.session() is None and ivo.state.session() is None


@pytest.mark.asyncio
async def test_the_mirror_ends_unless_the_owner_is_at_that_session_with_this_one(world):
    wren, ivo = world.agents
    ivo.state.start_session(0, 0, 30, time.time() + 1800, kind="joint", target="wren", expect="out")
    wren.state.start_session(0, 0, 30, time.time() + 1800, kind="module", target="outing", expect="out", party="marta", plan="1")
    assert await stepped(ivo) is True                                         # hers is with someone else
    ivo.state.start_session(0, 0, 30, time.time() + 1800, kind="joint", target="wren", expect="out")
    wren.state.start_session(0, 0, 30, time.time() + 1800, kind="walk", target="lockup", party="ivo")
    assert await stepped(ivo) is True                                         # hers is something else now


@pytest.mark.asyncio
async def test_a_session_cut_short_is_told_by_the_time_given(world):
    wren, ivo = world.agents
    await use(wren, do="invite", names=["ivo"])
    await use(ivo, do="join", who="wren")
    began = wren.state.session()["started_at"]
    ivo.state.end_session()
    assert await stepped(wren, began + 600) is True
    assert mod(wren)["state"]["ended"]["minutes"] == 10                       # ten minutes in, by the time passed in


@pytest.mark.asyncio
async def test_a_session_started_runs_its_minutes_from_now_and_carries_what_it_is_about(world):
    wren, ivo = world.agents
    await use(wren, do="invite", names=["ivo"])
    before = time.time()
    await use(ivo, do="join", who="wren", via="the well")
    mine, theirs = ivo.state.session(), wren.state.session()
    assert before + 1800 <= mine["ends_at"] <= time.time() + 1800
    assert mine["about"] == "the well" and theirs["about"] == "the well"
    assert mine["project_id"] == 0 and theirs["project_id"] == 0


@pytest.mark.asyncio
async def test_anyone_met_joins_an_open_plan(world):
    wren, ivo = world.agents
    await use(wren, do="invite", open=True)
    assert await use(ivo, do="join", who="wren") == "off"
    with ivo.acting():
        assert joint.shared(ivo.state, wren, "outing", 1) is True
    with wren.acting():
        assert joint.shared(wren.state, ivo, "outing", 1) is True


def test_requests_asked_are_counted_by_the_day(world):
    wren, ivo = world.agents
    then = time.time() - 5 * 86400
    with wren.acting():
        joint.ask(wren.state, ivo, "outing", "share", {"n": 1}, 1, then)
        joint.ask(wren.state, ivo, "outing", "share", {"n": 2}, 1, then)
        assert joint.asked(wren.state, "ivo", then) == 2
        assert joint.asked(wren.state, "ivo", then + 86400) == 0              # the same minute of the next day is another day
        assert joint.asked(wren.state, "ivo", time.time()) == 0
    reqs = mod(ivo)["requests"]
    assert [r["args"] for r in reqs] == [{"n": 1}, {"n": 2}] and reqs[0]["ts"] == then


def test_the_ten_latest_requests_wait_for_the_other(world):
    wren, ivo = world.agents
    with wren.acting():
        for n in range(12):
            joint.ask(wren.state, ivo, "outing", "share", {"n": n}, 1, time.time())
    assert [r["args"]["n"] for r in mod(ivo)["requests"]] == list(range(2, 12))


def test_those_newly_named_are_told_each_once_and_the_rest_passed_over(world):
    wren, ivo = world.agents
    old = {"plans": [{"id": 1, "name": "a trip", "with": ["ghost", "ivo"]}]}
    new = {"plans": [{"id": 1, "name": "a trip", "with": ["ghost", "ivo"]}, {"id": 2, "with": ["ghost", "ivo"]}, {"id": 3, "name": "a dig", "with": ["ivo"]},
                     {"id": 4, "name": "odd", "with": {"ivo": 1}}]}
    with wren.acting():
        assert joint.tell_named(wren.state, old, new) == 2                    # not plan 1 again, nor a ghost, nor a list that isn't one
    assert [e["data"]["text"] for e in ivo.state.events_of(("named_by",))] in (["", "a dig"], ["a dig", ""])
    old = {"plans": [{"id": 1, "name": "a trip", "with": ["ivo"]}]}
    new = {"plans": [{"id": 1, "name": "a trip", "with": ["ivo", "wren", "ivo"]}]}
    with wren.acting():
        assert joint.tell_named(wren.state, old, new) == 0                    # one already named comes first: the rest are still looked at


def test_a_plan_with_no_brief_is_shown_without_one(world, monkeypatch):
    wren, ivo = world.agents
    plan = {"owner": "wren", "owner_name": "Wren", "plan": 1, "name": "trip", "status": "active", "progress": None, "about": "", "brief": "",
            "together": False, "done": []}
    monkeypatch.setattr(joint, "read", lambda state, module: [plan] if module == "outing" else [])
    with ivo.acting():
        assert joint.lines(ivo.state) == ["Plans of others you're part of:", "- Wren's trip"]


@pytest.mark.asyncio
async def test_reading_joint_plans_looks_up_one_module_of_each_other_agent_not_all_of_them(world, monkeypatch):
    """Every module call that reads `joint` does this, for every other agent: listing all their live modules each time (and decoding
    each one's code and state) held the engine up enough to time other hooks out (Gate 3, 0.72.0)."""
    wren, ivo = world.agents
    await use(wren, do="invite", names=["ivo"])

    def all_of_them(*a, **kw):
        raise AssertionError("listed every module of another agent")
    monkeypatch.setattr(wren.state, "modules", all_of_them)
    with ivo.acting():
        (j,) = joint.read(ivo.state, "outing")
        assert (j["owner"], j["plan"], j["name"], j["brief"]) == ("wren", 1, "a trip out", "bring a sack")
        assert joint.read(ivo.state, "errands") == [] and joint.read(ivo.state, "no-such-module") == []
        assert joint.plan_of(wren.state, "outing", 1)["name"] == "a trip out" and joint.plan_of(wren.state, "errands", 1) is None
        assert await use(ivo, do="join", who="wren") == "off"


def test_plans_of_one_module_are_the_same_as_that_modules_among_all(world):
    wren, ivo = world.agents
    for name in ("outing", "errands"):
        m = mod(wren, name)
        wren.state.update_module(m["id"], facts={"plans": [{"id": 1, "name": name + " plan", "status": "active", "with": ["ivo"]}], "plan_limit": 2})
    with wren.acting():
        everything = M.plans(wren.state)
        assert [p["module"] for p in everything] == ["outing", "errands"]
        assert M.plans(wren.state, "errands") == [p for p in everything if p["module"] == "errands"]
        assert M.plans(wren.state, "outing")[0]["limit"] == 2 and M.plans(wren.state, "nothing") == []
        m = mod(wren, "errands")
        M.disable(wren.state, m["id"], "off")
        assert M.plans(wren.state, "errands") == []                           # only a live module's
