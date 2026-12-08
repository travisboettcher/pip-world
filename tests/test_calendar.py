"""The calendar (the owner, 2026-11-19): a section of the journal for commitments with a time. Pip had carried "Thursday at half past
four" at Oriel's as a to-do for weeks, restating it every wake and keeping it on the wrong day; Sela promised to be at Wren's in the
morning with nothing to bring it back. A commitment has a time (the engine reads "Thursday 16:30"), maybe a place and a weekly repeat;
the agent sees what's coming with when to set off, is woken when it's time to go, and the engine says whether it was kept."""
import time
from datetime import date, datetime, timedelta

import pytest

from app import calendar as cal, places
from app import tools as T
from tests.test_projects import make

THU = datetime(2026, 11, 19, 10, 0).timestamp()        # a Thursday morning


def at(day, hour, minute=0):
    return datetime(2026, 11, day, hour, minute).timestamp()


def test_the_engine_reads_when():
    assert cal.parse("Thursday 16:30", THU) == at(19, 16, 30)                     # later today
    assert cal.parse("thursday 9:00", THU) == at(26, 9)                            # already past today: next week
    assert cal.parse("Friday 4:30 pm", THU) == at(20, 16, 30)
    assert cal.parse("tomorrow morning", THU) == at(20, 8)
    assert cal.parse("tomorrow 7am", THU) == at(20, 7)
    assert cal.parse("today noon", THU) == at(19, 12)
    assert cal.parse("today evening", THU) == at(19, 18)
    assert cal.parse("2026-11-24 09:15", THU) == at(24, 9, 15)
    assert cal.parse("Saturday afternoon", THU) == at(21, 14)
    assert cal.parse("Sunday", THU) == at(22, 8)                                   # a day alone: the morning
    for bad in ("", "sometime", "Thursday 25:00", "the 31st", "yesterday 9:00", "2026-11-18 09:00", "today 8:00"):
        assert cal.parse(bad, THU) is None, bad                                    # unreadable, or already past


def test_the_calendar_is_a_section_of_the_journal(tmp_path):
    s, st, gm, agent = make(tmp_path)
    agent.tools.update({n: T.REGISTRY[n] for n in ("note_to_self", "resolve_note")})
    r = T.REGISTRY["note_to_self"][1]
    ctx = agent.ctx
    import asyncio
    run = lambda **a: asyncio.run(r(ctx, a))
    out = run(section="calendar", text="Visit Oriel with a carrot", when="Thursday 16:30", where="workshop", repeat="weekly")
    assert out.text.startswith("in your calendar: Thursday ") and out.text.endswith(", at home, every week")
    (item,) = st.memories("calendar")
    assert item["text"] == "Visit Oriel with a carrot" and item["place"] == places.home_key() and item["every"] == 7 * 86400
    assert item["due_at"] > time.time() - 7 * 86400
    assert run(section="calendar", text="x").text == "error: a calendar entry needs `when` (like 'Thursday 16:30' or 'tomorrow morning')"
    assert run(section="calendar", text="x", when="someday").text.startswith("error: I can't read 'someday' as a time")
    assert run(section="calendar", text="x", when="tomorrow 9:00", where="Atlantis").text.startswith("error: you don't know a place called 'Atlantis'")
    assert run(section="calendar", text="x", when="tomorrow 9:00", repeat="monthly").text == "error: repeat is weekly, or leave it out"
    assert run(section="todo", text="On Thursday go and visit Oriel with a carrot at half past four").text.startswith(
        f"not written: that's in your calendar (#{item['id']}), which will remind you")
    assert run(section="todo", text="Sweep the workshop floor").text == "wrote in todo"
    assert asyncio.run(T.REGISTRY["resolve_note"][1](ctx, {"id": item["id"], "outcome": "called off"})).text == f"crossed off #{item['id']}"
    assert st.memories("calendar", status="open") == []


def test_what_is_coming_with_when_to_set_off(tmp_path):
    s, st, gm, agent = make(tmp_path)
    st.add_memory("Visit Oriel", "calendar", due_at=at(19, 16, 30), place="woods")
    st.add_memory("Market day", "calendar", due_at=at(21, 9))
    st.add_memory("Far off", "calendar", due_at=at(28, 9))
    lines = cal.lines(st, s, None, THU)
    walk = round(places.registry(st, s, None)["woods"].walk_minutes)
    assert lines[0] == "Your calendar (what's coming; it will remind you):"
    assert lines[1].startswith("- Thursday 19 November, 4:30 pm (today, in about 6 hours) at the woods: Visit Oriel (#")
    assert lines[1].endswith(f"; a {walk}-minute walk: set off by 4:{30 - walk:02d} pm)") if walk < 30 else True
    assert lines[2].startswith("- Saturday 21 November, 9:00 am (in 2 days): Market day")
    assert len(lines) == 3                                                           # only the next few days
    soon = cal.lines(st, s, None, at(19, 16, 30) - walk * 60 + 30)
    assert soon[1].startswith("- It's time to set off: Visit Oriel at the woods, at 4:30 pm")
    assert cal.lines(st, s, None, at(19, 16, 30) - walk * 60 + 30, here="woods")[1].startswith("- Now, here: Visit Oriel")


def test_it_wakes_the_agent_once_when_its_time_to_go(tmp_path):
    s, st, gm, agent = make(tmp_path)
    st.add_memory("Visit Oriel", "calendar", due_at=at(19, 16, 30), place="woods")
    walk = places.registry(st, s, None)["woods"].walk_minutes
    assert cal.step(st, s, None, at(19, 15)) is False
    assert cal.step(st, s, None, at(19, 16, 30) - walk * 60 - 1) is False           # not a second early
    assert cal.step(st, s, None, at(19, 16, 30) - walk * 60) is True                # time to set off
    assert cal.walk_minutes(st, s, None, "nowhere-known") == 0.0
    assert cal.step(st, s, None, at(19, 16, 30) - walk * 60 + 60) is False          # once
    st.add_memory("Nap", "calendar", due_at=at(19, 17))                               # no place: woken at its time
    assert cal.step(st, s, None, at(19, 17)) is True


def test_kept_missed_and_weekly(tmp_path):
    s, st, gm, agent = make(tmp_path)
    kept = st.add_memory("Visit Oriel", "calendar", due_at=at(19, 16, 30), place="woods", every=7 * 86400)
    missed = st.add_memory("Help Wren with the vent", "calendar", due_at=at(19, 9), place="junkyard")
    plain = st.add_memory("Think of Marta", "calendar", due_at=at(19, 12))
    st.update_agent(location="woods")
    cal.step(st, s, None, at(19, 16, 40))                                            # there in time
    st.update_agent(location=places.home_key())
    cal.step(st, s, None, at(19, 17, 31))                                            # an hour after: settled
    rows = {m["id"]: m for m in st.memories("calendar", status=None, limit=20)}
    assert rows[kept]["status"] == "open" and rows[kept]["due_at"] == at(26, 16, 30)  # weekly: on to next week
    assert (rows[missed]["status"], rows[missed]["outcome"]) == ("done", "missed")
    assert (rows[plain]["status"], rows[plain]["outcome"]) == ("done", "its time came")
    told = [(e["data"]["text"], e["data"]["outcome"]) for e in reversed(st.events(20)) if e["kind"] == "calendar"]
    assert sorted(told) == [("Help Wren with the vent", "missed"), ("Think of Marta", "its time came"), ("Visit Oriel", "kept")]
    lines = cal.lines(st, s, None, at(19, 17, 32))
    assert "- You missed: Help Wren with the vent (Thursday 19 November, 9:00 am, at the junkyard)" in lines
    assert "- You missed: Help Wren with the vent (Thursday 19 November, 9:00 am, at the junkyard)" not in cal.lines(st, s, None, at(19, 17, 33))  # told once
    assert cal.lines(st, s, None, at(19, 17, 33)) == []                              # next week's is beyond the next few days
    assert cal.lines(st, s, None, at(24, 9))[1].startswith("- Thursday 26 November, 4:30 pm (in 2 days) at the woods: Visit Oriel")


@pytest.mark.asyncio
async def test_the_calendar_reaches_the_agents_turn_and_its_monitor(tmp_path):
    s, st, gm, agent = make(tmp_path)
    st.add_memory("Visit Oriel", "calendar", due_at=time.time() + 3600, place="woods")
    assert "Your calendar (what's coming; it will remind you):" in agent._perception("timer", [])
    st.add_memory("Feed the cat", "calendar", due_at=time.time() + 1)
    agent._wake.clear()
    time.sleep(1.05)
    agent.check()
    assert agent._wake.is_set()


def test_reading_and_saying_times_at_their_edges():
    assert [cal.parse(w, THU) for w in ("Friday 12 am", "Friday 12 pm", "Friday 1 am", "Friday 0:00", "Friday 23:59", "Friday at 9:00",
                                         "  FRIDAY   9:00 ", "Friday 9")] == \
        [at(20, 0), at(20, 12), at(20, 1), at(20, 0), at(20, 23, 59), at(20, 9), at(20, 9), at(20, 9)]
    for bad in ("Friday 13 pm", "Friday 0 am", "Friday 24:00", "Friday 9:60", "Friday at", "at Friday 9:00"):
        assert cal.parse(bad, THU) is None, bad
    assert cal.parse("Thursday 10:00", THU) == at(26, 10) and cal.parse("today 10:00", THU) is None   # its very moment is gone
    assert cal.parse("Thursday 10:01", THU) == at(19, 10, 1) and cal.parse("Wednesday 9:00", THU) == at(25, 9)
    assert datetime.fromtimestamp(cal.parse("Friday 9:30", THU + 17.5)).second == 0                  # on the minute
    assert (cal.say_when(at(20, 0)), cal.say_when(at(20, 12, 5)), cal.say_when(at(20, 23))) == \
        ("Friday 20 November, 12:00 am", "Friday 20 November, 12:05 pm", "Friday 20 November, 11:00 pm")
    assert (cal.clock(at(20, 0, 7)), cal.clock(at(20, 12)), cal.clock(at(20, 11, 59))) == ("12:07 am", "12:00 pm", "11:59 am")
    assert [cal._until(THU + h * 3600, THU) for h in (0.4, 0.6, 1, 2, 14.1)] == \
        ["today, within the hour", "today, in about 1 hour", "today, in about 1 hour", "today, in about 2 hours", "tomorrow"]
    assert cal._until(at(22, 9), THU) == "in 3 days"


def test_the_calendar_at_its_edges(tmp_path):
    import asyncio
    s, st, gm, agent = make(tmp_path)
    r = lambda **a: asyncio.run(T.REGISTRY["note_to_self"][1](agent.ctx, a))
    for args in ({"when": ""}, {"when": "someday"}, {"when": "tomorrow 9:00", "where": "Atlantis"}, {"when": "tomorrow 9:00", "repeat": "daily"}):
        assert r(section="calendar", text="x", **args).followup is True, args
    assert "(you know: " in r(section="calendar", text="x", when="tomorrow 9:00", where="Atlantis").text
    out = r(section="calendar", text="Gather at the woods", when="tomorrow 9:00", where="woods", repeat="")
    assert out.text.endswith(", at the woods") and not out.followup
    tomorrow = date.today() + timedelta(days=1)                                    # the tool reads "tomorrow" from the real clock, so the expected day must too
    assert r(section="calendar", text="Think quietly", when="tomorrow 10:00").text == \
        f"in your calendar: {tomorrow:%A} {tomorrow.day} {tomorrow:%B}, 10:00 am"   # no place
    assert r(section="calendar", text="Sit by the fire", when="tomorrow 11:00").text.endswith(f"{tomorrow:%B}, 11:00 am")
    assert r(section="calendar", text="Gather at the woods", when="tomorrow 9:00").text.startswith("not written: too close to your note")
    rows = {m["text"]: m for m in st.memories("calendar")}
    assert rows["Gather at the woods"]["every"] == 0 and rows["Think quietly"]["place"] == "" and set(rows) == {"Gather at the woods", "Think quietly", "Sit by the fire"}
    st.add_memory("an old note", "todo")
    assert [m["text"] for m in cal.open_items(st)] == ["Gather at the woods", "Think quietly", "Sit by the fire"]   # soonest first, the calendar only


def test_kept_and_settled_on_the_minute(tmp_path):
    s, st, gm, agent = make(tmp_path)
    due = at(19, 16)
    first = st.add_memory("Visit", "calendar", due_at=due, place="woods")
    st.update_agent(location="woods")
    cal.step(st, s, None, due - cal.EARLY)                                          # just in the window: kept
    st.update_agent(location=places.home_key())
    cal.step(st, s, None, due + cal.LATE)                                           # an hour after, to the second: not yet settled
    assert st.memories("calendar", status="open")[0]["id"] == first
    cal.step(st, s, None, due + cal.LATE + 1)
    (ev,) = [e["data"] for e in st.events(10) if e["kind"] == "calendar"]
    assert (ev["id"], ev["outcome"], ev["due_at"], ev["place"]) == (first, "kept", due, "woods")
    late = st.add_memory("Late", "calendar", due_at=due + 7200, place="woods")
    st.update_agent(location="woods")
    cal.step(st, s, None, due + 7200 + cal.LATE + 1)                                # there, but after the window: missed
    assert [e["data"]["outcome"] for e in st.events(10) if e["kind"] == "calendar"][0] == "missed"
    weekly = st.add_memory("Weekly", "calendar", due_at=due + 3 * 86400, place="woods", every=cal.WEEK)
    cal.step(st, s, None, due + 3 * 86400 + 2 * cal.WEEK + cal.LATE + 1)            # weeks went by: the next one to come
    assert [m["due_at"] for m in st.memories("calendar", status="open") if m["id"] == weekly] == [due + 3 * 86400 + 3 * cal.WEEK]
    assert late


def test_what_is_shown_at_its_edges(tmp_path):
    s, st, gm, agent = make(tmp_path)
    walk = places.registry(st, s, None)["woods"].walk_minutes
    due = at(19, 16)
    st.add_memory("Visit", "calendar", due_at=due, place="woods")
    st.add_memory("Edge", "calendar", due_at=THU + cal.AHEAD_DAYS * 86400)
    st.add_memory("Home", "calendar", due_at=at(19, 18), place=places.home_key())
    seen = cal.lines(st, s, None, THU, here=places.home_key())
    assert any(l.startswith("- Thursday 22 November") or "Edge" in l for l in seen)                 # three days to the second: shown
    assert any(l.endswith("at home: Home (#3)") for l in seen)                                      # at home already: no walk
    assert cal.lines(st, s, None, due - walk * 60 - 1, here=places.home_key())[1].startswith("- Thursday 19 November, 4:00 pm")
    assert cal.lines(st, s, None, due - walk * 60, here=places.home_key())[1].startswith("- It's time to set off")
    assert cal.lines(st, s, None, due - cal.EARLY, here="woods")[1] == "- Now, here: Visit (#1, 4:00 pm)"
    st.log("calendar", id=9, text="Gone", due_at=due, place="", outcome="missed")
    assert "- You missed: Gone (Thursday 19 November, 4:00 pm)" in cal.lines(st, s, None, THU)
    st.log("calendar", id=10, text="At home", due_at=due, place=places.home_key(), outcome="missed")
    assert "- You missed: At home (Thursday 19 November, 4:00 pm, at home)" in cal.lines(st, s, None, THU)
    cal.step(st, s, None, at(19, 17) - 2)                                           # the earlier ones have had their wake
    woke = st.add_memory("Wake", "calendar", due_at=at(19, 17))
    assert cal.step(st, s, None, at(19, 17) - 1) is False and cal.step(st, s, None, at(19, 17)) is True
    assert st.meta(f"cal_woke:{woke}:{at(19, 17)}") == "1"


# Issue #4: the calendar reads back the date form it prints ("Friday 20 November, 9:00 am"), so a time copied from what the agent was
# shown is accepted, not refused.

PRINTED = "Friday 20 November, 9:00 am"


def test_the_printed_form_reads_back():
    assert cal.parse(PRINTED, THU) == at(20, 9)


def test_the_printed_form_reads_with_its_small_variations():
    assert cal.parse("Friday 20 November 9:00 am", THU) == at(20, 9)                # no comma
    assert cal.parse("Friday 20 November at 9:00 am", THU) == at(20, 9)             # "at"
    assert cal.parse("Friday 20 November 16:30", THU) == at(20, 16, 30)             # a 24-hour time
    assert cal.parse("Friday, 20 November, 9:00 am", THU) == at(20, 9)              # a comma after the weekday
    assert cal.parse("  FRIDAY 20 november,   9:00 AM ", THU) == at(20, 9)          # case and spaces


def _a_year_of_times():
    base = datetime(2026, 11, 19)
    times = [at(19, 10, 1), at(19, 16, 30), at(19, 23, 59),                         # later today
             datetime(2026, 12, 31, 23, 59).timestamp(), datetime(2027, 1, 1, 0, 0).timestamp(),   # across New Year, midnight
             datetime(2027, 1, 1, 12, 0).timestamp(), datetime(2027, 1, 2, 0, 15).timestamp(),     # noon, 12:xx am
             datetime(2026, 12, 25, 12, 45).timestamp(), datetime(2026, 12, 28, 7, 5).timestamp(),  # 12:xx pm, late December
             datetime(2027, 1, 5, 18, 0).timestamp(), datetime(2027, 11, 18, 23, 0).timestamp(),   # early January, almost a year off
             datetime(2027, 2, 28, 9, 0).timestamp(), datetime(2027, 3, 1, 0, 0).timestamp()]
    hours = (0, 4, 8, 11, 12, 13, 17, 20, 23)
    for i, d in enumerate(range(1, 364, 11)):                                       # every 11 days through the year to come
        day = base + timedelta(days=d)
        times.append(datetime(day.year, day.month, day.day, hours[i % len(hours)], (i * 7) % 60).timestamp())
    return times


def test_what_the_calendar_says_it_reads_back_for_a_year_to_come():
    for t in _a_year_of_times():
        said = cal.say_when(t)
        assert cal.parse(said, THU) == t, (said, datetime.fromtimestamp(t))


def test_a_weekday_that_does_not_match_the_date_is_unreadable():
    assert cal.parse("Saturday 20 November, 9:00 am", THU) is None
    assert cal.parse("Friday 20 November, 9:00 am", THU) == at(20, 9)               # the control: the right weekday reads


def test_a_date_without_a_weekday_with_a_year_or_alone():
    assert cal.parse("20 November, 9:00 am", THU) == at(20, 9)                      # no weekday
    assert cal.parse("Friday 20 November 2026, 9:00 am", THU) == at(20, 9)          # a year
    assert cal.parse("Friday 20 November 2027, 9:00 am", THU) is None               # 20 November 2027 is a Saturday
    assert cal.parse("Saturday 20 November 2027 9:00 am", THU) == datetime(2027, 11, 20, 9, 0).timestamp()
    assert cal.parse("Friday 20 November", THU) == at(20, 8)                        # a date alone: its morning
    assert cal.parse("20 November afternoon", THU) == at(20, 14)                    # a part of the day
    assert cal.parse("Friday 20 November evening", THU) == at(20, 18)


def test_a_date_already_behind_today_is_next_years():
    now = datetime(2026, 12, 30, 10, 0).timestamp()
    assert cal.parse("Friday 1 January, 9:00 am", now) == datetime(2027, 1, 1, 9, 0).timestamp()
    assert cal.parse("Thursday 1 January, 9:00 am", now) is None                    # 1 January 2027 is a Friday


def test_a_date_already_past_or_impossible_is_unreadable():
    assert cal.parse("Thursday 19 November, 9:00 am", THU) is None                  # today, already past
    assert cal.parse("Thursday 19 November, 4:30 pm", THU) == at(19, 16, 30)        # today, still to come
    for bad in ("Wednesday 19 November 2025, 9:00 am", "31 November 9:00", "0 November 9:00", "29 February 2027 9:00",
                "Friday 32 November 9:00"):
        assert cal.parse(bad, THU) is None, bad


def test_an_out_of_range_year_is_unreadable_and_never_raises():
    assert cal.parse("1 January 0001 9:00", THU) is None                            # the printed form, year 1
    assert cal.parse("Monday 1 January 0001, 12:00 am", THU) is None                # 1 January 0001 is a Monday
    assert cal.parse("0001-01-01 09:00", THU) is None                               # the ISO form
    got = cal.parse("31 December 9999, 11:59 pm", THU)                              # the last minute there is: either answer, no raise
    assert got is None or got == datetime(9999, 12, 31, 23, 59).timestamp()


def test_without_a_year_a_date_today_already_past_is_next_years():
    assert cal.parse("19 November, 9:00 am", THU) == datetime(2027, 11, 19, 9, 0).timestamp()          # past today: next year
    assert cal.parse("Friday 19 November, 9:00 am", THU) == datetime(2027, 11, 19, 9, 0).timestamp()   # 19 November 2027 is a Friday
    assert cal.parse("19 November, 4:30 pm", THU) == at(19, 16, 30)                                   # still to come today: today


def test_what_the_calendar_says_it_reads_back_at_the_end_of_the_year_window():
    for t in (datetime(2027, 11, 19, 9, 0), datetime(2027, 11, 19, 9, 59)):        # a year on from THU, just before its moment
        said = cal.say_when(t.timestamp())
        assert cal.parse(said, THU) == t.timestamp(), (said, t)
    now = datetime(2026, 12, 30, 10, 0).timestamp()
    t = datetime(2027, 12, 30, 9, 0)
    said = cal.say_when(t.timestamp())
    assert cal.parse(said, now) == t.timestamp(), (said, t)


def test_without_a_year_29_february_is_the_next_one_within_a_year():
    feb29 = datetime(2028, 2, 29, 9, 0).timestamp()                                 # a Tuesday
    now = datetime(2027, 3, 1, 10, 0).timestamp()                                   # not a leap year; the next 29 February is within a year
    assert cal.parse("Tuesday 29 February, 9:00 am", now) == feb29
    assert cal.parse("29 February", now) == datetime(2028, 2, 29, 8, 0).timestamp() # a date alone: its morning
    said = cal.say_when(feb29)
    assert cal.parse(said, now) == feb29, said                                      # what the calendar prints reads back
    now = datetime(2026, 12, 8, 10, 0).timestamp()                                  # neither 2026 nor 2027 has one; 2028's is over a year away
    assert cal.parse("29 February 9:00", now) is None
    assert cal.parse("29 February 2027 9:00", now) is None                          # an explicit year stays as it was
    assert cal.parse("Tuesday 29 February 2028, 9:00 am", now) == feb29
    now = datetime(2028, 1, 10, 10, 0).timestamp()                                  # a leap year, before the day
    assert cal.parse("29 February, 9:00 am", now) == feb29


ADVERSARIAL = ("Friday20 November 9:00", "Friday 20November 9:00", "Friday 20 November,9:00 am", "Friday 20 November,, 9:00 am",
               "'Friday 20 November, 9:00 am'", "Friday 20 November 9:00 am extra", "Friday 2000000 November 9:00",
               "Friday 20 November 99999 9:00", "1 November " * 1000, "Friday 20 Nov", "Friday 20 November, 13:00 pm", "", "   ")
MUST_NOT_MATCH = ("the 20th", "November", "November 20 9:00", "20 November 9:00 2027", "Friday Friday 20 November",
                  "Friday 20 November, 9:00 am tomorrow", "2026-11-24 09:15 Friday", "Saturday 20 November, 9:00 am",
                  "Friday 20 Novembre 9:00")


def test_untrusted_dates_are_read_quickly_and_never_raise():
    for text in ADVERSARIAL + MUST_NOT_MATCH:
        start = time.perf_counter()
        got = cal.parse(text, THU)
        assert time.perf_counter() - start < 0.05, text[:60]
        assert got is None or isinstance(got, float), text[:60]
    assert [w[:60] for w in ADVERSARIAL if w != "Friday 20 November,9:00 am" and cal.parse(w, THU) is not None] == []
    assert [w for w in MUST_NOT_MATCH if cal.parse(w, THU) is not None] == []


def test_the_tool_takes_the_printed_form_and_shows_it(tmp_path):
    import asyncio
    s, st, gm, agent = make(tmp_path)
    r = lambda **a: asyncio.run(T.REGISTRY["note_to_self"][1](agent.ctx, a))
    day = date.today() + timedelta(days=3)                                          # the tool reads the real clock
    t = datetime(day.year, day.month, day.day, 9, 30).timestamp()
    out = r(section="calendar", text="Meet by the gate", when=cal.say_when(t))
    assert out.text == "in your calendar: " + cal.say_when(t)
    (item,) = st.memories("calendar")
    assert item["due_at"] == t
    refused = r(section="calendar", text="x", when="someday")
    assert refused.text.startswith("error: I can't read 'someday' as a time to come (try ") and refused.followup is True
    assert PRINTED in refused.text
    spec = T.REGISTRY["note_to_self"][0]
    assert PRINTED in spec.parameters["properties"]["when"]["description"]


# Issue #4, unit 2: seen on Ashfall, two calendar entries for one meeting (Saturday 7:40 and 7:50 at the same place, written 44 minutes
# apart) that the near-duplicate check missed because the texts differed. A new entry at the same place, with the same repeat, within an
# hour of an open entry there rewrites that entry instead of adding a second.

def _cal_tool(tmp_path):
    import asyncio
    s, st, gm, agent = make(tmp_path)
    r = lambda **a: asyncio.run(T.REGISTRY["note_to_self"][1](agent.ctx, a))
    day = date.today() + timedelta(days=3)                                          # the tool reads the real clock
    t = datetime(day.year, day.month, day.day, 9, 0).timestamp()
    return st, r, t


def _write(r, text, when, **a):
    return r(section="calendar", text=text, when=cal.say_when(when), **a)


@pytest.mark.parametrize("offset", [600, -600, 3600, -3600],
                         ids=["10_minutes_later", "10_minutes_earlier", "exactly_an_hour_later", "exactly_an_hour_earlier"])
def test_a_new_entry_at_the_same_place_within_an_hour_rewrites_the_open_one(tmp_path, offset):
    st, r, t = _cal_tool(tmp_path)
    assert _write(r, "Meet by the gate", t, where="woods").text == "in your calendar: " + cal.say_when(t) + ", at the woods"
    (first,) = st.memories("calendar", status="open")
    out = _write(r, "Bring the notes along", t + offset, where="woods")
    assert out.text == f"updated your calendar #{first['id']}: " + cal.say_when(t + offset) + ", at the woods"
    (item,) = st.memories("calendar", status=None)
    assert item["id"] == first["id"] and item["status"] == "open"
    assert item["text"] == "Bring the notes along" and item["due_at"] == t + offset
    assert item["place"] == first["place"] and item["every"] == first["every"] == 0


def test_the_ashfall_case_ten_minutes_later_at_home_rewrites_the_entry(tmp_path):
    st, r, t = _cal_tool(tmp_path)
    first = st.add_memory("Talk over the plan", "calendar", due_at=t - 20 * 60, place=places.home_key(), every=0)
    out = _write(r, "Go over the list together", t - 10 * 60, where=places.home_key())
    assert out.text == f"updated your calendar #{first}: " + cal.say_when(t - 10 * 60) + ", at home"
    (item,) = st.memories("calendar", status="open")
    assert (item["id"], item["text"], item["due_at"], item["place"], item["every"]) == \
        (first, "Go over the list together", t - 10 * 60, places.home_key(), 0)


def test_a_weekly_entry_near_a_weekly_one_at_the_same_place_rewrites_it(tmp_path):
    st, r, t = _cal_tool(tmp_path)
    assert _write(r, "Meet by the gate", t, where="woods", repeat="weekly").text.endswith(", every week")
    (first,) = st.memories("calendar", status="open")
    out = _write(r, "Bring the notes along", t + 1800, where="woods", repeat="weekly")
    assert out.text == f"updated your calendar #{first['id']}: " + cal.say_when(t + 1800) + ", at the woods, every week"
    (item,) = st.memories("calendar", status=None)
    assert (item["id"], item["text"], item["due_at"], item["place"], item["every"]) == \
        (first["id"], "Bring the notes along", t + 1800, first["place"], 7 * 86400)


def _two_open(st, out, first_id, text, due):
    assert out.text.startswith("in your calendar: ")
    rows = st.memories("calendar", status="open")
    assert len(rows) == 2
    old = next(m for m in rows if m["id"] == first_id)
    assert old["text"] == "Meet by the gate"
    new = next(m for m in rows if m["id"] != first_id)
    assert new["text"] == text and new["due_at"] == due
    return old, new


def test_no_merge_at_a_different_place(tmp_path):
    st, r, t = _cal_tool(tmp_path)
    _write(r, "Meet by the gate", t, where="woods")
    (first,) = st.memories("calendar", status="open")
    out = _write(r, "Bring the notes along", t + 600, where=places.home_key())
    assert out.text == "in your calendar: " + cal.say_when(t + 600) + ", at home"
    old, _ = _two_open(st, out, first["id"], "Bring the notes along", t + 600)
    assert old["due_at"] == t


@pytest.mark.parametrize("existing,new", [(1, -3600), (-1, 3600), (0, 7200), (0, -7200)],
                         ids=["3601_s_earlier", "3601_s_later", "two_hours_later", "two_hours_earlier"])
def test_no_merge_more_than_an_hour_apart(tmp_path, existing, new):
    st, r, t = _cal_tool(tmp_path)                                                  # the tool takes whole minutes, so the 3601 s side is stored directly
    first = st.add_memory("Meet by the gate", "calendar", due_at=t + existing, place="woods", every=0)
    out = _write(r, "Bring the notes along", t + new, where="woods")
    assert out.text == "in your calendar: " + cal.say_when(t + new) + ", at the woods"
    old, added = _two_open(st, out, first, "Bring the notes along", t + new)
    assert old["due_at"] == t + existing and added["place"] == old["place"] == "woods"   # the same place: only the time keeps them apart


def test_no_merge_without_a_place(tmp_path):
    st, r, t = _cal_tool(tmp_path)
    _write(r, "Meet by the gate", t)
    (first,) = st.memories("calendar", status="open")
    assert first["place"] == ""
    out = _write(r, "Bring the notes along", t + 600)
    assert out.text == "in your calendar: " + cal.say_when(t + 600)
    old, _ = _two_open(st, out, first["id"], "Bring the notes along", t + 600)
    assert old["due_at"] == t


@pytest.mark.parametrize("first_repeat,second_repeat", [("weekly", None), (None, "weekly")])
def test_no_merge_when_the_repeat_differs(tmp_path, first_repeat, second_repeat):
    st, r, t = _cal_tool(tmp_path)
    _write(r, "Meet by the gate", t, where="woods", **({"repeat": first_repeat} if first_repeat else {}))
    (first,) = st.memories("calendar", status="open")
    out = _write(r, "Bring the notes along", t + 600, where="woods", **({"repeat": second_repeat} if second_repeat else {}))
    assert out.text == "in your calendar: " + cal.say_when(t + 600) + ", at the woods" + (", every week" if second_repeat else "")
    old, new = _two_open(st, out, first["id"], "Bring the notes along", t + 600)
    assert old["due_at"] == t and old["every"] == (7 * 86400 if first_repeat else 0)
    assert new["every"] == (7 * 86400 if second_repeat else 0)


def test_no_merge_with_a_closed_entry_at_the_place(tmp_path):
    st, r, t = _cal_tool(tmp_path)
    _write(r, "Meet by the gate", t, where="woods")
    (first,) = st.memories("calendar", status="open")
    st.resolve_memory(first["id"], "called off")
    out = _write(r, "Bring the notes along", t + 600, where="woods")
    assert out.text == "in your calendar: " + cal.say_when(t + 600) + ", at the woods"
    (new,) = st.memories("calendar", status="open")
    assert new["id"] != first["id"] and new["text"] == "Bring the notes along" and new["due_at"] == t + 600
    closed = next(m for m in st.memories("calendar", status=None) if m["id"] == first["id"])
    assert closed["text"] == "Meet by the gate" and closed["due_at"] == t and closed["status"] != "open"


def test_a_would_be_merge_with_stat_numbers_is_refused_and_the_entry_kept(tmp_path):
    st, r, t = _cal_tool(tmp_path)
    _write(r, "Meet by the gate", t, where="woods")
    (first,) = st.memories("calendar", status="open")
    out = _write(r, "energy at 0.5 now, rest before we meet", t + 600, where="woods")
    assert out.text == "not written: don't write your stats' numbers in notes - your stats are already tracked for you"
    (item,) = st.memories("calendar", status=None)
    assert (item["id"], item["text"], item["due_at"], item["status"]) == (first["id"], "Meet by the gate", t, "open")


# U2-D4: when several open entries at the place qualify, the one nearest in time to the new entry is rewritten and the others are left
# as they were. The cases put the nearer one on each side of the new time and in each order of writing, so picking the first, the last,
# the earliest, the latest or the farthest qualifying entry each fails at least one of them.
@pytest.mark.parametrize("far,near,near_first", [(-3000, 1200, False), (-3000, 1200, True), (2400, -600, False), (2400, -600, True)],
                         ids=["near_later_far_written_first", "near_later_near_written_first",
                              "near_earlier_far_written_first", "near_earlier_near_written_first"])
def test_of_several_qualifying_entries_the_nearest_in_time_is_rewritten(tmp_path, far, near, near_first):
    st, r, t = _cal_tool(tmp_path)
    add = lambda text, off: st.add_memory(text, "calendar", due_at=t + off, place="woods", every=0)
    if near_first:
        near_id = add("Look over the schedule", near)
        far_id = add("Sit and wait a while", far)
    else:
        far_id = add("Sit and wait a while", far)
        near_id = add("Look over the schedule", near)
    out = _write(r, "Bring the notes along", t, where="woods")
    assert out.text == f"updated your calendar #{near_id}: " + cal.say_when(t) + ", at the woods"
    rows = {m["id"]: m for m in st.memories("calendar", status=None)}
    assert sorted(rows) == sorted([near_id, far_id])
    assert (rows[near_id]["text"], rows[near_id]["due_at"], rows[near_id]["status"], rows[near_id]["place"]) == \
        ("Bring the notes along", t, "open", "woods")
    assert (rows[far_id]["text"], rows[far_id]["due_at"], rows[far_id]["status"], rows[far_id]["place"], rows[far_id]["every"]) == \
        ("Sit and wait a while", t + far, "open", "woods", 0)


# U2-D5: an open calendar entry at the place with no time is never rewritten and does not make the tool fail.
def test_a_timeless_entry_at_the_same_place_is_never_rewritten(tmp_path):
    st, r, t = _cal_tool(tmp_path)
    timeless = st.add_memory("Think it all through", "calendar", place="woods")
    out = _write(r, "Bring the notes along", t, where="woods")
    assert out.text == "in your calendar: " + cal.say_when(t) + ", at the woods"
    rows = {m["id"]: m for m in st.memories("calendar", status=None)}
    assert len(rows) == 2 and timeless in rows
    assert (rows[timeless]["text"], rows[timeless]["due_at"], rows[timeless]["status"], rows[timeless]["place"]) == \
        ("Think it all through", None, "open", "woods")
    (added,) = [m for i, m in rows.items() if i != timeless]
    assert (added["text"], added["due_at"], added["status"], added["place"], added["every"]) == \
        ("Bring the notes along", t, "open", "woods", 0)


@pytest.mark.parametrize("timeless_first", [True, False], ids=["timeless_written_first", "timed_written_first"])
def test_with_a_timeless_entry_and_a_qualifying_timed_one_the_timed_one_is_rewritten(tmp_path, timeless_first):
    st, r, t = _cal_tool(tmp_path)
    timed_add = lambda: st.add_memory("Look over the schedule", "calendar", due_at=t + 1200, place="woods", every=0)
    timeless_add = lambda: st.add_memory("Think it all through", "calendar", place="woods")
    if timeless_first:
        timeless, timed = timeless_add(), timed_add()
    else:
        timed, timeless = timed_add(), timeless_add()
    out = _write(r, "Bring the notes along", t, where="woods")
    assert out.text == f"updated your calendar #{timed}: " + cal.say_when(t) + ", at the woods"
    rows = {m["id"]: m for m in st.memories("calendar", status=None)}
    assert sorted(rows) == sorted([timed, timeless])
    assert (rows[timed]["text"], rows[timed]["due_at"], rows[timed]["status"]) == ("Bring the notes along", t, "open")
    assert (rows[timeless]["text"], rows[timeless]["due_at"], rows[timeless]["status"], rows[timeless]["place"]) == \
        ("Think it all through", None, "open", "woods")
