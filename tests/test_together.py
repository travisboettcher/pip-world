"""Doing things together (docs/DESIGN-together.md). Release 1, meetings: a calendar entry names someone the agent has met; the other is
told as words when they are here (their calendar is their own mind, so the engine writes nothing into it); the other's own entry with the
first, on the same day, makes the two one meeting; and the monitor settles it for each side from where the two were (met, stood_up,
missed), or the agent calls it off beforehand. Release 2, word given: a to-do owed to someone, crossed off with what the engine saw
happen between the two, and counted."""
import asyncio
import os
import time
from datetime import date, timedelta

import pytest

from app import calendar as cal, conversation as conv
from app import emotions as emo
from app import loop, others, places, talk, world_pack as W
from app import tools as T
from app.config import Settings
from app.llm.fake import FakeBackend
from tests.test_agents import two


@pytest.fixture
def world(tmp_path):
    os.makedirs(tmp_path / "data")
    s = Settings(world_pack=str(two(tmp_path)), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual",
                 tools=["say", "note_to_self", "resolve_note", "give", "write_letter", "go_to"], talk_scenes="on", reflect_hour=99,
                 min_tick_interval=0)
    w = loop.build(s, FakeBackend())
    wren, ivo = w.agents
    for a in w.agents:
        a.state.update_agent(location="ruins")
    with wren.acting():
        others.seen(wren.state)                                             # they have met
    for a in w.agents:
        a._wake.clear()
    yield w
    W.set_active(W.load(Settings()))


def run(agent, tool, **args):
    with agent.acting():
        return asyncio.run(T.REGISTRY[tool][1](agent.ctx, args))


def put_down(agent, text, when="tomorrow 9:00", **more):
    return run(agent, "note_to_self", section="calendar", text=text, when=when, **more)


def step(agent, now):
    with agent.acting():
        return cal.step(agent.state, agent.s, agent.library, now)


def shown(agent, now):
    with agent.acting():
        return cal.lines(agent.state, agent.s, agent.library, now)


def outcomes(agent):
    return [(e["data"]["text"], e["data"]["outcome"], e["data"].get("with")) for e in reversed(agent.state.events(60)) if e["kind"] == "calendar"]


def tomorrow_at(hour, minute=0):
    d = date.today() + timedelta(days=1)
    return time.mktime((d.year, d.month, d.day, hour, minute, 0, 0, 0, -1))


# --- meetings ---------------------------------------------------------------------------------------------------------------------

def test_a_calendar_entry_names_someone_the_agent_has_met(world):
    wren, ivo = world.agents
    out = put_down(wren, "Trade wire for the lamp", where="ruins", **{"with": "Ivo"})
    assert out.text.startswith("in your calendar: ") and ", at the ruins, with Ivo" in out.text and not out.followup
    (m,) = wren.state.memories("calendar")
    assert (m["person"], m["place"], m["due_at"]) == ("Ivo", "ruins", tomorrow_at(9))
    assert ivo.state.memories("calendar") == []                              # his calendar is his own: nothing is written into it
    plain = put_down(wren, "Sweep the shelter", when="tomorrow 14:00")
    assert " with " not in plain.text and wren.state.memories("calendar")[-1]["person"] == ""
    by_key = put_down(wren, "Mend the gate latch", when="tomorrow 16:00", **{"with": "ivo"})
    assert ", with Ivo" in by_key.text and wren.state.memories("calendar")[-1]["person"] == "Ivo"    # kept by name


def test_with_needs_someone_known(world):
    wren, ivo = world.agents
    out = put_down(wren, "Meet the stranger", **{"with": "Marta"})
    assert out.text == "error: you haven't met anyone called 'Marta' (a calendar entry `with` someone is for someone you've met)" and out.followup
    wren.state.db.execute("DELETE FROM meta WHERE key = 'met:ivo'")
    assert put_down(wren, "Meet Ivo", **{"with": "Ivo"}).text.startswith("error: you haven't met anyone called 'Ivo'")
    assert wren.state.memories("calendar") == []
    assert run(wren, "note_to_self", section="learned", text="Ivo trades at the gate", **{"with": "Ivo"}).text == \
        "error: `with` is for the calendar (someone to meet)"


def test_a_character_met_in_person_can_be_named(world):
    wren, _ = world.agents
    wren.state.add_character("Hester", "neighbor", None, "a tinker", 0, 0, about="a tinker", place="ruins")
    out = put_down(wren, "Ask about the kettle", where="ruins", **{"with": "hester"})
    assert ", with Hester" in out.text and wren.state.memories("calendar")[0]["person"] == "Hester"


def test_the_other_is_told_as_words_when_here(world):
    wren, ivo = world.agents
    now = time.time()
    out = put_down(wren, "Trade wire for the lamp", where="ruins", **{"with": "Ivo"})
    assert out.text.endswith("; Ivo is here and saw you put it down")
    when = cal.say_when(tomorrow_at(9))
    with wren.acting():
        mine = conv.timeline(wren.state, "Ivo", now - 5, time.time() + 1)
    with ivo.acting():
        theirs = conv.timeline(ivo.state, "Wren", now - 5, time.time() + 1)
    assert mine[-1].endswith(f"You to Ivo: (put down in your calendar, with them: {when}, at the ruins: Trade wire for the lamp)")
    assert theirs[-1].endswith(f"Wren to you: (puts down in their calendar, with you: {when}, at the ruins: Trade wire for the lamp)")
    assert not ivo._wake.is_set()                                            # words in a talk, not a summons


def test_the_other_isnt_told_when_away(world):
    wren, ivo = world.agents
    ivo.state.update_agent(location="lockup")
    before = len(ivo.state.events(50))
    out = put_down(wren, "Trade wire for the lamp", where="ruins", **{"with": "Ivo"})
    assert out.text.endswith("; Ivo isn't here and won't know unless you tell him (in person, or write_letter)")
    assert len(ivo.state.events(50)) == before
    with wren.acting():
        assert not [l for l in conv.timeline(wren.state, "Ivo", 0, time.time() + 1) if "put down" in l]


def test_two_entries_on_the_same_day_are_one_meeting(world):
    wren, ivo = world.agents
    put_down(wren, "Trade wire for the lamp", where="ruins", **{"with": "Ivo"})
    now = time.time()
    (line,) = shown(wren, now)[1:]
    assert " with Ivo: Trade wire for the lamp (#" in line
    assert line.endswith("; Ivo hasn't put it down, that you know of)")
    put_down(ivo, "See Wren about the lamp", when="tomorrow 9:30", where="ruins", **{"with": "Wren"})     # his own time and words
    (line,) = shown(wren, now)[1:]
    assert line.endswith("; Ivo has put it down too)")
    (his,) = shown(ivo, now)[1:]
    assert "See Wren about the lamp" in his and his.endswith("; Wren has put it down too)")
    assert [m["text"] for m in ivo.state.memories("calendar")] == ["See Wren about the lamp"]


def test_an_entry_on_another_day_or_with_another_doesnt_link(world):
    wren, ivo = world.agents
    put_down(wren, "Trade wire for the lamp", where="ruins", **{"with": "Ivo"})
    later = (date.today() + timedelta(days=2)).isoformat()
    put_down(ivo, "See Wren about the lamp", when=f"{later} 09:00", where="ruins", **{"with": "Wren"})
    put_down(ivo, "Sort the lockup", when="tomorrow 9:00", where="lockup")
    assert shown(wren, time.time())[1].endswith("; Ivo hasn't put it down, that you know of)")


def test_met_when_both_came(world):
    wren, ivo = world.agents
    put_down(wren, "Trade wire for the lamp", where="ruins", **{"with": "Ivo"})
    put_down(ivo, "See Wren about the lamp", where="ruins", **{"with": "Wren"})
    due = tomorrow_at(9)
    wren._wake.clear(), ivo._wake.clear()
    for a in (wren, ivo):
        step(a, due - 10)                                                    # both there, in the window
    assert wren._wake.is_set() and ivo._wake.is_set()                        # the meeting has come: both are woken to it
    for a in (wren, ivo):
        a.state.update_agent(location=places.home_key(a.identity))
        step(a, due + cal.LATE + 1)
    assert outcomes(wren) == [("Trade wire for the lamp", "met", "Ivo")]
    assert outcomes(ivo) == [("See Wren about the lamp", "met", "Wren")]
    assert wren.state.memories("calendar", status=None)[0]["outcome"] == "met"


def test_stood_up_when_only_you_came(world):
    wren, ivo = world.agents
    put_down(wren, "Trade wire for the lamp", where="ruins", **{"with": "Ivo"})
    put_down(ivo, "See Wren about the lamp", where="ruins", **{"with": "Wren"})
    due = tomorrow_at(9)
    ivo.state.update_agent(location="lockup")
    with wren.acting():
        trust, sad = (emo.levels(wren.state)[k] for k in ("trust", "sadness"))
    step(wren, due)
    step(ivo, due)
    step(wren, due + cal.LATE + 1)
    step(ivo, due + cal.LATE + 1)
    assert outcomes(wren) == [("Trade wire for the lamp", "stood_up", "Ivo")]
    assert outcomes(ivo) == [("See Wren about the lamp", "missed", "Wren")]
    with wren.acting():
        after = emo.levels(wren.state)
        told = cal.lines(wren.state, wren.s, wren.library, due + cal.LATE + 2)
        again = cal.lines(wren.state, wren.s, wren.library, due + cal.LATE + 3)
    assert after["trust"] < trust and after["sadness"] > sad                 # a small fixed appraisal; its reading stays the agent's
    assert f"- Ivo didn't come: Trade wire for the lamp ({cal.say_when(due)}, at the ruins)" in told
    assert again == []                                                        # told once


def test_there_at_different_times_isnt_met(world):
    wren, ivo = world.agents
    put_down(wren, "Trade wire for the lamp", where="ruins", **{"with": "Ivo"})
    due = tomorrow_at(9)
    ivo.state.update_agent(location="lockup")
    step(wren, due - 60)                                                     # she came...
    wren.state.update_agent(location="shelter")
    ivo.state.update_agent(location="ruins")                                 # ...and had gone when he did
    step(wren, due + 600)
    step(wren, due + cal.LATE + 1)
    assert outcomes(wren) == [("Trade wire for the lamp", "stood_up", "Ivo")]


def test_a_meeting_with_no_place_is_met_wherever_they_are_together(world):
    wren, ivo = world.agents
    put_down(wren, "Talk over the winter stores", **{"with": "Ivo"})
    put_down(wren, "Count the tins with Ivo", when="tomorrow 15:00", **{"with": "Ivo"})
    step(wren, tomorrow_at(9))                                               # together at the ruins as it comes due
    ivo.state.update_agent(location="lockup")
    step(wren, tomorrow_at(15))
    step(wren, tomorrow_at(15) + cal.LATE + 1)
    assert outcomes(wren) == [("Talk over the winter stores", "met", "Ivo"), ("Count the tins with Ivo", "its time came", "Ivo")]


def test_a_character_who_is_there_is_met(world):
    wren, _ = world.agents
    wren.state.add_character("Hester", "neighbor", None, "a tinker", 0, 0, about="a tinker", place="ruins")
    put_down(wren, "Ask about the kettle", where="ruins", **{"with": "Hester"})
    assert shown(wren, time.time())[1].endswith(")") and "hasn't put" not in shown(wren, time.time())[1]   # a character has no calendar
    step(wren, tomorrow_at(9))
    step(wren, tomorrow_at(9) + cal.LATE + 1)
    assert outcomes(wren) == [("Ask about the kettle", "met", "Hester")]


def test_called_off_beforehand_and_the_other_told_in_person(world):
    wren, ivo = world.agents
    put_down(wren, "Trade wire for the lamp", where="ruins", **{"with": "Ivo"})
    (m,) = wren.state.memories("calendar")
    now = time.time()
    out = run(wren, "resolve_note", id=m["id"], outcome="the lamp sold")
    assert out.text == f"crossed off #{m['id']}: called off; Ivo is here and saw you cross it out"
    assert outcomes(wren) == [("Trade wire for the lamp", "called_off", "Ivo")]
    assert wren.state.memories("calendar", status=None)[0]["outcome"] == "called off: the lamp sold"
    with ivo.acting():
        theirs = conv.timeline(ivo.state, "Wren", now - 5, time.time() + 1)
    assert theirs[-1].endswith(f"Wren to you: (crosses out of their calendar, with you: {cal.say_when(tomorrow_at(9))}, at the ruins: "
                               "Trade wire for the lamp)")
    step(wren, tomorrow_at(9) + cal.LATE + 1)
    assert len(outcomes(wren)) == 1                                           # settled once


def test_called_off_reaches_one_who_is_away_by_the_worlds_post(world):
    wren, ivo = world.agents
    put_down(wren, "Trade wire for the lamp", where="ruins", **{"with": "Ivo"})
    (m,) = wren.state.memories("calendar")
    ivo.state.update_agent(location="lockup")
    out = run(wren, "resolve_note", id=m["id"])
    assert out.text == f"crossed off #{m['id']}: called off; word of it goes to Ivo by the post"
    (row,) = wren.state.db.execute("SELECT * FROM agent_post").fetchall()
    assert (row["sender"], row["recipient"]) == ("wren", "ivo")
    assert row["text"] == f"(Word from Wren: {cal.say_when(tomorrow_at(9))}, at the ruins, is off: Trade wire for the lamp)"


def test_crossing_off_other_notes_is_as_it_was(world):
    wren, ivo = world.agents
    put_down(wren, "Sweep the shelter", when="tomorrow 14:00")
    (m,) = wren.state.memories("calendar")
    assert run(wren, "resolve_note", id=m["id"], outcome="done early").text == f"crossed off #{m['id']}"
    assert outcomes(wren) == [] and wren.state.db.execute("SELECT COUNT(*) FROM agent_post").fetchone()[0] == 0
    assert run(wren, "resolve_note", id=999).text == "error: no note #999"


def test_a_talk_shows_how_meetings_with_them_have_gone(world):
    wren, ivo = world.agents
    with wren.acting():
        assert cal.record(wren.state, "Ivo") == ""
        for outcome in ("met", "met", "stood_up", "missed", "called_off"):
            wren.state.log("calendar", id=1, text="x", due_at=1.0, place="ruins", outcome=outcome, **{"with": "Ivo"})
        wren.state.log("calendar", id=2, text="y", due_at=1.0, place="ruins", outcome="met", **{"with": "Hester"})
        wren.state.log("calendar", id=3, text="z", due_at=1.0, place="ruins", outcome="kept")
        assert cal.record(wren.state, "Ivo") == "Meetings with Ivo: 2 kept, 1 they didn't come to, 1 you missed."
        assert cal.record(wren.state, "Hester") == "Meetings with Hester: 1 kept."
        p = talk.prompt(wren.state, {"name": "Ivo"}, "It is morning.", time.time())
    assert "Meetings with Ivo: 2 kept, 1 they didn't come to, 1 you missed." in p.splitlines()


def test_a_weekly_meeting_comes_round_again(world):
    wren, ivo = world.agents
    put_down(wren, "Trade day with Ivo", where="ruins", repeat="weekly", **{"with": "Ivo"})
    due = tomorrow_at(9)
    step(wren, due)
    step(wren, due + cal.LATE + 1)
    (m,) = wren.state.memories("calendar", status="open")
    assert m["due_at"] == pytest.approx(due + cal.WEEK, abs=3601) and outcomes(wren) == [("Trade day with Ivo", "met", "Ivo")]
    ivo.state.update_agent(location="lockup")
    step(wren, m["due_at"])
    step(wren, m["due_at"] + cal.LATE + 1)
    assert [o[1] for o in outcomes(wren)] == ["met", "stood_up"]              # last week's being met doesn't count for this week's


# --- word given: a to-do owed to someone -------------------------------------------------------------------------------------------

def owe(agent, text, who="Ivo"):
    return run(agent, "note_to_self", section="todo", text=text, **{"for": who})


def words(agent):
    return [(e["data"]["what"], e["data"]["for"], e["data"].get("evidence")) for e in reversed(agent.state.events(80)) if e["kind"] == "word"]


def test_a_todo_can_be_owed_to_someone(world):
    wren, ivo = world.agents
    assert owe(wren, "Bring Ivo the copper wire").text == "wrote in todo, for Ivo"
    (m,) = wren.state.memories("todo")
    assert m["person"] == "Ivo" and words(wren) == [("given", "Ivo", None)]
    assert ivo.state.events_of(("word", "saw_put_down", "inbox")) == []      # he heard the promise or he didn't: the engine tells him nothing
    assert run(wren, "note_to_self", section="todo", text="Sort the shelf of tins").text == "wrote in todo"
    assert wren.state.memories("todo")[-1]["person"] == "" and len(words(wren)) == 1
    out = owe(wren, "Find the stranger a coat", who="Marta")
    assert out.text == "error: you don't know anyone called 'Marta' (a to-do `for` someone is for someone you know)" and out.followup
    out = run(wren, "note_to_self", section="learned", text="Ivo likes wire", **{"for": "Ivo"})
    assert out.text == "error: `for` is for a to-do (something you've said you'll do for someone)" and out.followup
    wren.state.upsert_person("Marta", "came by once, cold", time.time())
    assert owe(wren, "Find the stranger a coat", who="marta").text == "wrote in todo, for Marta"   # someone it has notes on


def test_an_owed_todo_is_shown_with_who_it_is_for(world):
    wren, ivo = world.agents
    owe(wren, "Bring the copper wire over")
    (m,) = wren.state.memories("todo")
    wren.state.db.execute("UPDATE memories SET ts = ts - 2 * 86400 WHERE id = ?", (m["id"],))
    with wren.acting():
        shown_here = wren._perception("timer", [])
        p = talk.prompt(wren.state, {"name": "Ivo"}, "It is morning.", time.time())
    assert f"- #{m['id']} Bring the copper wire over (for Ivo, written 2 days ago; Ivo is here)" in shown_here.splitlines()
    assert "- Bring the copper wire over" in p.splitlines()                  # what it meant to do about him, though the text doesn't name him
    ivo.state.update_agent(location="lockup")
    with wren.acting():
        assert f"- #{m['id']} Bring the copper wire over (for Ivo, written 2 days ago)" in wren._perception("timer", []).splitlines()


def test_crossed_off_with_what_was_handed_over(world):
    wren, ivo = world.agents
    wren.state.add_item("copper wire", 11, "material")
    owe(wren, "Bring Ivo the copper wire")
    (m,) = wren.state.memories("todo")
    run(wren, "give", to="Ivo", item="copper wire", quantity=11)
    out = run(wren, "resolve_note", id=m["id"], outcome="handed over")
    assert out.text == f"crossed off #{m['id']}; since you wrote it, you gave Ivo 11 x copper wire"
    assert words(wren) == [("given", "Ivo", None), ("kept", "Ivo", ["you gave Ivo 11 x copper wire"])]
    assert wren.state.memories("todo", status=None)[0]["outcome"] == "handed over (you gave Ivo 11 x copper wire)"


def test_crossed_off_with_a_meeting_kept_or_a_letter_sent(world):
    wren, ivo = world.agents
    owe(wren, "Look at Ivo's lamp")
    owe(wren, "Tell Ivo about the well")
    a, b = wren.state.memories("todo")
    with wren.acting():
        wren.state.log("calendar", id=9, text="See the lamp", due_at=1.0, place="ruins", outcome="met", **{"with": "Ivo"})
        wren.state.log("calendar", id=10, text="Other", due_at=1.0, place="ruins", outcome="stood_up", **{"with": "Ivo"})
        wren.state.log("letter_sent", to="Ivo", text="The well is dry", enclosed="")
        wren.state.log("letter_sent", to="Hester", text="x", enclosed="")
    assert run(wren, "resolve_note", id=a["id"]).text == \
        f"crossed off #{a['id']}; since you wrote it, you and Ivo met as you'd put down; you wrote to Ivo"
    assert words(wren)[-1] == ("kept", "Ivo", ["you and Ivo met as you'd put down", "you wrote to Ivo"])
    assert wren.state.memories("todo", status=None)[0]["outcome"] == "(you and Ivo met as you'd put down; you wrote to Ivo)"
    assert run(wren, "resolve_note", id=b["id"]).text.startswith(f"crossed off #{b['id']}; since you wrote it, ")


def test_what_came_before_the_promise_is_no_evidence(world):
    wren, ivo = world.agents
    wren.state.add_item("copper wire", 3, "material")
    run(wren, "give", to="Ivo", item="copper wire", quantity=3)
    with wren.acting():
        wren.state.db.execute("UPDATE events SET ts = ts - 60")
    owe(wren, "Bring Ivo more copper wire")
    (m,) = wren.state.memories("todo")
    ivo.state.update_agent(location="lockup")
    out = run(wren, "resolve_note", id=m["id"])
    assert out.text == f"crossed off #{m['id']}; you haven't seen Ivo since you wrote it"
    assert words(wren)[-1] == ("dropped", "Ivo", [])
    assert wren.state.memories("todo", status=None)[0]["outcome"] == "(not seen since)"


def test_talk_alone_is_seen_but_isnt_evidence(world):
    wren, ivo = world.agents
    owe(wren, "Mend Ivo's latch")
    (m,) = wren.state.memories("todo")
    with wren.acting():
        others.say(wren.state, ivo, "I'll get to the latch soon.")
    out = run(wren, "resolve_note", id=m["id"], outcome="he did it himself")
    assert out.text == f"crossed off #{m['id']}; you've talked with Ivo since you wrote it, and nothing else passed between you"
    assert words(wren)[-1] == ("dropped", "Ivo", [])
    assert wren.state.memories("todo", status=None)[0]["outcome"] == "he did it himself"


def test_word_given_and_kept_are_counted_in_the_day(world):
    from app import memory
    wren, ivo = world.agents
    wren.state.add_item("copper wire", 2, "material")
    start = time.time() - 1
    owe(wren, "Bring Ivo the copper wire")
    owe(wren, "Mend Ivo's latch")
    kept, dropped = wren.state.memories("todo")
    run(wren, "give", to="Ivo", item="copper wire", quantity=2)
    run(wren, "resolve_note", id=kept["id"])
    run(wren, "resolve_note", id=dropped["id"])
    stats = memory.compute_day_stats(wren.state, start, time.time() + 1)
    assert (stats["word_given"], stats["word_kept"]) == (2, 2)               # the latch is crossed off after the wire was handed over: evidence too
    assert "2 things you said you'd do for someone, 2 of them done with something to show" in memory.format_stats([("today", stats)])
    assert memory.compute_day_stats(ivo.state, start, time.time() + 1)["word_given"] == 0


def test_the_night_pass_names_owed_todos_first(world):
    from app import nightpass
    wren, ivo = world.agents
    run(wren, "note_to_self", section="todo", text="Sort the shelf of tins")
    owe(wren, "Mend the latch at the lockup")
    with wren.acting():
        lines = nightpass.facts(wren.state, wren.s, time.time())["note_lines"]
    assert " (todo, owed to Ivo, written " in lines[0] and lines[0].endswith("Mend the latch at the lockup")
    assert " (todo, written " in lines[1] and lines[1].endswith("Sort the shelf of tins")


# --- edges --------------------------------------------------------------------------------------------------------------------------

def test_a_meeting_due_now_says_whether_they_have_come(world):
    wren, ivo = world.agents
    put_down(wren, "Trade wire for the lamp", where="ruins", **{"with": "Ivo"})
    (m,) = wren.state.memories("calendar")
    due = tomorrow_at(9)
    assert shown(wren, due - cal.EARLY)[1] == f"- Now, here: Trade wire for the lamp (#{m['id']}, 9:00 am, with Ivo, who is here)"
    ivo.state.update_agent(location="lockup")
    assert shown(wren, due)[1] == f"- Now, here: Trade wire for the lamp (#{m['id']}, 9:00 am, with Ivo, who has not come)"
    wren.state.update_agent(location="shelter")
    with wren.acting():
        walk = cal.walk_minutes(wren.state, wren.s, wren.library, "ruins")
    assert shown(wren, due - walk * 60)[1] == f"- It's time to set off: Trade wire for the lamp at the ruins, at 9:00 am (#{m['id']}, with Ivo)"
    put_down(wren, "Sweep the shelter", when="tomorrow 9:00", where="shelter")
    (_, plain) = wren.state.memories("calendar")
    assert f"- Now, here: Sweep the shelter (#{plain['id']}, 9:00 am)" in shown(wren, due)       # no one named: as it was


def test_a_meeting_at_home_is_told_as_at_home(world):
    wren, ivo = world.agents
    wren.state.update_agent(location="shelter"), ivo.state.update_agent(location="shelter")
    out = put_down(wren, "Mend the stove together", where="shelter", **{"with": "Ivo"})
    assert ", at home, with Ivo; Ivo is here" in out.text
    (m,) = wren.state.memories("calendar")
    with wren.acting():
        assert cal.told(m) == f"{cal.say_when(tomorrow_at(9))}, at home: Mend the stove together"
        assert cal.at_words("") == "" and cal.at_words("ruins") == ", at the ruins"
    step(wren, tomorrow_at(9) + cal.LATE + 1)                                 # never looked in on while it was due: missed, though at home
    assert outcomes(wren) == [("Mend the stove together", "missed", "Ivo")]


def test_met_only_inside_its_window(world):
    wren, ivo = world.agents
    put_down(wren, "Trade wire for the lamp", where="ruins", **{"with": "Ivo"})
    due = tomorrow_at(9)
    step(wren, due - cal.EARLY - 1)                                           # together, but a second too early
    ivo.state.update_agent(location="lockup")
    step(wren, due - cal.EARLY)                                               # in the window: she is there, he has gone
    step(wren, due + cal.LATE + 1)
    assert outcomes(wren) == [("Trade wire for the lamp", "stood_up", "Ivo")]
    put_down(wren, "Trade again", when="tomorrow 15:00", where="ruins", **{"with": "Ivo"})
    ivo.state.update_agent(location="ruins")
    wren._wake.clear(), ivo._wake.clear()
    assert step(wren, tomorrow_at(15) + cal.LATE) is True                     # the last second of it counts
    assert ivo._wake.is_set()
    ivo._wake.clear()
    assert step(wren, tomorrow_at(15) + cal.LATE) is False and not ivo._wake.is_set()     # woken to it once
    step(wren, tomorrow_at(15) + cal.LATE + 1)
    assert outcomes(wren)[-1] == ("Trade again", "met", "Ivo")


def test_calling_off_a_meeting_with_a_character_tells_no_one(world):
    wren, ivo = world.agents
    wren.state.add_character("Hester", "neighbor", None, "a tinker", 0, 0, about="a tinker", place="ruins")
    put_down(wren, "Ask about the kettle", where="ruins", **{"with": "Hester"})
    (m,) = wren.state.memories("calendar")
    assert run(wren, "resolve_note", id=m["id"]).text == f"crossed off #{m['id']}: called off"
    assert outcomes(wren) == [("Ask about the kettle", "called_off", "Hester")]
    assert wren.state.memories("calendar", status=None)[0]["outcome"] == "called off"
    assert wren.state.db.execute("SELECT COUNT(*) FROM agent_post").fetchone()[0] == 0 and wren.state.events_of(("put_down",)) == []


def test_a_meeting_already_met_is_crossed_off_as_any_note(world):
    wren, ivo = world.agents
    put_down(wren, "Trade wire for the lamp", where="ruins", **{"with": "Ivo"})
    (m,) = wren.state.memories("calendar")
    step(wren, tomorrow_at(9))                                                # they are together as it comes due
    assert run(wren, "resolve_note", id=m["id"], outcome="done").text == f"crossed off #{m['id']}"
    assert outcomes(wren) == [] and wren.state.memories("calendar", status=None)[0]["outcome"] == "done"


def test_an_owed_todos_label_and_what_passed(world):
    from app import word
    wren, ivo = world.agents
    with wren.acting():
        assert word.label(wren.state, {"person": "", "ts": 0}, time.time()) == ""
        assert word.passed(wren.state, "Ivo", 0) == ([], False)
        wren.state.log("gift", sender="Ivo", item="lamp", qty=1, item_kind="tool", coins=0, text="1 x lamp", source="agent")
        assert word.passed(wren.state, "Ivo", 0) == ([], True)               # what he handed her is seeing him, not her word kept
        wren.state.log("gave", to_name="Ivo", item="wire", qty=2, coins=0, text="2 x wire")
        wren.state.log("gave", to_name="Ivo", item="wire", qty=2, coins=0, text="2 x wire")
        wren.state.log("gave", to_name="Hester", item="wire", qty=1, coins=0, text="1 x wire")
        assert word.passed(wren.state, "Ivo", 0) == (["you gave Ivo 2 x wire"], True)              # each once
        assert word.passed(wren.state, "Ivo", time.time() + 5) == ([], False)


# --- what the records hold ----------------------------------------------------------------------------------------------------------

def test_word_given_and_settled_say_which_todo(world):
    wren, ivo = world.agents
    owe(wren, "Bring Ivo the copper wire")
    (m,) = wren.state.memories("todo")
    run(wren, "resolve_note", id=m["id"])
    given, settled = [e["data"] for e in reversed(wren.state.events(80)) if e["kind"] == "word"]
    assert given == {"what": "given", "id": m["id"], "text": "Bring Ivo the copper wire", "for": "Ivo"}
    assert settled == {"what": "dropped", "id": m["id"], "text": "Bring Ivo the copper wire", "for": "Ivo", "evidence": []}


def test_only_a_meeting_met_with_them_or_a_letter_to_them_is_evidence(world):
    from app import word
    wren, ivo = world.agents
    with wren.acting():
        wren.state.log("calendar", id=1, text="a", due_at=1.0, place="", outcome="stood_up", **{"with": "Ivo"})
        wren.state.log("calendar", id=2, text="b", due_at=1.0, place="", outcome="met", **{"with": "Hester"})
        wren.state.log("letter_sent", to="Hester", text="x", enclosed="")
        wren.state.log("rumour", to="Ivo", outcome="met", **{"with": "Ivo"})    # another kind of event that happens to carry the same keys
        assert word.passed(wren.state, "Ivo", 0) == ([], False)
        wren.state.log("calendar", id=3, text="c", due_at=1.0, place="", outcome="met", **{"with": "Ivo"})
        assert word.passed(wren.state, "Ivo", 0) == (["you and Ivo met as you'd put down"], True)   # a meeting met is seeing them


def test_an_owed_todo_says_how_long_ago_it_was_written_by_the_time_given(world):
    from app import word
    wren, ivo = world.agents
    ivo.state.update_agent(location="lockup")
    with wren.acting():
        assert word.label(wren.state, {"person": "Ivo", "ts": 1000.0}, 1000.0 + 2 * 86400 + 60) == " (for Ivo, written 2 days ago)"


def test_a_meeting_called_off_is_recorded_whole_and_shown_as_crossed_out(world):
    wren, ivo = world.agents
    put_down(wren, "Trade wire for the lamp", where="ruins", **{"with": "Ivo"})
    (m,) = wren.state.memories("calendar")
    (down,) = wren.state.events_of(("put_down",))
    assert down["data"]["off"] is False
    run(wren, "resolve_note", id=m["id"])
    (e,) = [e["data"] for e in wren.state.events(60) if e["kind"] == "calendar"]
    assert e == {"id": m["id"], "text": "Trade wire for the lamp", "due_at": m["due_at"], "place": "ruins", "outcome": "called_off", "with": "Ivo"}
    assert [x["data"]["off"] for x in wren.state.events_of(("put_down",))] in ([False, True], [True, False])
    assert sorted(x["data"]["off"] for x in ivo.state.events_of(("saw_put_down",))) == [False, True]


def test_an_entry_with_no_one_settles_with_no_one_named_and_a_meeting_come_wakes(world):
    wren, ivo = world.agents
    put_down(wren, "Wind the clock", where="ruins")
    put_down(wren, "See Ivo", when="tomorrow 15:00", **{"with": "Ivo"})
    assert step(wren, tomorrow_at(9) + cal.LATE + 1) in (True, False)
    (e,) = [e["data"] for e in wren.state.events(60) if e["kind"] == "calendar"]
    assert e["outcome"] == "kept" or e["outcome"] == "missed"
    assert "with" not in e
    with wren.acting():                                                          # already woken to set off: only the meeting's coming is left
        (m,) = cal.open_items(wren.state)
        wren.state.set_meta(**{f"cal_woke:{m['id']}:{m['due_at']}": "1"})
    assert step(wren, tomorrow_at(15)) is True                                   # the two are together in its time
    assert step(wren, tomorrow_at(15) + 60) is False                             # said once


def test_a_meeting_written_again_near_its_time_is_rewritten_and_the_other_sees_it(world):
    wren, ivo = world.agents
    put_down(wren, "Show the vent", when="tomorrow 9:00", where="ruins", **{"with": "Ivo"})
    (first,) = wren.state.memories("calendar", status="open")
    said = put_down(wren, "Look over the pump", when="tomorrow 9:30", where="ruins", **{"with": "ivo"}).text
    due = tomorrow_at(9) + 1800
    assert said == f"updated your calendar #{first['id']}: {cal.say_when(due)}, at the ruins, with Ivo; Ivo is here and saw you put it down"
    (m,) = wren.state.memories("calendar", status=None)
    assert (m["id"], m["text"], m["due_at"], m["person"]) == (first["id"], "Look over the pump", due, "Ivo")
    assert [e["data"]["text"] for e in ivo.state.events(20) if e["kind"] == "saw_put_down"][0] == f"{cal.say_when(due)}, at the ruins: Look over the pump"


@pytest.mark.parametrize("first,second", [("Ivo", None), (None, "Ivo"), ("everyone", "Ivo"), ("Ivo", "everyone")])
def test_an_entry_with_someone_else_or_no_one_near_a_meeting_is_one_of_its_own(world, first, second):
    wren, _ = world.agents
    who = lambda w: {"with": w} if w else {}
    put_down(wren, "Show the vent", when="tomorrow 9:00", where="ruins", **who(first))
    assert put_down(wren, "Gather wire and bolts", when="tomorrow 9:30", where="ruins", **who(second)).text.startswith("in your calendar: ")
    assert {(m["text"], m["person"]) for m in wren.state.memories("calendar", status="open")} == \
        {("Show the vent", first or ""), ("Gather wire and bolts", second or "")}
