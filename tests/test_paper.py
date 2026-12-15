"""The shipped `paper` module (docs/DESIGN-modules.md, "News and posting"): once a week, the week's news on one page, posted on a
fixture the world's data names."""
import time
from dataclasses import replace
from datetime import datetime

import pytest

from app import modules as M, world_pack as W
from app.config import Settings
from tests.test_fixtures import act, build
from tests.test_modules import live
from tests.test_news import board

DAY = 86400


def code():
    out = {}
    exec(M.library("paper")[1], out)
    return out


G = code()


def test_the_next_issue_is_the_next_time_it_is_that_hour_on_that_day():
    monday = 4 * DAY                                           # 5 January 1970, a Monday, at midnight UTC
    assert G["next_issue"](monday, 0, "monday", 8) == monday + 8 * 3600
    assert G["next_issue"](monday + 8 * 3600, 0, "monday", 8) == monday + 7 * DAY + 8 * 3600       # just gone: a week on
    assert G["next_issue"](monday, 0, "sunday", 8) == monday + 6 * DAY + 8 * 3600
    assert G["next_issue"](monday, 0, "someday", 8) == monday + 6 * DAY + 8 * 3600                 # a day it can't read: Sunday
    assert G["next_issue"](monday + 23 * 3600, 2 * 3600, "tuesday", 0) == monday + 22 * 3600 + 7 * DAY   # Tuesday there already, an hour in
    assert G["next_issue"](monday + 21 * 3600, 2 * 3600, "tuesday", 0) == monday + 22 * 3600
    assert G["local_day"](monday + 23 * 3600, 2 * 3600) == 5 and G["local_day"](monday + 23 * 3600, 0) == 4


def test_the_page_is_the_latest_news_oldest_first_under_a_title_and_date_and_only_what_fits():
    news = [{"who": "Wren", "at": 1, "text": "read the dust: thin"}, {"who": "Ivo", "at": 2, "text": "Wire at the lock-up.", "on": "tally board", "where": "the village"},
            {"who": "Sela", "at": 3, "text": "sold 2 x rope"}]
    assert G["page"]("the gate sheet", 4, news, 8) == (
        "The gate sheet, 5 January. Wren: read the dust: thin | Ivo: Wire at the lock-up. (on the tally board, the village) | Sela: sold 2 x rope", 3)
    assert G["page"]("the gate sheet", 4, news, 2) == ("The gate sheet, 5 January. Ivo: Wire at the lock-up. (on the tally board, the village) | Sela: sold 2 x rope", 2)
    assert G["page"]("the gate sheet", 4, [], 8) == ("The gate sheet, 5 January. ", 0) == G["page"]("the gate sheet", 4, news, 0)
    long = [{"who": "Wren", "at": i, "text": str(i) + "x" * 196} for i in range(8)]
    text, n = G["page"]("the gate sheet", 4 + 31 + 28, long, 8)
    assert n == 5 and len(text) <= G["ROOM"] == 1200 and text.startswith("The gate sheet, 5 March. Wren: 3x") and text.endswith("x")


@pytest.fixture
def world(tmp_path):
    yield build(tmp_path)
    W.set_active(W.load(Settings()))


def paper(st, **params):
    man, src = M.library("paper")
    man.pop("reason", None)
    return live(st, {**man, "params": {**man["params"], "title": "the gate sheet", "at": "ruins", **params}}, src, author="library")


async def call(agent, m, hook, now):
    with agent.acting():
        return await M.call(agent.state, agent.s, M.runner_for(replace(agent.s, modules="on", module_runner="local")), m, hook, now)


@pytest.mark.asyncio
async def test_on_its_day_the_weeks_news_is_posted_where_the_world_says_and_the_next_is_a_week_on(world):
    wren, ivo = world.agents
    now = time.time()
    m = paper(wren.state, day=datetime.fromtimestamp(now).strftime("%A").lower(), hour=0)
    assert (await call(wren, m, "on_install", now))["refused"] == ""
    first = wren.state.module(m["id"])["due"]
    assert now < first <= now + 7 * DAY + 1
    ivo.state.remember(now - 900, "sold", by="market", read={"public": "sold 3 x wire"})
    await act(ivo, "use_item", item="notice board", write="Two lengths of wire at the lock-up.")
    r = await call(wren, wren.state.module(m["id"]), "on_time", now + 60)      # (not at `first`: the week it gathers would depend on the hour)
    assert r["refused"] == "" and r["ok"]
    (sheet,) = [p for p in board(wren) if p.get("posted")]
    assert sheet["by"] == "the gate sheet" and sheet["text"].startswith("The gate sheet, ")
    assert sheet["text"].endswith(". Ivo: sold 3 x wire | Ivo: Two lengths of wire at the lock-up. (on the notice board, the ruins)")
    again = wren.state.module(m["id"])["due"]
    assert again > now + 60 and abs((again - first + 3.5 * DAY) % (7 * DAY) - 3.5 * DAY) <= 3600     # a week apart (a clock change aside)
    (e,) = wren.state.events_of(["issue"], 5)
    assert e["data"]["items"] == 2 and e["data"]["read"] == {"line": "the gate sheet came out: 2 things from the week",
                                                             "public": "the gate sheet came out: 2 things from the week"}
    assert "- the gate sheet, " in await act(ivo, "use_item", item="notice board", purpose="read")


@pytest.mark.asyncio
async def test_a_week_with_nothing_public_has_no_issue(world):
    wren, _ = world.agents
    now = time.time()
    m = paper(wren.state)
    r = await call(wren, m, "on_time", now)
    assert r["refused"] == "" and board(wren) == [] and wren.state.events_of(["issue"], 5) == []
    assert wren.state.module(m["id"])["due"] > now
    wren.state.remember(now - 60, "sold", by="market", read={"public": "sold a tin"})
    assert (await call(wren, wren.state.module(m["id"]), "on_time", now + 1))["refused"] == ""
    assert wren.state.events_of(["issue"], 5)[0]["data"]["read"]["line"] == "the gate sheet came out: 1 thing from the week"


def test_it_is_one_of_the_engines_shipped_rules_and_the_worlds_own():
    assert "paper" in M.RULES and M.library("paper")[0]["scope"] == "world"


@pytest.mark.parametrize("world, title, on, at", [("pip", "the Lantern", "notice board", "library"), ("ashfall", "the gate sheet", "tally board", "village")])
def test_each_world_names_its_paper_and_a_fixture_it_really_has(world, title, on, at):
    import json
    from pathlib import Path
    d = Path(__file__).resolve().parent.parent / "worlds" / world
    (entry,) = [m for m in json.loads((d / "world.json").read_text())["modules"] if isinstance(m, dict) and m["module"] == "std:paper"]
    assert entry["params"] == {"title": title, "on": on, "at": at}
    places = json.loads((d / "places.json").read_text())
    spots = [*places["start"], *([places["library"]] if places.get("library") else [])]
    assert any(p["key"] == at and any(f["name"] == on and f.get("writable") for f in p.get("fixtures", [])) for p in spots)
