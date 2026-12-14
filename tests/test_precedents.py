"""Precedents (docs/DESIGN-precedents.md): what the agent tried, in what situation, and how it went, kept from a module's events and
brought back when a module says the agent is facing the like again. No model calls."""
import json
import time

import pytest

from app import modules as M
from app import places
from app import precedents as P
from app.config import Settings
from app.state import State
from tests.test_modules import live, rule

DAY = 86400.0
NOW = time.time()


def state(tmp_path, **kw):
    kw.setdefault("precedents", "on")
    return State(Settings(db_path=str(tmp_path / "t.db"), persona_path="/nonexistent", **kw))


def cane(**kw):
    return {"situation": "bending the cane for the kite frame", "approach": "soaked the cane overnight first", "outcome": "good",
            "subject": "kites", **kw}


def kept(st, p=None, age_days=12.0, source="module:crafting", event=None, **kw):
    return P.record(st, source, {**cane(), **(p or {}), **kw}, event, NOW - age_days * DAY)


def facing(st, *entries, name="crafting"):
    m = M.live_named(st, name) or live(st, rule(name=name), "x")
    st.update_module(m["id"], facts={"facing": list(entries)})


# --- what a precedent is --------------------------------------------------------------------------------------------------------------
def test_a_precedent_is_checked_and_trimmed():
    assert P.check({"situation": "  the  frame twists ", "approach": " soak it ", "outcome": "bad", "lesson": " anneal first ", "subject": " Kites "}) == \
        {"situation": "the frame twists", "approach": "soak it", "outcome": "bad", "lesson": "anneal first", "subject": "kites"}
    assert P.check({"situation": "s", "approach": "a", "outcome": "mixed"}) == \
        {"situation": "s", "approach": "a", "outcome": "mixed", "lesson": "", "subject": ""}


@pytest.mark.parametrize("bad,why", [
    ("x", "`precedent` is {situation, approach, outcome, lesson?, subject?}"),
    ({"situation": "s", "approach": "a", "outcome": "good", "extra": 1}, "`precedent` is {situation, approach, outcome, lesson?, subject?}"),
    ({"situation": "s", "outcome": "good"}, "`precedent.approach` is what was tried, in words (at most 200 characters)"),
    ({"situation": "s", "approach": "  ", "outcome": "good"}, "`precedent.approach` is what was tried, in words (at most 200 characters)"),
    ({"situation": "", "approach": "a", "outcome": "good"}, "`precedent.situation` is what was faced, in words (at most 200 characters)"),
    ({"situation": "s" * 201, "approach": "a", "outcome": "good"}, "`precedent.situation` is what was faced, in words (at most 200 characters)"),
    ({"situation": "s", "approach": "a" * 201, "outcome": "good"}, "`precedent.approach` is what was tried, in words (at most 200 characters)"),
    ({"situation": "s", "approach": "a", "outcome": "fine"}, "`precedent.outcome` is one of: good, mixed, bad"),
    ({"situation": "s", "approach": "a", "outcome": "good", "lesson": 5}, "`precedent.lesson` is what was learned, in words (at most 200 characters)"),
    ({"situation": "s", "approach": "a", "outcome": "good", "lesson": "l" * 201}, "`precedent.lesson` is what was learned, in words (at most 200 characters)"),
    ({"situation": "s", "approach": "a", "outcome": "good", "subject": "s" * 41}, "`precedent.subject` is a word or two for what it is about (at most 40 characters)"),
    ({"situation": "s", "approach": "a", "outcome": "good", "subject": 7}, "`precedent.subject` is a word or two for what it is about (at most 40 characters)")])
def test_a_precedent_that_does_not_fit_says_why(bad, why):
    with pytest.raises(ValueError) as e:
        P.check(bad)
    assert str(e.value) == why


def test_the_limits_are_inclusive():
    ok = P.check({"situation": "s" * 200, "approach": "a" * 200, "outcome": "good", "lesson": "l" * 200, "subject": "s" * 40})
    assert len(ok["situation"]) == 200 and len(ok["subject"]) == 40


def test_a_precedent_is_kept_with_its_context_and_its_event(tmp_path):
    st = state(tmp_path)
    st.update_agent(location="the woods")
    pid = P.record(st, "module:crafting", cane(lesson="wet cane bends"), 41, NOW)
    p = st.precedents()[0]
    assert pid == p["id"] == 1
    assert (p["source"], p["situation"], p["approach"], p["outcome"], p["lesson"], p["subject"], p["event"]) == \
        ("module:crafting", "bending the cane for the kite frame", "soaked the cane overnight first", "good", "wet cane bends", "kites", 41)
    assert (p["ts"], p["place"], p["people"], p["uses"], p["shown_at"]) == (NOW, "the woods", [], [NOW], 0)
    assert st.precedent(1) == p and st.precedent(2) is None


def test_precedents_come_newest_first_and_a_limit_is_kept(tmp_path):
    st = state(tmp_path)
    a, b, c = kept(st, age_days=3), kept(st, age_days=1), kept(st, age_days=2)
    assert [p["id"] for p in st.precedents()] == [b, c, a]
    assert [p["id"] for p in st.precedents(limit=2)] == [b, c]


def test_only_so_many_are_kept_a_day_and_an_event_makes_one(tmp_path):
    st = state(tmp_path, precedents_per_day=2)
    assert P.record(st, "module:crafting", cane(), 1, NOW) == 1
    assert P.record(st, "module:crafting", cane(), 1, NOW) is None            # the same event again
    assert P.record(st, "module:crafting", cane(), 2, NOW) == 2
    assert P.record(st, "module:crafting", cane(), 3, NOW) is None            # the day's cap
    assert P.record(st, "module:crafting", cane(), 4, NOW - 2 * DAY) == 3     # another day's are another day's
    assert P.record(st, "module:crafting", cane(), None, NOW - 3 * DAY) == 4 and P.record(st, "module:crafting", cane(), None, NOW - 3 * DAY) == 5
    assert st.s.precedents_per_day == 2 and Settings().precedents_per_day == 12


def test_off_keeps_nothing(tmp_path):
    st = state(tmp_path, precedents="off")
    assert P.record(st, "module:crafting", cane(), 1, NOW) is None and st.precedents() == []


# --- what the agent is facing ---------------------------------------------------------------------------------------------------------
def test_modules_say_what_the_agent_is_facing(tmp_path):
    st = state(tmp_path)
    facing(st, {"situation": " bending  the cane ", "subject": "Kites", "plan": 3, "hard": True}, {"situation": "second"},
           {"situation": "a third is one too many"}, name="crafting")
    facing(st, "junk", {"situation": ""}, {"subject": "none"}, {"situation": "x" * 201}, {"situation": "at the ruins", "subject": 5, "hard": "yes"},
           name="gathering")
    assert M.facing(st) == [{"module": "crafting", "situation": "bending the cane", "subject": "kites", "hard": True},
                            {"module": "crafting", "situation": "second", "subject": "", "hard": False},
                            {"module": "gathering", "situation": "at the ruins", "subject": "", "hard": False}]


def test_facing_that_is_not_a_list_is_nothing(tmp_path):
    st = state(tmp_path)
    m = live(st, rule(name="crafting"), "x")
    st.update_module(m["id"], facts={"facing": {"situation": "s"}})
    assert M.facing(st) == []


# --- what comes back --------------------------------------------------------------------------------------------------------------------
FACE = {"module": "crafting", "situation": "bending the cane for the weathervane frame", "subject": "kites", "hard": False}


def test_a_like_situation_brings_its_precedent_back(tmp_path):
    st = state(tmp_path)
    pid = kept(st)
    won = P.choose(st, st.s, FACE, NOW)
    assert [w["id"] for w in won] == [pid] and won[0]["score"] == 1.5       # three shared words, and the same subject


@pytest.mark.parametrize("situation,subject,shown", [
    ("bending the cane frame", "", True),                       # three shared words need no subject
    ("bending the cane", "", False),                            # two don't clear the bar alone
    ("bending the cane", "kites", True),                        # with the same subject they do
    ("bending the cane", "KITES", True),
    ("bending some wire", "kites", False),                      # one shared word and the subject: not enough
    ("gluing the tail", "kites", False),                        # the subject alone never is
    ("bending the cane", "clocks", False)])
def test_the_bar_is_absolute(tmp_path, situation, subject, shown):
    st = state(tmp_path)
    kept(st)
    assert bool(P.choose(st, st.s, {**FACE, "situation": situation, "subject": subject}, NOW)) is shown


def test_the_approach_is_not_what_makes_a_situation_alike(tmp_path):
    st = state(tmp_path)
    kept(st, situation="fitting the escapement", approach="bending the cane frame carefully")
    assert P.choose(st, st.s, {**FACE, "subject": ""}, NOW) == []


def test_being_somewhere_or_with_someone_again_counts_a_little(tmp_path):
    st = state(tmp_path)
    st.update_agent(location="the ruins")
    kept(st, situation="searching the cellar", subject="")
    face = {"module": "gathering", "situation": "searching another cellar", "subject": "", "hard": False}
    assert P.choose(st, st.s, face, NOW)[0]["score"] == pytest.approx(2 / 3 + 0.5, abs=0.01)     # two words, and the same place
    st.update_agent(location="the gate")
    assert P.choose(st, st.s, face, NOW) == []
    st.update_agent(location=places.home_key())
    kept(st, situation="mending the pump", subject="", age_days=3)
    assert P.choose(st, st.s, {**face, "situation": "mending a pump"}, NOW) == []      # being at home again is no likeness


def test_what_just_happened_is_still_in_view(tmp_path):
    st = state(tmp_path)
    kept(st, age_days=5.9 / 24)
    assert P.choose(st, st.s, FACE, NOW) == []
    kept(st, age_days=6.1 / 24)
    assert len(P.choose(st, st.s, FACE, NOW)) == 1


def test_an_unused_precedent_fades_and_a_used_one_does_not(tmp_path):
    st = state(tmp_path)
    old = kept(st, age_days=29)
    assert P.choose(st, st.s, FACE, NOW) == []
    assert len(P.choose(st, st.s, FACE, NOW - 2 * DAY)) == 1               # at 27 days it still came to mind
    st.use_precedents([old], NOW - DAY)
    assert [w["id"] for w in P.choose(st, st.s, FACE, NOW)] == [old]
    assert st.precedent(old)["uses"] == [NOW - 29 * DAY, NOW - DAY]


def test_one_that_went_well_and_one_that_went_badly_before_two_alike(tmp_path):
    st = state(tmp_path)
    good1 = kept(st, age_days=3)
    good2 = kept(st, age_days=2)
    bad = kept(st, age_days=20, outcome="bad", situation="bending the cane", approach="forced it dry")
    won = P.choose(st, st.s, FACE, NOW)
    assert [w["id"] for w in won] == [good2, bad]                          # the best, then the best that went otherwise
    assert good1 not in [w["id"] for w in won]
    st.s.precedents_shown = 3
    assert [w["id"] for w in P.choose(st, st.s, FACE, NOW)] == [good2, bad, good1]
    st.s.precedents_shown = 1
    assert [w["id"] for w in P.choose(st, st.s, FACE, NOW)] == [good2]


def test_among_equals_the_newer_comes_first(tmp_path):
    st = state(tmp_path)
    older, newer = kept(st, age_days=9), kept(st, age_days=4)
    assert [w["id"] for w in P.choose(st, st.s, FACE, NOW)] == [newer, older]


# --- how it reads -----------------------------------------------------------------------------------------------------------------------
def test_a_precedent_reads_as_what_was_faced_tried_and_how_it_went(tmp_path):
    st = state(tmp_path)
    a = st.precedent(kept(st))
    b = st.precedent(kept(st, outcome="bad", approach="forced it cold", lesson="anneal it first", subject="", age_days=8))
    c = st.precedent(kept(st, outcome="mixed", age_days=10))
    assert P.line(a, NOW) == "- 12 days ago (kites), bending the cane for the kite frame: you tried \"soaked the cane overnight first\", and it went well."
    assert P.line(b, NOW) == "- 8 days ago, bending the cane for the kite frame: you tried \"forced it cold\", and it went badly. You learned: anneal it first"
    assert P.line(c, NOW).endswith("and it went partly well.")


def test_the_turn_shows_them_under_a_heading_and_logs_it_once(tmp_path):
    st = state(tmp_path)
    pid = kept(st)
    facing(st, {"situation": "bending the cane for the weathervane frame", "subject": "kites"})
    lines = P.step(st, st.s, NOW)
    assert lines == ["You've been here before:", P.line(st.precedent(pid), NOW)]
    e = st.events_of(["precedents_shown"], 1)[0]
    assert e["data"] == {"shown": [{"id": pid, "score": 1.5}], "facing": ["bending the cane for the weathervane frame"]}
    assert st.precedent(pid)["shown_at"] == NOW
    assert P.step(st, st.s, NOW + 60) == lines                              # still facing it: still shown, and not logged again
    assert len(st.events_of(["precedents_shown"], 5)) == 1
    assert st.precedent(pid)["uses"] == [NOW - 12 * DAY]                    # being shown is not a use


def test_nothing_faced_or_nothing_alike_shows_nothing(tmp_path):
    st = state(tmp_path)
    kept(st)
    assert P.step(st, st.s, NOW) == []
    facing(st, {"situation": "gluing the tail"})
    assert P.step(st, st.s, NOW) == [] and st.events_of(["precedents_shown"], 1) == []


def test_log_mode_chooses_and_logs_but_shows_nothing_and_off_does_nothing(tmp_path):
    st = state(tmp_path, precedents="log")
    kept(st)
    facing(st, {"situation": "bending the cane frame"})
    assert P.step(st, st.s, NOW) == [] and len(st.events_of(["precedents_shown"], 5)) == 1
    st.s.precedents = "off"
    st.set_meta(precedents_last="")
    assert P.step(st, st.s, NOW) == [] and len(st.events_of(["precedents_shown"], 5)) == 1


def test_a_precedent_is_shown_once_even_when_two_things_faced_are_like_it(tmp_path):
    st = state(tmp_path)
    pid = kept(st)
    facing(st, {"situation": "bending the cane frame"}, {"situation": "the cane frame needs bending"})
    assert P.step(st, st.s, NOW) == ["You've been here before:", P.line(st.precedent(pid), NOW)]


def test_a_hard_spot_with_nothing_like_it_is_said_once(tmp_path):
    st = state(tmp_path)
    kept(st)
    facing(st, {"situation": "why does the pendulum hum?", "subject": "clocks", "hard": True}, {"situation": "gluing the tail"})
    assert P.step(st, st.s, NOW) == ["Nothing you've done before is like this: why does the pendulum hum?"]
    assert P.step(st, st.s, NOW + 60) == []
    assert json.loads(st.meta("precedents_novel")) == ["hum pendulum"]
    facing(st, {"situation": "Why does the PENDULUM hum", "hard": True})   # the same spot in other words: not said again
    assert P.step(st, st.s, NOW + 120) == []


def test_a_hard_spot_is_not_called_new_when_there_is_a_precedent_or_when_only_logging(tmp_path):
    st = state(tmp_path)
    kept(st)
    facing(st, {"situation": "bending the cane frame", "hard": True})
    assert P.step(st, st.s, NOW)[0] == "You've been here before:"
    st2 = State(Settings(db_path=str(tmp_path / "u.db"), persona_path="/nonexistent", precedents="log"))
    facing(st2, {"situation": "why does the pendulum hum?", "hard": True})
    assert P.step(st2, st2.s, NOW) == [] and not st2.meta("precedents_novel")


def test_only_the_last_fifty_new_spots_are_remembered(tmp_path):
    st = state(tmp_path)
    st.set_meta(precedents_novel=json.dumps([f"spot{i}" for i in range(50)]))
    facing(st, {"situation": "why does the pendulum hum?", "hard": True})
    P.step(st, st.s, NOW)
    seen = json.loads(st.meta("precedents_novel"))
    assert len(seen) == 50 and seen[-1] == "hum pendulum" and seen[0] == "spot1"


# --- taking one up --------------------------------------------------------------------------------------------------------------------
def test_acting_on_a_precedent_is_a_use(tmp_path):
    st = state(tmp_path)
    pid = kept(st)
    other = kept(st, outcome="bad", approach="forced it dry and cold", age_days=9)
    facing(st, {"situation": "bending the cane frame"})
    P.step(st, st.s, NOW)
    assert P.taken_up(st, NOW + 60) == []                                    # nothing done since
    st.log("tool", tool="work_on", args={"project": "weathervane", "approach": "I soaked the cane overnight"}, result="ok")
    assert P.taken_up(st, NOW + 120) == [pid]
    assert st.precedent(pid)["uses"] == [NOW - 12 * DAY, NOW + 120] and len(st.precedent(other)["uses"]) == 1
    assert P.taken_up(st, NOW + 180) == []                                   # counted once


def test_two_shared_words_are_not_taking_it_up(tmp_path):
    st = state(tmp_path)
    kept(st)
    facing(st, {"situation": "bending the cane frame"})
    P.step(st, st.s, NOW)
    st.log("tool", tool="work_on", args={"approach": "soaked the paper"}, result="ok")
    assert P.taken_up(st, NOW + 60) == []


# --- remembering on purpose -------------------------------------------------------------------------------------------------------------
def test_recall_finds_precedents_and_finding_is_a_use(tmp_path):
    st = state(tmp_path)
    pid = kept(st, lesson="wet cane bends")
    kept(st, situation="fitting the escapement", approach="filed before fitting", subject="clocks")
    assert P.recall(st, "how did bending the cane go", NOW) == ["What you tried before:", P.line(st.precedent(pid), NOW)]
    assert st.precedent(pid)["uses"][-1] == NOW
    assert P.recall(st, "kites", NOW) == ["What you tried before:", P.line(st.precedent(pid), NOW)]       # by its subject
    assert P.recall(st, "cane", NOW) == []                                 # one word that isn't a subject: not enough
    assert P.recall(st, "the weather yesterday", NOW) == []


def test_recall_finds_them_by_what_was_tried_or_learned_and_gives_three_at_most(tmp_path):
    st = state(tmp_path)
    ids = [kept(st, approach=f"soaked overnight way {i}", age_days=i + 1) for i in range(4)]
    got = P.recall(st, "soaked overnight", NOW)
    assert got[1:] == [P.line(st.precedent(i), NOW) for i in ids[:3]]
    one = kept(st, situation="s", approach="a", lesson="anneal brass first", subject="")
    assert P.recall(st, "anneal the brass", NOW)[1:] == [P.line(st.precedent(one), NOW)]


# --- settings ---------------------------------------------------------------------------------------------------------------------------
def test_precedent_settings(monkeypatch):
    assert (Settings().precedents, Settings().precedents_shown, Settings().precedents_per_day) == ("off", 2, 12)
    for k in ("PRECEDENTS", "PRECEDENTS_SHOWN", "PRECEDENTS_PER_DAY"):
        monkeypatch.delenv(k, raising=False)
    assert Settings.from_env().precedents == "on"
    monkeypatch.setenv("PRECEDENTS", "LOG")
    monkeypatch.setenv("PRECEDENTS_SHOWN", "3")
    monkeypatch.setenv("PRECEDENTS_PER_DAY", "5")
    s = Settings.from_env()
    assert (s.precedents, s.precedents_shown, s.precedents_per_day) == ("log", 3, 5)
    monkeypatch.setenv("PRECEDENTS", "sometimes")
    assert Settings.from_env().precedents == "on"


# --- from a module's event (the hook) ---------------------------------------------------------------------------------------------------
from tests.test_modules import modular  # noqa: E402
from tests.test_public_events import WORK, refused, worker  # noqa: E402

MNOW = 1_800_000_000.0


def test_an_events_read_may_carry_a_precedent():
    assert M._read({"precedent": cane()}) == {"precedent": {**cane(), "lesson": ""}}
    assert "precedent" not in M._read({"line": "x"}) and "precedent" not in M._read({"precedent": None})
    assert refused(M._read, {"precedent": {"situation": "s", "approach": "a", "outcome": "fine"}}) == \
        "`event.read.precedent`: `precedent.outcome` is one of: good, mixed, bad"
    assert refused(M._read, {"x": 1}) == "`event.read` is {line?, moment?, importance?, feel?, firsts?, goal?, tally?, counts?, public?, precedent?}"


async def test_a_modules_event_with_a_precedent_is_kept_as_one(tmp_path):
    s, st, agent = modular(tmp_path, precedents="on")
    m = worker(st)
    M.apply(st, m, M.plan(st, m, {"event": {"kind": "work", "data": WORK, "read": {"line": "Working on Kite.", "precedent": cane()}}}, MNOW, "on_tick"), MNOW)
    ev = next(e for e in st.events(10) if e["kind"] == "work")
    p = st.precedents()[0]
    assert (p["source"], p["event"], p["ts"], p["situation"], p["outcome"], p["subject"]) == \
        ("module:crafting", ev["id"], MNOW, cane()["situation"], "good", "kites")
    assert ev["data"]["read"]["precedent"]["approach"] == cane()["approach"]


async def test_an_event_without_a_precedent_keeps_none(tmp_path):
    s, st, agent = modular(tmp_path, precedents="on")
    m = worker(st)
    M.apply(st, m, M.plan(st, m, {"event": {"kind": "work", "data": WORK, "read": {"line": "Working on Kite."}}}, MNOW, "on_tick"), MNOW)
    M.apply(st, m, M.plan(st, m, {"event": {"kind": "work", "data": WORK}}, MNOW, "on_tick"), MNOW)
    assert st.precedents() == []


# --- in the agent's turn, and in its own remembering --------------------------------------------------------------------------------------
from tests.test_projects import call, make  # noqa: E402


async def test_the_turn_shows_what_was_tried_before(tmp_path):
    s, st, gm, agent = make(tmp_path, precedents="on")
    pid = P.record(st, "module:crafting", cane(), None, time.time() - 12 * DAY)
    assert "You've been here before:" not in agent._perception("timer", [])
    facing(st, {"situation": "bending the cane for the weathervane frame", "subject": "kites"})
    seen = agent._perception("timer", [])
    assert "\nYou've been here before:\n- 12 days ago (kites), bending the cane for the kite frame: you tried" in seen
    assert st.events_of(["precedents_shown"], 1)[0]["data"]["shown"][0]["id"] == pid


async def test_recall_tells_what_was_tried_before_too(tmp_path):
    from app import tools as tools_mod
    s, st, gm, agent = make(tmp_path, precedents="on")
    agent.tools = tools_mod.enabled_tools(Settings(tools=["recall"]))
    P.record(st, "module:crafting", cane(), None, time.time() - 12 * DAY)
    r = await call(agent, "recall", query="bending the cane")
    assert r.text.startswith("What you tried before:\n- 12 days ago (kites), bending the cane for the kite frame") and r.followup
    st.log("say", text="the cane is bending nicely in the steam")
    r = await call(agent, "recall", query="bending the cane")
    assert r.text.startswith("You remember:\n") and "\nWhat you tried before:\n- 12 days ago (kites)" in r.text
    assert (await call(agent, "recall", query="zebras")).text == "nothing comes to mind"


# --- where the agent is is something faced too ---------------------------------------------------------------------------------------------
def test_being_at_a_place_brings_back_what_was_tried_there(tmp_path):
    """Nothing publishes it: the place is the engine's own, and a precedent about it (a module's, with the place as its subject) comes
    back when the agent is there again."""
    st = state(tmp_path)
    st.update_agent(location="woods")
    label = places.label("woods")
    pid = kept(st, situation=f"foraging at {label}", approach="spent about 30 minutes there", subject=label, source="module:gathering")
    assert P.faced(st) == [{"module": "", "situation": f"at {label}", "subject": label.lower(), "hard": False}]
    assert P.step(st, st.s, NOW) == ["You've been here before:", P.line(st.precedent(pid), NOW)]
    st.update_agent(location=places.home_key())
    assert P.faced(st) == [] and P.step(st, st.s, NOW + 60) == []


def test_what_modules_say_is_faced_comes_before_the_place(tmp_path):
    st = state(tmp_path)
    st.update_agent(location="woods")
    facing(st, {"situation": "bending the cane"})
    assert [f["module"] for f in P.faced(st)] == ["crafting", ""]


def test_on_the_road_no_place_is_faced(tmp_path):
    st = state(tmp_path)
    st.update_agent(location="woods")
    st.start_session(0, 0, 10, NOW + 600, kind="walk", target="junkyard")
    assert P.faced(st) == []


# --- from precedents to rules of thumb: groups for the night's reflection -------------------------------------------------------------------
def rushed(st, n, age_days, event, outcome="bad", approach=None, subject="clockmaking"):
    return kept(st, situation=f"fitting part {n}", approach=approach or f"rushed the fitting on try {n}", outcome=outcome, subject=subject,
                age_days=age_days, event=event)


def test_three_tries_alike_that_went_the_same_way_are_a_group(tmp_path):
    st = state(tmp_path)
    rushed(st, 1, 9, 11), rushed(st, 2, 5, 15), rushed(st, 3, 0.5, 19)
    rushed(st, 4, 4, 16, outcome="good")                          # went otherwise: not of the group
    rushed(st, 5, 3, 17, subject="kites")                         # about something else
    rushed(st, 6, 2, 18, approach="took my time with the file")   # tried something else
    assert P.groups(st, NOW - DAY) == [{"subject": "clockmaking", "outcome": "bad", "like": "rushed fitting try", "events": [11, 15, 19], "n": 3}]
    assert P.group_lines(P.groups(st, NOW - DAY)) == [
        '- [e11, e15, e19] clockmaking: 3 times you tried something like "rushed fitting try", and each time it went badly']


def test_two_alike_are_not_a_group_and_a_group_with_nothing_new_is_not_offered_again(tmp_path):
    st = state(tmp_path)
    rushed(st, 1, 9, 11), rushed(st, 2, 5, 15)
    assert P.groups(st, 0) == []
    rushed(st, 3, 3, 19)
    assert len(P.groups(st, NOW - 4 * DAY)) == 1                  # the third is new since then
    assert P.groups(st, NOW - 2 * DAY) == []                      # nothing new since: already offered


def test_groups_need_a_subject_an_event_and_a_plain_outcome(tmp_path):
    st = state(tmp_path)
    for i in range(3):
        rushed(st, i, i + 1, 20 + i, subject="")
        rushed(st, i, i + 1, None)
        rushed(st, i, i + 1, 30 + i, outcome="mixed", subject="kites")
    assert P.groups(st, 0) == []


def test_at_most_three_groups_the_largest_first(tmp_path):
    st = state(tmp_path)
    ev = iter(range(100, 200))
    for subject, n in (("a", 3), ("b", 5), ("c", 4), ("d", 3)):
        for i in range(n):
            rushed(st, i, i + 1, next(ev), outcome="good", subject=subject)
    got = P.groups(st, 0)
    assert [(g["subject"], g["n"]) for g in got] == [("b", 5), ("c", 4), ("a", 3)]
    assert P.group_lines(got)[0].endswith("and each time it went well") and P.group_lines([]) == []


async def test_the_reflection_is_shown_the_groups_and_may_cite_them(tmp_path):
    from app import memory as mem
    from tests.test_projects import report
    s, st, gm, agent = make(tmp_path, precedents="on")
    ids = []
    for i in range(3):
        st.log("say", text=f"the fitting slipped again, try {i}")
        ids.append(st.events(1)[0]["id"])
        P.record(st, "module:crafting", {"situation": f"fitting part {i}", "approach": f"rushed the fitting on try {i}", "outcome": "bad",
                                         "subject": "clockmaking"}, ids[-1], time.time() - 60)
    gm.queue(report(summary="A day of slips.", self="I rush.", insights=[
        {"text": "Rushing a fitting never works for me.", "importance": 6, "because": [f"e{i}" for i in ids]}]))
    out = await mem.reflect(st, s, agent.gm, "persona")
    task = gm.calls[0]["messages"][0]["content"]
    assert ("Things you tried more than once that went the same way (facts; cite their ids if you draw something from them):\n"
            f"- [e{ids[0]}, e{ids[1]}, e{ids[2]}] clockmaking: 3 times you tried something like \"rushed fitting try\", and each time it went badly\n\n") in task
    assert out and st.reflections("insight", limit=1)[0]["text"] == "Rushing a fitting never works for me."
    assert sorted(i for k, i in st.reflection_cites(st.reflections("insight", limit=1)[0]["id"]) if k == "event") == ids


async def test_with_precedents_off_the_reflection_says_nothing_of_them(tmp_path):
    from app import memory as mem
    from tests.test_projects import report
    s, st, gm, agent = make(tmp_path, precedents="on")
    for i in range(3):
        st.log("say", text=f"slip {i}")
        P.record(st, "module:crafting", {"situation": "fitting", "approach": "rushed the fitting", "outcome": "bad", "subject": "clocks"},
                 st.events(1)[0]["id"], time.time() - 60)
    s.precedents = "off"
    gm.queue(report(summary="A day.", self="Me."))
    await mem.reflect(st, s, agent.gm, "persona")
    assert "Things you tried more than once" not in gm.calls[0]["messages"][0]["content"]


# --- edges the mutants found ------------------------------------------------------------------------------------------------------------
def test_a_precedent_kept_on_the_road_has_no_place_and_one_kept_at_something_has_its_plan(tmp_path):
    st = state(tmp_path)
    st.start_session(0, 0, 30, NOW + 1800, kind="walk", target="the woods")
    P.record(st, "module:x", {"situation": "s", "approach": "a", "outcome": "good"}, None, NOW)
    p = st.precedents()[0]
    assert (p["place"], p["plan"], p["subject"], p["lesson"], p["people"]) == ("", "", "", "", [])
    st.start_session(0, 0, 30, NOW + 1800, kind="module", target="crafting", about="the kite")
    P.record(st, "module:x", cane(), None, NOW)
    assert st.precedents()[0]["plan"] == "the kite"


def test_how_long_ago_is_told_by_the_time_given(tmp_path):
    st = state(tmp_path)
    pid = kept(st, lesson="wet cane bends")
    later = NOW + DAY
    told = '- 13 days ago (kites), bending the cane for the kite frame: you tried "soaked the cane overnight first", and it went well. ' \
           'You learned: wet cane bends'
    assert P.line(st.precedent(pid), later) == told
    facing(st, {"situation": "bending the cane for the weathervane frame", "subject": "kites"})
    assert P.step(st, st.s, later) == ["You've been here before:", told]
    assert P.recall(st, "kites", later) == ["What you tried before:", told]


def test_the_turn_counts_what_was_taken_up_at_its_own_time(tmp_path):
    st = state(tmp_path)
    pid = kept(st)
    facing(st, {"situation": "bending the cane frame"})
    P.step(st, st.s, NOW)
    st.log("tool", tool="work_on", args={"approach": "I soaked the cane overnight"}, result="ok")
    P.step(st, st.s, NOW + 500)
    assert st.precedent(pid)["uses"] == [NOW - 12 * DAY, NOW + 500]


def test_what_was_done_before_it_was_shown_is_not_taking_it_up(tmp_path):
    st = state(tmp_path)
    kept(st)
    st.log("tool", tool="work_on", args={"approach": "I soaked the cane overnight"}, result="ok")
    facing(st, {"situation": "bending the cane frame"})
    P.step(st, st.s, NOW)
    st.log("tool", tool="rest", args={}, result="ok")
    assert P.taken_up(st, NOW + 60) == []


def test_shown_none_shows_none(tmp_path):
    st = state(tmp_path, precedents_shown=0)
    kept(st)
    facing(st, {"situation": "bending the cane for the weathervane frame", "subject": "kites"})
    assert P.choose(st, st.s, P.faced(st)[0], NOW) == []
    assert P.step(st, st.s, NOW) == [] and st.events_of(["precedents_shown"], 5) == []


def test_a_group_gathers_on_its_commonest_word_and_is_worded_as_the_latest_try(tmp_path):
    st = state(tmp_path)
    for n, (age, approach) in enumerate([(9, "zinc alpha one"), (8, "zinc alpha two"), (7, "zinc alpha three"), (6, "zinc beta"), (0.5, "beta zinc")]):
        rushed(st, n, age, 40 + n, approach=approach)
    assert P.groups(st, NOW - DAY) == [{"subject": "clockmaking", "outcome": "bad", "like": "zinc", "events": [40, 41, 42, 43, 44], "n": 5}]


def test_a_group_is_worded_in_the_order_of_its_latest_try(tmp_path):
    st = state(tmp_path)
    rushed(st, 1, 9, 51, approach="filed slowly once"), rushed(st, 2, 5, 52, approach="filed slowly twice")
    rushed(st, 3, 0.5, 53, approach="slowly filed again")
    assert P.groups(st, NOW - DAY)[0]["like"] == "slowly filed"


def test_subjects_that_make_no_group_dont_hide_one_that_does(tmp_path):
    st = state(tmp_path)
    rushed(st, 1, 20, 61, subject="kites"), rushed(st, 2, 19, 62, subject="kites")                            # too few, older
    rushed(st, 3, 18, 63, subject="pumps"), rushed(st, 4, 17, 64, subject="pumps"), rushed(st, 5, 16, 65, subject="pumps")   # nothing new, older
    rushed(st, 6, 9, 66), rushed(st, 7, 5, 67), rushed(st, 8, 0.5, 68)
    rushed(st, 9, 0.4, 69, subject="lamps"), rushed(st, 10, 0.3, 70, subject="lamps")                         # too few, newer
    rushed(st, 11, 0.2, 71, subject="wells", outcome="good"), rushed(st, 12, 15, 72, subject="vanes"), rushed(st, 13, 14, 73, subject="vanes")
    rushed(st, 14, 13, 74, subject="vanes")
    assert [g["subject"] for g in P.groups(st, NOW - DAY)] == ["clockmaking"]


def test_a_score_is_capped_for_shared_words_and_kept_to_three_places(tmp_path):
    st = state(tmp_path)
    st.update_agent(location="the ruins")
    kept(st, situation="mending the cracked brass pump handle again", subject="")
    kept(st, situation="searching the cellar", subject="", age_days=9)
    many = {"module": "x", "situation": "mending the cracked brass pump handle again", "subject": "", "hard": False}
    assert P.choose(st, st.s, many, NOW)[0]["score"] == 1.5                  # all its words shared: one for that, and the place
    two = {"module": "x", "situation": "searching another cellar", "subject": "", "hard": False}
    assert P.choose(st, st.s, two, NOW)[0]["score"] == 1.167


def test_what_is_shown_is_logged_again_when_it_changes(tmp_path):
    st = state(tmp_path)
    a = kept(st)
    b = kept(st, situation="fitting the escapement wheel", approach="filed before fitting", subject="clocks", age_days=9)
    facing(st, {"situation": "bending the cane for the weathervane frame", "subject": "kites"})
    P.step(st, st.s, NOW)
    facing(st, {"situation": "fitting the escapement wheel again", "subject": "clocks"})
    P.step(st, st.s, NOW + 60)
    assert [[x["id"] for x in e["data"]["shown"]] for e in reversed(st.events_of(["precedents_shown"], 5))] == [[a], [b]]
