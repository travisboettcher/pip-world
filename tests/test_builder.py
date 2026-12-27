"""Modules, step 4 (docs/DESIGN-modules.md, "The builder"): once a night, the world may propose one small rule of its own."""
import time
from datetime import datetime

import pytest

from app import builder as B
from app import modules as M
from app import world_pack as W
from tests.test_modules import NOW, live, rule, shipped_layouts
from tests.test_projects import make, report

BELL = ('def on_install(ctx):\n    return {"schedule": ctx["now"] + 3600}\n'
        'def on_time(ctx):\n    return {"event": "The bell in the square rings.", "schedule": ctx["now"] + 3600}\n')
BROKEN = 'def on_tick(ctx):\n    return 1/0\n'


def world(tmp_path, script=(), **kw):
    for k, v in (("modules", "on"), ("module_runner", "local"), ("module_builder", "on")):
        kw.setdefault(k, v)
    s, st, gm, agent = make(tmp_path, list(script), **kw)
    return s, st, gm, agent


def draft(**kw):
    return report(**{"action": "propose", "name": "Market Bell", "reason": "A bell for the hours.", "code": BELL, **kw})


FITS = report(fits=True, why="Quiet, and new.")


async def night(st, s, agent, now=NOW):
    return await B.night(st, s, agent.gm, agent.runner, now)


# --- when it runs ------------------------------------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_the_builder_runs_once_a_night_and_only_when_it_can(tmp_path):
    s, st, gm, agent = world(tmp_path, [report(action="nothing", reason="The world is fine as it is.")])
    assert await B.night(st, s, None, agent.runner, NOW) is None and await B.night(st, s, agent.gm, None, NOW) is None
    s.module_builder = "off"
    assert await night(st, s, agent) is None
    s.module_builder = "on"
    assert await night(st, s, agent) == {"outcome": "nothing", "why": "The world is fine as it is."}
    assert st.events(1)[0]["kind"] == "builder" and st.events(1)[0]["data"] == {"outcome": "nothing", "why": "The world is fine as it is."}
    assert await night(st, s, agent, NOW + 60) is None and len(gm.calls) == 1                     # once a night
    assert st.meta("builder_day") == datetime.fromtimestamp(NOW).date().isoformat()
    assert (await night(st, s, agent, NOW + 86400)) == {"outcome": "failed", "why": "the GM gave no answer"}   # the next night it tries again


@pytest.mark.asyncio
async def test_a_proposal_that_fits_waits_for_the_owner(tmp_path):
    s, st, gm, agent = world(tmp_path, [draft(name="Market Bell!!"), FITS])
    r = await night(st, s, agent)
    m = st.module(r["module"])
    assert r == {"outcome": "proposed", "name": "market-bell", "module": m["id"], "status": "waiting", "clean": True, "revised": False}
    assert (m["author"], m["kind"], m["reason"], m["source"]) == ("world", "rule", "A bell for the hours.", BELL)
    assert m["manifest"]["hooks"] == ["on_install", "on_time"] and m["manifest"]["proposes"] == list(B.RULE_PROPOSES)
    assert m["manifest"]["reads"] == [r for r in M.READS if r not in ("subject", "joint")] and m["report"]["logged"]
    assert gm.calls[0]["system"] == B.SYSTEM and gm.calls[1]["system"] == B.SYSTEM


@pytest.mark.asyncio
async def test_an_idea_that_doesnt_fit_is_dropped(tmp_path):
    s, st, gm, agent = world(tmp_path, [draft(), report(fits=False, why="Too loud for this world.")])
    assert await night(st, s, agent) == {"outcome": "dropped", "name": "market-bell", "why": "Too loud for this world."}
    assert st.modules() == []
    (tmp_path / "x").mkdir()
    s2, st2, gm2, agent2 = world(tmp_path / "x", [draft()])
    assert (await night(st2, s2, agent2))["why"] == "the check gave no answer"


@pytest.mark.asyncio
async def test_a_trial_that_goes_wrong_gets_one_fix(tmp_path):
    s, st, gm, agent = world(tmp_path, [draft(code=BROKEN), FITS, report(code=BELL)])
    r = await night(st, s, agent)
    m = st.module(r["module"])
    assert r["clean"] and m["version"] == 2 and m["source"] == BELL and [x["status"] for x in st.modules()] == ["replaced", "waiting"]
    assert "It went wrong: on_tick: line 2: ZeroDivisionError: division by zero." in gm.calls[2]["messages"][0]["content"]


@pytest.mark.asyncio
async def test_a_fix_that_doesnt_help_leaves_the_first_try_and_bad_code_can_be_fixed_too(tmp_path):
    s, st, gm, agent = world(tmp_path, [draft(code=BROKEN), FITS, report(code="import os")])
    r = await night(st, s, agent)
    assert r["clean"] is False and st.module(r["module"])["source"] == BROKEN and len(st.modules()) == 1
    (tmp_path / "b").mkdir()
    s, st, gm, agent = world(tmp_path / "b", [draft(code="import os"), FITS, report(code=BELL)])
    r = await night(st, s, agent)
    assert r["outcome"] == "proposed" and r["clean"] and st.module(r["module"])["version"] == 1
    assert "`import os` isn't allowed" in gm.calls[2]["messages"][0]["content"]
    (tmp_path / "c").mkdir()
    s, st, gm, agent = world(tmp_path / "c", [draft(code="import os"), FITS, report(code="import sys")])
    r = await night(st, s, agent)
    assert r["outcome"] == "failed" and r["why"].startswith("line 1: `import sys` isn't allowed")
    (tmp_path / "d").mkdir()
    s, st, gm, agent = world(tmp_path / "d", [draft(code="import os"), FITS])
    assert (await night(st, s, agent))["why"].startswith("line 1: `import os` isn't allowed")


@pytest.mark.asyncio
async def test_the_builder_can_revise_its_own_and_hears_the_owner(tmp_path):
    s, st, gm, agent = world(tmp_path)
    old = live(st, rule(name="market-bell"), BELL)
    M.disable(st, old["id"], "it rang at night")
    gm.queue(report(action="revise", revises="market-bell", reason="Quiet after dark.", code=BELL), FITS)
    r = await night(st, s, agent)
    assert r["revised"] and st.module(r["module"])["version"] == 2 and st.module(r["module"])["replaces"] == old["id"]
    assert "market-bell (rule; by you; disabled): " in gm.calls[0]["messages"][0]["content"]
    assert "The owner said: it rang at night" in gm.calls[0]["messages"][0]["content"]
    gm.queue(report(action="revise", revises="nothing-here", reason="x", code=BELL))
    assert (await night(st, s, agent, NOW + 86400))["why"] == "there is no module of yours called 'nothing-here' to revise"
    gm.queue(draft(name="market bell"))
    assert await night(st, s, agent, NOW + 2 * 86400) == {"outcome": "failed", "name": "market-bell", "why": "a module with that name already exists"}


@pytest.mark.asyncio
async def test_what_the_builder_is_shown(tmp_path):
    s, st, gm, agent = world(tmp_path, [report(action="nothing", reason="quiet")])
    st.add_memory("a kite to fly over the hill", "wishlist", "thing")
    st.log("world_changed", effect="e", text="peas")
    st.log("say", text="private words")
    await night(st, s, agent, time.time())
    prompt = gm.calls[0]["messages"][0]["content"]
    assert B.bible(s) in prompt and "Modules that already exist:\n(none yet)" in prompt and "How a module works:" in prompt
    assert "world_changed: peas" in prompt and "private words" not in prompt and "Places Pip has only heard of: none" in prompt
    assert "Pip's open wishes: a kite to fly over the hill" in prompt
    assert "Event kinds you can listen for: " + ", ".join(sorted(__import__("app.public_view", fromlist=["x"]).EVENT_FIELDS)) in prompt


def test_the_pieces(tmp_path):
    s, st, gm, agent = world(tmp_path)
    assert B.name_of("Market Bell!") == "market-bell" and B.name_of("9 lives") == "rule-9-lives" and B.name_of("") == "thing"
    assert B.name_of("ab") == "ab-rule"
    man = B.manifest("def on_event(ctx):\n    pass\ndef on_time(ctx):\n    pass\n", "x-rule", ["world_changed", 3])
    assert man == {"name": "x-rule", "kind": "rule", "api": 2, "scope": "world", "hooks": ["on_event", "on_time"], "reads": list(B.RULE_READS),
                   "proposes": list(B.RULE_PROPOSES), "events": ["world_changed"]}
    assert B.manifest("def on_time(ctx):\n    pass\n", "y", ["world_changed"])["events"] == []
    assert "subject" not in B.RULE_READS and "places" in B.RULE_READS
    own = tmp_path / "bible.md"
    own.write_text("  A world of glass.  \n")
    s.world_bible_path = str(own)
    assert B.bible(s) == "A world of glass."
    s.world_bible_path = str(tmp_path / "missing.md")
    assert B.bible(s).startswith("This is a small, slow world")
    p = live(st, rule(kind="thing", name="bell-by-agent", subject="Bell"), "x", author="agent")
    w = live(st, rule(name="bells"), "x")
    st.update_module(w["id"], reason="Bells.", note="nice")
    st.update_module(p["id"], note="hidden from the builder")
    assert B.catalogue(st) == "- bell-by-agent (thing, for Bell; by Pip; live): \n- bells (rule; by you; live): Bells. The owner said: nice"


def test_rules_can_read_the_places(tmp_path):
    s, st, gm, agent = world(tmp_path)
    m = live(st, rule(reads=["places"]), "x")
    places = M.context(st, s, m, NOW)["places"]
    assert next(p for p in places if p["key"] == "workshop")["kind"] == "home"
    assert all(set(p) == {"key", "label", "kind", "trades", "stalls", "hours", "goods"} for p in places)


@pytest.mark.asyncio
async def test_the_nightly_reflection_gives_the_builder_its_turn(tmp_path, monkeypatch):
    s, st, gm, agent = world(tmp_path)
    seen = []

    async def fake_night(state, settings, gm_, runner, now=None, agents=None):
        seen.append((state is st, runner is agent.runner and agents == [(agent.identity, st)]))
    monkeypatch.setattr(B, "night", fake_night)
    from app import memory as mem

    async def no_reflection(*a, **k):
        return None
    monkeypatch.setattr(mem, "reflect", no_reflection)
    await agent.reflect()
    assert seen == [(True, True)]

    async def broken(*a, **k):
        raise RuntimeError("boom")
    monkeypatch.setattr(B, "night", broken)
    await agent.reflect()
    assert st.events(1)[0]["data"]["error"] == "builder: RuntimeError: boom"


def test_the_builder_is_told_the_real_anchors_and_keys():
    text = B.api()
    assert "ANCHORS" not in text and "EVENT_KINDS" not in text and "CONDITIONS" not in text and "high-tide, low-tide" in text
    assert "  home/neighbor/library/wild/yard/shop/market/sight: ground tagged outside (once its layout is built)" in text   # no world: nothing built
    assert 'Pip\'s own home is "workshop"' in text


@pytest.mark.asyncio
async def test_a_trial_catches_a_picture_that_only_appears_later_in_the_day(tmp_path):
    s, st, gm, agent = world(tmp_path)
    src = ('def on_install(ctx):\n    return {"schedule": ctx["now"] + 3600}\n'
           'def on_time(ctx):\n    out = {"schedule": ctx["now"] + 3600}\n'
           '    if ctx["now"] >= ctx["state"].get("t", ctx["now"]) and ctx["time"]["hour"] == 17:\n'
           '        out["show"] = [{"id": "lamp", "sprite": {"rows": ["kkkk"] * 4, "palette": {"k": "#fc3"}}, "at": {"type": "wall", "place": "home", "tags": ["window"]}}]\n'
           '    return out\n')
    await shipped_layouts(st, s, "home")
    r = await M.propose(st, s, agent.runner, "world", B.manifest(src, "dusk-lamp", []), src, now=NOW)
    assert r["report"]["unplaced"] == ["lamp: no wall tagged window anchor here"] and r["report"]["clean"] is False
    good = src.replace('"tags": ["window"]', '"tags": ["back"]')
    r = await M.propose(st, s, agent.runner, "world", B.manifest(good, "dusk-lamp-2", []), good, now=NOW)
    assert r["report"]["placed"] == ["lamp: back-wall-by-window at workshop"] and r["report"]["clean"]


# --- word for word -----------------------------------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_what_lately_holds_exactly(tmp_path, monkeypatch):
    s, st, gm, agent = world(tmp_path)
    now = time.time()
    for i in range(10):
        st.add_memory(f"wish {i}", "wishlist", "thing")
    st.set_memory_status(next(m["id"] for m in st.memories("wishlist", limit=20) if m["text"] == "wish 0"), "done")
    old = st.log("world_changed", effect="e", text="ancient peas")
    st.db.execute("UPDATE events SET ts = ? WHERE id = ?", (now - 2 * 86400 - 5, old))
    st.db.commit()
    for kind, data in (("tick", {"step": 1, "text": "t"}), ("emotion", {"emotion": "joy", "value": 1, "cause": "c"}),
                       ("module", {"name": "m", "text": "a rule spoke"}), ("owner_notice", {"text": "x"}), ("say", {"text": "private"}),
                       ("world_changed", {"effect": "e", "text": "beans"}), ("arrived", {"place": "woods", "label": "the woods", "first_time": False}),
                       ("happening", {"id": 1, "title": "A gull", "text": "A gull steals a crust."}),
                       ("reflection", {"summary": "A good day."}), ("neighbor", {"name": "Oriel", "about": "x"}),
                       ("made_work", {"id": 1, "what": "drawing", "title": "Sun", "caption": ""}), ("night_pass", {"decisions": 1})):
        st.log(kind, **data)
    monkeypatch.setattr(__import__("app.worldmap", fromlist=["x"]), "snapshot",
                        lambda *a: {"places": [{"key": "a", "label": "Saltholm", "heard_only": True}, {"key": "b", "label": "Brygdon", "heard_only": False},
                                               {"key": "c", "label": "the Tor", "heard_only": True}]})
    text = B.lately(st, s, now)
    lines = text.split("\n")
    assert lines[0] == "Lately:" and "ancient peas" not in text and "private" not in text and "a rule spoke" not in text
    assert [l.split(" ", 3)[3] for l in lines[1:8]] == ["world_changed: beans", "arrived: the woods", "happening: A gull steals a crust.",
                                                        "reflection: A good day.", "neighbor: Oriel", "made_work: Sun", "night_pass: "]
    beans = next(e for e in st.events(30) if e["kind"] == "world_changed" and e["data"]["text"] == "beans")
    assert lines[1].startswith(f"- {datetime.fromtimestamp(beans['ts']).strftime('%a %H:%M')} ")       # the event's own minute and lines[-2] == "Pip's open wishes: " + "; ".join(f"wish {i}" for i in range(2, 10))
    assert lines[-1] == "Places Pip has only heard of: Saltholm, the Tor"
    st.log("world_changed", effect="e", text="x" * 300)
    assert B.lately(st, s, now).split("\n")[8].endswith("world_changed: " + "x" * 140)
    monkeypatch.setattr(B, "RECENT_EVENTS", 2)
    assert [l.split(": ", 1)[0].split(" ")[-1] for l in B.lately(st, s, now).split("\n")[1:3]] == ["night_pass", "world_changed"]


def test_lately_when_nothing_happened(tmp_path, monkeypatch):
    s, st, gm, agent = world(tmp_path)
    for e in st.events(100):
        st.db.execute("DELETE FROM events WHERE id = ?", (e["id"],))
    st.db.commit()
    monkeypatch.setattr(__import__("app.worldmap", fromlist=["x"]), "snapshot", lambda *a: {"places": []})
    assert B.lately(st, s, NOW) == "Lately:\n- (quiet)\nPip's open wishes: none\nPlaces Pip has only heard of: none"


@pytest.mark.asyncio
async def test_the_builders_three_questions_word_for_word(tmp_path, monkeypatch):
    s, st, gm, agent = world(tmp_path)
    asked = []
    answers = [{"action": "propose", "name": "dusk", "reason": "Dusk.", "code": BROKEN, "events": []}, {"fits": True, "why": "ok"}, {"code": BELL}]

    async def ask(task, properties, required, purpose, system=None, max_tokens=None):
        asked.append((task, properties, required, purpose, system, max_tokens))
        return answers.pop(0)
    monkeypatch.setattr(agent.gm, "ask", ask)
    monkeypatch.setattr(B, "lately", lambda *a: "LATELY")
    r = await B.night(st, s, agent.gm, agent.runner, NOW)
    draft, fits, fix = asked
    me = [(W.active().agent, st)]
    assert draft == (f"What this world is:\n{B.bible(s)}\n\nModules that already exist:\n(none yet)\n\nLATELY\n\n"
                     f"What they keep coming back to:\n{B.minds(me, NOW)}\n\n{B.produce(st, s)}\n\n{B.gap_lines([])}\n\nHow a module works:\n{B.api(st)}\n\n"
                     "You may add one small rule module tonight (or, rarely, a new place), revise one of yours (by its name), or add nothing. Fill a real gap: something the "
                     "world is missing that fits it, answering to what has been happening; not a copy of what exists. Look hardest at what someone has "
                     "wanted for days that nothing in the world can give (see what can be had, above), and at what someone keeps coming back to that the "
                     "world never answers: that is a gap worth filling, within what this world is. A thing listed as wanted and not to be had is such "
                     "a gap, found for you: unless it has no place in this world, answer the one wanted longest (a new place where it turns up, its "
                     "`items` naming it as the plan does, is the usual answer; a rule can't hand anyone a thing), and if you answer none of them say "
                     "why in your reason. When there is no such gap, nothing is a fine answer. "
                     "Report action, reason, and for propose or revise the name and the code.", B.DRAFT, ["action", "reason"], "builder", B.SYSTEM, 4000)
    assert fits == (f"What this world is:\n{B.bible(s)}\n\nModules that already exist:\n(none yet)\n\nProposed: dusk: Dusk.\n\nCode:\n{BROKEN}\n\n"
                    "Does this fit the world as described, add something the existing modules don't, and stay quiet enough (rarely speaking to Pip)? "
                    "Report fits (true or false) and why, in one sentence.", {"fits": {"type": "boolean"}, "why": {"type": "string"}}, ["fits", "why"],
                    "builder check", B.SYSTEM, None)
    assert fix == (f"How a module works:\n{B.api(st)}\n\nYour module dusk (Dusk.):\n{BROKEN}\n\nIt didn't work: {M.trial_text(st.module(1)['report'])}\n"
                   "Fix it. Report the whole corrected code.", {"code": {"type": "string"}}, ["code"], "builder fix", B.SYSTEM, 4000)
    assert set(B.DRAFT) == {"action", "module", "label", "place_kind", "description", "distance", "items", "setting", "opens", "closes",
                            "name", "revises", "reason", "events", "code"} and B.DRAFT["action"]["enum"] == ["propose", "revise", "nothing"]
    assert st.module(r["module"])["created_at"] == NOW and st.module(r["module"])["replaces"] == 1


@pytest.mark.asyncio
async def test_the_nights_edges(tmp_path):
    s, st, gm, agent = world(tmp_path)
    gm.queue(report(action="propose", reason="r" * 400))                                          # no code: nothing
    assert await night(st, s, agent) == {"outcome": "nothing", "why": "r" * 300}
    gm.queue(report(action="nothing", reason="", code=BELL))
    assert await night(st, s, agent, NOW + 86400) == {"outcome": "nothing", "why": ""}
    for i, status in enumerate(("proposed", "waiting", "live", "disabled")):
        m = live(st, rule(name=f"bell-{i}"), BELL)
        st.update_module(m["id"], status=status)
        gm.queue(draft(name=f"bell {i}"))
        assert (await night(st, s, agent, NOW + (2 + i) * 86400))["why"] == "a module with that name already exists"
    for i, status in enumerate(("rejected", "replaced")):
        m = live(st, rule(name=f"chime-{i}"), BELL)
        st.update_module(m["id"], status=status)
        gm.queue(draft(name=f"chime {i}", reason="x" * 600), FITS)
        r = await night(st, s, agent, NOW + (10 + i) * 86400)
        assert r["outcome"] == "proposed" and len(st.module(r["module"])["reason"]) == 500
    gm.queue(draft(name="ears", code='def on_event(ctx):\n    return {"event": "heard"}\n', events=["world_changed"]), FITS)
    r = await night(st, s, agent, NOW + 20 * 86400)
    assert st.module(r["module"])["manifest"]["events"] == ["world_changed"]
    gm.queue(draft(), report(fits=False, why="w" * 400))
    assert len((await night(st, s, agent, NOW + 21 * 86400))["why"]) == 300


@pytest.mark.asyncio
async def test_revising_finds_its_own_by_name_and_fixes_the_new_version(tmp_path):
    s, st, gm, agent = world(tmp_path)
    old = live(st, rule(name="tide"), BELL)
    st.update_module(old["id"], status="replaced")
    newer = live(st, rule(name="tide"), BELL)
    gm.queue(report(action="revise", name="tide", reason="Better.", code=BROKEN), FITS, report(code=BELL))
    r = await night(st, s, agent)
    first = st.module(r["module"])["replaces"]
    assert st.module(first)["replaces"] == newer["id"] and st.module(r["module"])["source"] == BELL and r["revised"]


def test_names_and_catalogue_edges(tmp_path):
    s, st, gm, agent = world(tmp_path)
    assert B.name_of("abc") == "abc" and B.name_of("a1") == "a1-rule" and B.name_of("a1b") == "a1b" and B.name_of("x" * 60) == "x" * 28
    assert B.name_of("ab" + "c" * 40) == "ab" + "c" * 26
    m = live(st, rule(name="gone"), "x")
    st.update_module(m["id"], status="replaced")
    assert B.catalogue(st) == "(none yet)"


@pytest.mark.asyncio
async def test_more_of_the_nights_edges(tmp_path, monkeypatch):
    s, st, gm, agent = world(tmp_path, [draft(), FITS])
    await night(st, s, agent)
    assert len(gm.calls) == 2                                                                   # a clean trial needs no fix
    gm.queue(report(action="revise", name="no-such", reason="x", code=BELL))
    assert await night(st, s, agent, NOW + 86400) == {"outcome": "failed", "why": "there is no module of yours called 'no-such' to revise"}
    gm.queue(draft(name="bad", code="import os"), FITS, report(code="import sys"))
    r = await night(st, s, agent, NOW + 2 * 86400)
    assert r == {"outcome": "failed", "name": "bad", "why": "line 1: `import sys` isn't allowed; you may import " + ", ".join(M.sandbox.IMPORTS)}
    old = live(st, rule(name="tide"), BELL)
    gm.queue(report(action="revise", revises="tide", reason="Better.", code="import os"), FITS, report(code=BELL))
    r = await night(st, s, agent, NOW + 3 * 86400)
    assert st.module(r["module"])["replaces"] == old["id"] and st.module(r["module"])["version"] == 2


def test_lately_edges(tmp_path, monkeypatch):
    s, st, gm, agent = world(tmp_path)
    monkeypatch.setattr(__import__("app.worldmap", fromlist=["x"]), "snapshot", lambda *a: {"places": []})
    for i in range(9):
        st.add_memory(f"wish {i}", "wishlist", "thing")
    st.set_memory_status(next(m["id"] for m in st.memories("wishlist", limit=20) if m["text"] == "wish 8"), "done")
    st.add_memory("a diary line", "diary")
    e = st.log("world_changed", effect="e", text="right on the edge")
    st.db.execute("UPDATE events SET ts = ? WHERE id = ?", (NOW - 2 * 86400, e))
    st.db.commit()
    text = B.lately(st, s, NOW)
    assert "right on the edge" in text and "a diary line" not in text and "wish 8" not in text
    wishes = text.split("Pip's open wishes: ")[1].split("\n")[0].split("; ")
    assert [w.split(" (open ")[0] for w in wishes] == [f"wish {i}" for i in range(8)] and all(w.endswith(" days)") for w in wishes)   # and how long


# --- what is wanted and can't be had (the roadmap's "is the builder proposing yet?") ------------------------------------------------
def wanting(st, *plans, name="crafting"):
    m = M.live_named(st, name) or live(st, rule(name=name), "x")
    st.update_module(m["id"], facts={"plans": list(plans)})


def a_find():
    from app import finds
    return next(e[0] for table in finds.loot().values() for e in table)


def test_a_plan_says_what_it_needs(tmp_path):
    s, st, gm, agent = world(tmp_path)
    wanting(st, {"id": 1, "name": "Hoist", "status": "active", "needs": {"chain": 2, " Rope ": 1, "none": 0, "odd": "x", "yes": True, "x" * 61: 1, " ": 1}},
            {"id": 2, "name": "Kite", "status": "active", "needs": ["chain"]}, {"id": 3, "name": "Vane", "status": "active"})
    assert [p["needs"] for p in M.plans(st)] == [{"chain": 2, "Rope": 1}, {}, {}]


def test_a_gap_is_a_thing_a_plan_needs_that_nothing_yields_and_isnt_in_hand(tmp_path):
    s, st, gm, agent = world(tmp_path)
    me = [(W.active().agent, st)]
    assert B.gaps(st, s, me, NOW) == []
    found = a_find()
    st.add_item("brass rod", 1, "material")
    st.add_item("tin sheet", 3, "material")
    wanting(st, {"id": 1, "name": "Hoist", "status": "active", "needs": {"chain": 2, found.upper(): 9, "brass rod": 2, "Tin Sheet": 3}},
            {"id": 2, "name": "Winch", "status": "paused", "needs": {"Chain": 1}},
            {"id": 3, "name": "Old", "status": "done", "needs": {"glass eye": 1}})
    assert B.gaps(st, s, me, NOW) == [
        {"thing": "brass rod", "nights": 1, "wanted": [{"who": "Pip", "plan": "Hoist", "qty": 2, "has": 1}]},
        {"thing": "chain", "nights": 1, "wanted": [{"who": "Pip", "plan": "Hoist", "qty": 2, "has": 0}, {"who": "Pip", "plan": "Winch", "qty": 1, "has": 0}]}]


def test_a_gap_counts_its_nights_and_starts_again_once_filled(tmp_path):
    s, st, gm, agent = world(tmp_path)
    me = [(W.active().agent, st)]
    wanting(st, {"id": 1, "name": "Hoist", "status": "active", "needs": {"chain": 2}})
    assert B.gaps(st, s, me, NOW)[0]["nights"] == 1
    assert B.gaps(st, s, me, NOW + 60)[0]["nights"] == 1                    # the same night
    assert B.gaps(st, s, me, NOW + 3 * 86400)[0]["nights"] == 4
    st.add_item("chain", 2, "material")
    assert B.gaps(st, s, me, NOW + 4 * 86400) == []
    st.take_item(st.find_item("chain")[0]["id"], 2)
    assert B.gaps(st, s, me, NOW + 9 * 86400)[0]["nights"] == 1


def test_gaps_read_as_who_wants_what_for_what(tmp_path):
    assert B.gap_lines([]) == "Wanted and not to be had: nothing (every thing a plan needs turns up or is sold somewhere, or is in hand)."
    assert B.gap_lines([{"thing": "chain", "nights": 4, "wanted": [{"who": "Ivo", "plan": "Hoist", "qty": 2, "has": 0},
                                                                    {"who": "Wren", "plan": "Winch", "qty": 3, "has": 1}]},
                        {"thing": "glass eye", "nights": 1, "wanted": [{"who": "Wren", "plan": "Doll", "qty": 1, "has": 0}]}]) == (
        "Wanted and not to be had (a plan needs it, and nothing in this world yields or sells it):\n"
        "- chain: Ivo needs 2 for Hoist; Wren needs 3 (has 1) for Winch. Wanted for 4 nights now.\n"
        "- glass eye: Wren needs 1 for Doll. Wanted since tonight.")


@pytest.mark.asyncio
async def test_the_builder_is_shown_the_gaps_and_its_night_records_them(tmp_path):
    s, st, gm, agent = world(tmp_path, [report(action="nothing", reason="quiet")])
    wanting(st, {"id": 1, "name": "Hoist", "status": "active", "needs": {"chain": 2}})
    r = await night(st, s, agent)
    prompt = gm.calls[0]["messages"][0]["content"]
    assert "\n\nWanted and not to be had (a plan needs it, and nothing in this world yields or sells it):\n- chain: Pip needs 2 for Hoist. Wanted since tonight.\n\n" in prompt
    assert r == {"outcome": "nothing", "why": "quiet", "gaps": ["chain"]}
    assert st.events_of(["builder"], 1)[0]["data"] == {"outcome": "nothing", "why": "quiet", "gaps": ["chain"]}


@pytest.mark.asyncio
async def test_a_night_with_no_gaps_records_none(tmp_path):
    s, st, gm, agent = world(tmp_path, [report(action="nothing", reason="quiet")])
    assert await night(st, s, agent) == {"outcome": "nothing", "why": "quiet"}


def test_in_another_world_a_gap_is_what_that_world_cant_yield(tmp_path):
    from app.config import Settings
    s, st, gm, agent = world(tmp_path, world_pack="worlds/ashfall")
    try:
        found = a_find()
        wanting(st, {"id": 1, "name": "Hoist", "status": "active", "needs": {"chain": 2, found: 50}})
        (gap,) = B.gaps(st, s, [(W.active().agent, st)], NOW)
        assert gap["thing"] == "chain" and gap["wanted"] == [{"who": W.active().agent.name, "plan": "Hoist", "qty": 2, "has": 0}]
        assert W.active().agent.name != "Pip"
    finally:
        W.set_active(W.load(Settings()))


# --- who and what is looked for and never found (2026-12-27: Ashfall's healer, spoken of for a month and walked to 34 times) ------------------------
def tried(st, tool, name, ts, result=None):
    said = {"go_to": f"error: you don't know a place called {name!r} (you know: home)", "say": f"no one called {name} is here to hear you"}[tool]
    at_time(st, st.log("tool", tool=tool, args={"place" if tool == "go_to" else "to": name}, result=result or said), ts)


def at_time(st, event_id, ts):
    st.db.execute("UPDATE events SET ts = ? WHERE id = ?", (ts, event_id))
    st.db.commit()


async def test_a_name_walked_to_and_spoken_to_in_vain_is_sought(tmp_path):
    from app.llm.base import ToolCall
    from app.tools import REGISTRY
    s, st, gm, agent = world(tmp_path)
    agent.tools = {n: REGISTRY[n] for n in ("say", "go_to")}
    me = [(W.active().agent, st)]
    assert B.sought(st, s, me, NOW) == []
    now = time.time()
    for text in ("Halde?", "Are you there?"):
        await agent._run_tool(ToolCall(id="1", name="say", arguments={"to": "Halde", "text": text}), 0)
    await agent._run_tool(ToolCall(id="1", name="go_to", arguments={"place": "Halde's green door"}), 0)
    assert B.sought(st, s, me, now + 60) == [{"name": "Halde", "times": 3, "days": 1, "who": {"Pip": 3}}]       # as the engine's own tools refuse them
    st.add_character("Halde", "healer", None, "x", 60, 0)
    assert B.sought(st, s, me, now + 60) == []                                                       # in the world now


def test_what_counts_as_sought_at_its_edges(tmp_path):
    s, st, gm, agent = world(tmp_path)
    me = [(W.active().agent, st)]
    tried(st, "go_to", "Ilse", NOW - 60)
    tried(st, "go_to", "ilse", NOW - 86400)
    assert B.sought(st, s, me, NOW) == []                                                                     # twice is a slip, not a search
    tried(st, "say", "Ilse", NOW - 2 * 86400)
    tried(st, "go_to", "Pell", NOW - 15 * 86400)                                                              # too long ago
    for ts in (NOW - 10, NOW - 20, NOW - 30):
        tried(st, "go_to", "Pell", ts, result="you set off for Pell")                                         # reached
        tried(st, "go_to", "the", ts)                                                                         # no name at all
        tried(st, "say", W.active().agent.name, ts)
    at_time(st, st.log("tool", tool="go_to", result="error: you don't know a place called 'x'"), NOW - 5)
    assert B.sought(st, s, me, NOW) == [{"name": "Ilse", "times": 3, "days": 3, "who": {"Pip": 3}}]
    at_time(st, st.log("tool", tool="rest", args={}, result="you rest"), NOW - 5)                              # any other tool is no search
    st.add_character("Marigold Thistlewick", "neighbor", None, "x", 60, 0)
    for ts in (NOW - 10, NOW - 20, NOW - 30):
        tried(st, "say", "Marigold", ts)                                                                      # in the world, by first name
        tried(st, "say", "Marigold Thistlewick", ts)                                                          # or in full
    assert B.sought(st, s, me, NOW) == [{"name": "Ilse", "times": 3, "days": 3, "who": {"Pip": 3}}]
    for i in range(12):
        for k in range(3 + i):
            tried(st, "go_to", f"Zed{chr(97 + i)}", NOW - 60)
    got = B.sought(st, s, me, NOW)
    assert len(got) == B.SOUGHT_SHOWN and got[0]["times"] == 14 and [g["times"] for g in got] == sorted((g["times"] for g in got), reverse=True)


def test_a_search_counts_for_two_weeks_and_a_long_name_is_cut(tmp_path):
    s, st, gm, agent = world(tmp_path)
    me, since = [(W.active().agent, st)], NOW - B.SOUGHT_DAYS * 86400
    for k in range(B.SOUGHT_TIMES):
        tried(st, "go_to", "Corwick" + "k" * 40, since)
        tried(st, "go_to", "Pell", since - 0.5)
    assert [g["name"] for g in B.sought(st, s, me, NOW)] == ["Corwick" + "k" * 33]


def test_what_is_sought_reads_as_who_tried_and_how_often():
    assert B.sought_lines([]) == ""
    assert B.sought_lines([{"name": "Halde", "times": 34, "days": 5, "who": {"Marta": 24, "Tobin": 10}}, {"name": "Ilse", "times": 3, "days": 1, "who": {"Ivo": 3}}]) == (
        "Looked for and never found (someone walked to them or spoke to them, and no one and nowhere in this world answers to the name):\n"
        "- Halde: 34 tries on 5 days (Marta 24, Tobin 10)\n- Ilse: 3 tries on 1 day (Ivo 3)")


@pytest.mark.asyncio
async def test_the_builder_may_bring_someone_everyone_looks_for(tmp_path):
    code = ('def on_install(ctx):\n    if any(p["name"] == "Halde" for p in ctx["people"]):\n        return {}\n'
            '    return {"character": {"name": "Halde", "kind": "healer", "persona": "A healer.", "about": "heals"}}\n')
    s, st, gm, agent = world(tmp_path, [draft(name="halde", reason="Everyone looks for her.", code=code), FITS])
    for i in range(3):
        tried(st, "go_to", "Halde", NOW - i)
    r = await night(st, s, agent)
    prompt = gm.calls[0]["messages"][0]["content"]
    assert "- Halde: 3 tries on 1 day (Pip 3)" in prompt and "may be brought into the world" in prompt
    assert (r["outcome"], r["status"], r["clean"], r["sought"]) == ("proposed", "waiting", True, ["Halde"])
    assert not st.find_character("Halde")                                                                     # the owner decides
    await M.approve(st, s, agent.runner, r["module"], now=NOW)
    assert st.find_character("Halde")["kind"] == "healer"
    assert '"character"' in B.api(st)
