"""Crafting on the joint hooks (docs/DESIGN-together.md, release 4): a project names someone to work on it with, who sees it among the
plans they are part of and lends a hand with `work_on`, naming it, at their own home as they work on anything (the tool is home's).
Apart, their time counts at half the pace; with the owner come over and beside them, in full.
The owner's project moves, the ledger says who did what, and the thing made at the end is made with them."""
import json
import os
import time

import pytest

from app import joint, loop, modules as M, others, world_pack as W
from app.config import Settings
from app.llm.base import ToolCall
from app.llm.fake import FakeBackend
from tests.test_agents import two
from tests.test_projects import crafting

STEPS = [{"name": "cut the float", "minutes": 60}, {"name": "fit the scale", "minutes": 30}]


@pytest.fixture
def world(tmp_path):
    os.makedirs(tmp_path / "data")
    pack = two(tmp_path)
    (pack / "content.json").write_text(json.dumps({"crafting": {"abilities": ["handiness", "precision"], "default_abilities": ["handiness"]}}))
    s = Settings(world_pack=str(pack), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual",
                 tools=["say", "rest", "go_to"], reflect_hour=99, min_tick_interval=0, modules="on", module_runner="local", work_speed=1e6,
                 sleep=False)
    w = loop.build(s, FakeBackend())
    wren, ivo = w.agents
    for a in w.agents:
        a.state.update_agent(location="lockup")                              # Ivo's home: Wren has come over
    with wren.acting():
        others.seen(wren.state)
        crafting(wren.state, speed=1e6)
    yield w
    W.set_active(W.load(Settings()))


async def tool(agent, tool_name, /, **args):
    with agent.acting():
        return (await agent._run_tool(ToolCall(id="1", name=tool_name, arguments=args), 0))["content"]


async def time_up(agent):
    agent.state.db.execute("UPDATE work_session SET ends_at = ?", (time.time() - 1,))
    agent.state.db.commit()
    await agent.step()


def project(agent, pid=1):
    with agent.acting():
        return agent.state.store("crafting")["projects"][str(pid)]


async def gauge(wren, **more):
    return await tool(wren, "start_project", name="Tide gauge", goal="read the tide from the bank", steps=STEPS, **more)


@pytest.mark.asyncio
async def test_a_project_names_who_it_is_with(world):
    wren, ivo = world.agents
    out = await gauge(wren, **{"with": ["Ivo"]})
    assert out.startswith("started project #1 Tide gauge") and out.endswith(" Ivo can lend a hand: work_on it, naming it.")
    assert project(wren)["with"] == ["ivo"]
    with wren.acting():
        (p,) = [p for p in M.plans(wren.state) if p["module"] == "crafting"]
    assert p["with"] == ["ivo"] and p["brief"] == "read the tide from the bank. The step now: cut the float."
    with ivo.acting():
        assert joint.lines(ivo.state) == ["Plans of others you're part of:",
                                          "- Wren's Tide gauge (0% done): read the tide from the bank. The step now: cut the float.; Wren is here"]


@pytest.mark.asyncio
async def test_someone_unknown_cant_be_named(world):
    wren, ivo = world.agents
    assert await gauge(wren, **{"with": ["Marta"]}) == "error: there's no one called 'Marta' to work with"
    assert await gauge(wren, **{"with": ["Wren"]}) == "error: there's no one called 'Wren' to work with"
    with wren.acting():
        assert wren.state.store("crafting").get("projects") in (None, {})


@pytest.mark.asyncio
async def test_someone_is_named_later_by_revising_the_plan(world):
    wren, ivo = world.agents
    await gauge(wren)
    assert project(wren).get("with", []) == []
    assert await tool(wren, "revise_plan", project="Tide gauge", **{"with": ["ivo"]}) == "Ivo can lend a hand with Tide gauge now"
    assert project(wren)["with"] == ["ivo"]
    assert await tool(wren, "revise_plan", project="Tide gauge", **{"with": []}) == "error: give steps to add, steps to drop, or what you learned"


@pytest.mark.asyncio
async def test_a_party_lends_a_hand_side_by_side(world):
    wren, ivo = world.agents
    await gauge(wren, **{"with": ["Ivo"]})
    out = await tool(ivo, "work_on", project="Wren's Tide gauge", minutes=40)
    assert out.startswith("you settle in to lend a hand with Wren's Tide gauge for 40 min, beside Wren.")
    assert ivo.state.session()["kind"] == "module" and wren.state.session() is None          # she is free to work on it too
    await time_up(ivo)
    await wren.step()
    p = project(wren)
    assert p["stages"][0]["progress"] == 40 and p["history"][-1]["text"] == "Ivo put about 40 minutes into it." and p["history"][-1]["by"] == "Ivo"
    with wren.acting():
        rows = joint.ledger(wren.state, "wren", "crafting", 1)
    assert [(r["who"], r["what"], r["minutes"]) for r in rows] == [("ivo", "worked on cut the float", 40)]
    (lent,) = wren.state.events_of(("lent_a_hand",))
    assert lent["data"]["read"]["line"] == "Ivo put about 40 minutes into your Tide gauge (cut the float)."
    (helped,) = ivo.state.events_of(("lent_a_hand",))
    assert helped["data"]["read"]["line"] == "You put about 40 minutes into Wren's Tide gauge, beside Wren."
    assert ivo.state.abilities().get("handiness", 0) > 0                      # the helper's practice is their own


@pytest.mark.asyncio
async def test_apart_it_counts_at_half_the_pace(world):
    wren, ivo = world.agents
    await gauge(wren, **{"with": ["Ivo"]})
    wren.state.update_agent(location="shelter")                              # she has gone home
    out = await tool(ivo, "work_on", project="tide gauge", minutes=40)
    assert out.startswith("you settle in to lend a hand with Wren's Tide gauge for 40 min. Apart from Wren it goes at half the pace.")
    await time_up(ivo)
    await wren.step()
    assert project(wren)["stages"][0]["progress"] == 20
    with wren.acting():
        assert [r["minutes"] for r in joint.ledger(wren.state, "wren", "crafting", 1)] == [20]


@pytest.mark.asyncio
async def test_a_helper_cant_finish_the_step_alone(world):
    wren, ivo = world.agents
    await gauge(wren, **{"with": ["Ivo"]})
    for _ in range(2):
        await tool(ivo, "work_on", project="Wren's Tide gauge", minutes=60)
        await time_up(ivo)
        await wren.step()
    p = project(wren)
    assert p["stages"][0]["progress"] == 59 and p["status"] == "active"      # the last of it, and what it needs, are the owner's
    with wren.acting():
        assert [r["minutes"] for r in joint.ledger(wren.state, "wren", "crafting", 1)] == [59]   # the second hour changed nothing


@pytest.mark.asyncio
async def test_one_who_isnt_named_cant_work_on_it(world):
    wren, ivo = world.agents
    await gauge(wren)
    out = await tool(ivo, "work_on", project="Wren's Tide gauge", minutes=40)
    assert out.startswith("error: no active project like \"Wren's Tide gauge\"") and ivo.state.session() is None


@pytest.mark.asyncio
async def test_ones_own_project_of_that_name_comes_first(world):
    wren, ivo = world.agents
    await gauge(wren, **{"with": ["Ivo"]})
    await gauge(ivo)
    out = await tool(ivo, "work_on", project="Tide gauge", minutes=30)
    assert out.startswith("you settle in to work on Tide gauge, ")


@pytest.mark.asyncio
async def test_help_on_a_project_that_was_put_down_changes_nothing(world):
    wren, ivo = world.agents
    await gauge(wren, **{"with": ["Ivo"]})
    await tool(ivo, "work_on", project="Wren's Tide gauge", minutes=40)
    await tool(wren, "abandon_project", project="Tide gauge", reason="the bank washed out")
    await time_up(ivo)
    await wren.step()
    assert project(wren)["stages"][0]["progress"] == 0 and wren.state.events_of(("lent_a_hand",)) == []
    with wren.acting():
        assert joint.ledger(wren.state, "wren", "crafting", 1) == []


@pytest.mark.asyncio
async def test_what_is_made_in_the_end_is_made_with_the_one_who_helped(world):
    from app import creations as cr
    wren, ivo = world.agents
    wren.state.update_agent(location="shelter")
    await tool(wren, "start_project", name="Tide gauge", goal="read the tide from the bank", steps=[STEPS[0]], **{"with": ["Ivo"]})
    await tool(ivo, "work_on", project="Wren's Tide gauge", minutes=60)      # apart: half of it counts
    await time_up(ivo)
    await wren.step()
    assert project(wren)["stages"][0]["progress"] == 30
    for _ in range(12):                                                       # she works it through, however the die falls
        if project(wren)["status"] != "active":
            break
        await tool(wren, "work_on", project="Tide gauge", minutes=60)
        await time_up(wren)
    assert project(wren)["status"] == "done"
    (c,) = wren.state.creations()
    assert c["spec"]["made_with"] == ["Ivo"] and cr.describe(c).endswith(" - made with Ivo")
    assert [e["data"]["maker"] for e in ivo.state.events_of(("made_together",))] == ["Wren"]
