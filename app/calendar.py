"""The calendar (the owner, 2026-11-19; docs/DESIGN-calendar.md): a section of the agent's journal for commitments with a time, the
promises a to-do can't keep. An agent carried "Thursday at half past four" at a neighbour's as a to-do for weeks, restating it every wake and
keeping it on the wrong day. A commitment has a time (the engine reads "Thursday 16:30", so the model does no date sums), maybe a place
and a weekly repeat. The agent sees what is coming in the next few days, with when to set off; it is woken when it's time to go; and an
hour after, the engine says whether it was kept (it was at the place in time), missed, or simply came. A weekly one moves on a week.

A commitment may be *with* someone the agent has met (docs/DESIGN-together.md): a meeting. Nothing is written into the other's
calendar (it is their mind); their own entry with this agent on the same day makes the two one meeting, and each side's is settled
from where the two were: met (they were together in its time), stood_up (the agent came and the other didn't), missed, or called off.
"""
import re
import time
from datetime import datetime, timedelta

from . import others
from . import places
from . import world_pack

DAYS = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december")
PARTS = {"morning": (8, 0), "noon": (12, 0), "midday": (12, 0), "afternoon": (14, 0), "evening": (18, 0), "night": (21, 0)}
WEEK = 7 * 86400
AHEAD_DAYS = 3                  # how far ahead the agent is shown
EARLY, LATE = 30 * 60, 60 * 60  # at the place from half an hour before to an hour after: kept; an hour after, it is settled
RECORD_EVENTS = 500             # how far back the count of meetings with someone looks
EVERYONE = "everyone"           # who an entry open to all is with (hosting: DESIGN-together.md, "Open to everyone")
CLOSE = 60 * 60                 # a new entry at the same place, with the same person and repeat, this near an open one rewrites it


def parse(text: str, now: float) -> float | None:
    """When a commitment is, read from words: "Thursday 16:30", "tomorrow morning", "Friday 4:30 pm", "2026-11-24 09:15", "today noon",
    or the form the calendar shows, "Friday 20 November, 9:00 am" (weekday and year optional; without a year, this year's if it exists
    and is still to come, else next year's). A day alone is its morning. None if it can't be read, is already past, its weekday isn't
    its date's, or the date is impossible (such as 29 February 2027)."""
    t = " ".join(str(text or "").lower().replace(" at ", " ").split())
    m = re.fullmatch(rf"(today|tomorrow|{'|'.join(DAYS)}|\d{{4}}-\d{{2}}-\d{{2}}"
                     rf"|(?:({'|'.join(DAYS)}),? )?(\d{{1,2}}) ({'|'.join(MONTHS)})(?: (\d{{4}}))?,?)"
                     r"(?: (\d{1,2})(?::(\d{2}))? ?(am|pm)?| (morning|noon|midday|afternoon|evening|night))?", t)
    if not m:
        return None
    day, weekday, date, month, year, hour, minute, half, part = m.groups()
    if part:
        hour, minute = PARTS[part]
    elif hour is None:
        hour, minute = PARTS["morning"]
    else:
        hour, minute = int(hour), int(minute or 0)
        if half:
            if not 1 <= hour <= 12:
                return None
            hour = hour % 12 + (12 if half == "pm" else 0)
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        return None
    today = datetime.fromtimestamp(now).replace(hour=hour, minute=minute, second=0, microsecond=0)
    if day == "today":
        when = today
    elif day == "tomorrow":
        when = today + timedelta(days=1)
    elif day in DAYS:
        when = today + timedelta(days=(DAYS.index(day) - today.weekday()) % 7)
        if when.timestamp() <= now:
            when += timedelta(days=7)                     # that day's time has gone this week: next week's
    elif date:
        month_no, date_no = MONTHS.index(month) + 1, int(date)
        found = _dated(today, int(year) if year else today.year, month_no, date_no)
        if not year and (found is None or found.timestamp() <= now):
            found = _dated(today, today.year + 1, month_no, date_no)  # without a year: this year's if it is to come, else next year's
        if found is None:
            return None
        when = found
        if weekday and DAYS.index(weekday) != when.weekday():
            return None
    else:
        try:
            when = datetime.strptime(day, "%Y-%m-%d").replace(hour=hour, minute=minute)
        except ValueError:
            return None
    try:                                                  # a year the clock can't reach (1, or 9999 east of UTC) is unreadable
        return when.timestamp() if when.timestamp() > now else None
    except (ValueError, OverflowError):
        return None


def _dated(today: datetime, year: int, month: int, day: int) -> datetime | None:
    """That day of that year at today's time, or None if the year has no such day (29 February outside a leap year)."""
    try:
        return today.replace(year=year, month=month, day=day)
    except ValueError:
        return None


def say_when(ts: float) -> str:
    """"Thursday 19 November, 4:30 pm"."""
    d = datetime.fromtimestamp(ts)
    return f"{d:%A} {d.day} {d:%B}, {d.hour % 12 or 12}:{d:%M} {'am' if d.hour < 12 else 'pm'}"


def clock(ts: float) -> str:
    d = datetime.fromtimestamp(ts)
    return f"{d.hour % 12 or 12}:{d:%M} {'am' if d.hour < 12 else 'pm'}"


def _until(ts: float, now: float) -> str:
    days = (datetime.fromtimestamp(ts).date() - datetime.fromtimestamp(now).date()).days
    if days == 0:
        hours = round((ts - now) / 3600)
        return f"today, in about {hours} hour{'' if hours == 1 else 's'}" if hours >= 1 else "today, within the hour"
    return "tomorrow" if days == 1 else f"in {days} days"


def _where(place: str) -> str:
    return f" at {places.label(place)}" if place else ""


def walk_minutes(state, settings, library, place: str) -> float:
    """How long the walk there is (nothing from where the agent is already)."""
    if not place or places.present_at(state) == place:
        return 0.0
    rec = places.registry(state, settings, library).get(place)
    return float(rec.walk_minutes if rec else 0)


def at_words(place: str) -> str:
    """", at the ruins", ", at home", or nothing."""
    if not place:
        return ""
    return ", at home" if place == places.home_key() else f", {places.label(place)}".replace(", the", ", at the")


def told(m: dict) -> str:
    """A commitment as it is told to someone: when, where, what."""
    return f"{say_when(m['due_at'])}{at_words(m['place'])}: {m['text']}"


def together(state, person: str) -> bool:
    """Is the agent with `person` (another agent, or a character) just now?"""
    here = places.present_at(state)
    return bool(here) and (any(person in (a.identity.name, EVERYONE) for a in others.here(here))
                           or any(person in (c["name"], EVERYONE) for c in places.company_at(state, here)))


def came(state) -> str:
    """Who has come to something open to everyone, where the agent is: their names, or that no one has yet."""
    here = places.present_at(state)
    names = [a.identity.name for a in others.here(here)] + [c["name"] for c in places.company_at(state, here)]
    return f"{', '.join(names)} {'is' if len(names) == 1 else 'are'} here" if names else "no one has come yet"


def linked(state, m: dict) -> bool | None:
    """Has the one a meeting is with put down one of their own with this agent on the same day? None for someone with no calendar."""
    other = others.named(m["person"])
    if other is None:
        return None
    me, day = world_pack.active().agent.name, datetime.fromtimestamp(m["due_at"]).date()
    return any(o["person"] == me and o["due_at"] is not None and datetime.fromtimestamp(o["due_at"]).date() == day
               for o in open_items(other.state))


SETTLED = (("met", "kept"), ("stood_up", "they didn't come to"), ("missed", "you missed"))


def record(state, person: str) -> str:
    """How the agent's meetings with `person` have gone, as counts (called off ones aside); nothing if there were none."""
    n = dict.fromkeys((o for o, _ in SETTLED), 0)
    for e in state.events_of(("calendar",), limit=RECORD_EVENTS):
        if person != EVERYONE and e["data"].get("with") == person and e["data"].get("outcome") in n:
            n[e["data"]["outcome"]] += 1
    parts = [f"{n[o]} {words}" for o, words in SETTLED if n[o]]
    return f"Meetings with {person}: {', '.join(parts)}." if parts else ""


def call_off(state, m: dict, why: str = "") -> str:
    """The agent crosses out a meeting before it was met: settled as called off, and the other is told, in person if they are here (as
    words in the talk), else by the world's post (a character is told nothing). What became of telling them, for the tool's answer."""
    person = m["person"]
    state.log("calendar", id=m["id"], text=m["text"], due_at=m["due_at"], place=m["place"], outcome="called_off", **{"with": person})
    state.resolve_memory(m["id"], "called off" + (f": {why}" if why else ""))
    other = others.named(person)
    if other is None:
        return ""
    if tell(state, other, m, off=True):
        return f"; {person} is here and saw you cross it out"
    me = world_pack.active().agent.name
    others.post(state, other, f"(Word from {me}: {say_when(m['due_at'])}{at_words(m['place'])}, is off: {m['text']})", None)
    return f"; word of it goes to {person} by the post"


def tell(state, other, m: dict, off: bool = False) -> bool:
    """A meeting put down (or crossed out) before the one it is with: they see it, as words in the talk, if they are here."""
    if not together(state, other.identity.name):
        return False
    me, words = world_pack.active().agent.name, told(m)
    state.log("put_down", to_name=other.identity.name, text=words, off=off)
    with other.acting():
        other.state.log("saw_put_down", sender=me, text=words, off=off)
    return True


def open_items(state) -> list[dict]:
    return sorted(state.memories("calendar", status="open", limit=200), key=lambda m: m["due_at"] or 0)


def lines(state, settings, library, now: float | None = None, here: str | None = None) -> list[str]:
    """What the agent is shown: what it missed (once), what is due now, and what is coming in the next few days."""
    now, out = now or time.time(), []
    here = here if here is not None else places.present_at(state)
    for e in state.events(50):
        d = e["data"]
        if e["kind"] == "calendar" and d.get("outcome") == "missed" and not state.meta(f"cal_told:{e['id']}"):
            state.set_meta(**{f"cal_told:{e['id']}": "1"})
            out.append(f"- You missed: {d['text']} ({say_when(d['due_at'])}{', ' + places.label(d['place']) if d.get('place') else ''})"
                       .replace(", the", ", at the").replace(", home", ", at home"))
        if e["kind"] == "calendar" and d.get("outcome") == "stood_up" and not state.meta(f"cal_told:{e['id']}"):
            state.set_meta(**{f"cal_told:{e['id']}": "1"})
            who = "No one came" if d["with"] == EVERYONE else f"{d['with']} didn't come"
            out.append(f"- {who}: {d['text']} ({say_when(d['due_at'])}{at_words(d.get('place') or '')})")
    for m in open_items(state):
        due = m["due_at"]
        if due is None or due - now > AHEAD_DAYS * 86400:
            continue
        walk, who = walk_minutes(state, settings, library, m["place"]), m["person"]
        go = due - walk * 60
        if m["place"] and here == m["place"] and now >= due - EARLY:
            with_ = (f", open to everyone: {came(state)}" if who == EVERYONE else
                     f", with {who}, who {'is here' if together(state, who) else 'has not come'}" if who else "")
            out.append(f"- Now, here: {m['text']} (#{m['id']}, {clock(due)}{with_})")
        elif now >= go:
            out.append(f"- It's time to set off: {m['text']}{_where(m['place'])}, at {clock(due)} (#{m['id']}{', with ' + who if who else ''})")
        else:
            leave = f"; a {round(walk)}-minute walk: set off by {clock(go)}" if walk else ""
            link = {None: "", True: f"; {who} has put it down too", False: f"; {who} hasn't put it down, that you know of"}[
                linked(state, m) if who and who != EVERYONE else None]
            with_ = ", open to everyone" if who == EVERYONE else " with " + who if who else ""
            out.append(f"- {say_when(due)} ({_until(due, now)}){_where(m['place'])}{with_}: {m['text']} "
                       f"(#{m['id']}{leave}{link})")
    return ["Your calendar (what's coming; it will remind you):"] + out if out else []


def step(state, settings, library, now: float | None = None) -> bool:
    """The monitor's look at the calendar (cheap, no model): note whether the agent is where a commitment is while it's due, settle the
    ones an hour past, and say whether it's time to wake the agent for one (once each)."""
    now, wake = now or time.time(), False
    here = places.present_at(state)
    for m in open_items(state):
        due, key = m["due_at"], f"{m['id']}:{m['due_at']}"
        if due is None:
            continue
        person = m["person"]
        if due - EARLY <= now <= due + LATE and (not m["place"] or here == m["place"]):
            if m["place"]:
                state.set_meta(**{f"cal_kept:{key}": "1"})
            if person and not state.meta(f"cal_met:{key}") and together(state, person):
                state.set_meta(**{f"cal_met:{key}": "1"})           # the two are together in its time: the meeting has come
                wake = True
                if other := others.named(person):
                    other.request_wake()
        if now > due + LATE:
            outcome = ("kept" if state.meta(f"cal_kept:{key}") else "missed") if m["place"] else "its time came"
            if person and state.meta(f"cal_met:{key}"):
                outcome = "met"
            elif person and outcome == "kept":
                outcome = "stood_up"
            state.log("calendar", id=m["id"], text=m["text"], due_at=due, place=m["place"], outcome=outcome,
                      **({"with": person} if person else {}))
            if m["every"]:
                nxt = due
                while nxt <= now:
                    nxt += m["every"]
                state.update_memory_due(m["id"], nxt)
            else:
                state.resolve_memory(m["id"], outcome)
            continue
        go = due - walk_minutes(state, settings, library, m["place"]) * 60
        if now >= go and not state.meta(f"cal_woke:{key}"):
            state.set_meta(**{f"cal_woke:{key}": "1"})
            wake = True
    return wake
