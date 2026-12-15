"""Going somewhere nobody has named (docs/DESIGN-invented-places.md, "Striking out").

An agent can't make a place real by naming it (invented_places.py: the name must be in a character's own words). It can say which
way it goes from somewhere it knows: "north of the woods", "past the junkyard". That records a heard-of place known only by where
it lies; what is there is the world's to design on arrival, as for a place a character spoke of. One new way a day, within the
world's room for places; the same way is always the same place.
"""
import random
import re
import time

from . import invented_places as invented
from . import place_kinds as kinds
from . import places

PER_DAY = 1                    # new places struck out for in a day
FURTHER = (10, 20)             # minutes of walking beyond the place it lies past
BY = "the lie of the land"     # who "said" it: no one did
COMPASS = ("north", "south", "east", "west", "northeast", "northwest", "southeast", "southwest")
BEYOND = "beyond"
WAY = re.compile(r"^(?:somewhere |further |farther |out |off )?(north|south|east|west|north-?east|north-?west|south-?east|south-?west|past|beyond)"
                 r"(?: (?:of|past|beyond|from))? (.+)$", re.I)
TOO_MANY = "you've struck out somewhere new once today already; go there first, or try another way tomorrow"
NO_ROOM = "there's nowhere new to find out that way just now"


def parse(state, library, text) -> tuple[str, str] | None:
    """(which way, the known place it is from) if `text` is a direction from somewhere the agent knows; else None."""
    m = WAY.match(" ".join(str(text or "").split()))
    if not m:
        return None
    way = m.group(1).lower().replace("-", "")
    base = _known(state, library, m.group(2))
    return (BEYOND if way in ("past", BEYOND) else way, base) if base else None


def _known(state, library, name: str) -> str | None:
    """The place of exactly that name (a place struck out to before, by its whole name; else as go_to finds one)."""
    q = name.strip().lower()
    return next((r["key"] for r in state.place_rows() if r["key"].lower() == q and r["status"] in invented.ACTIVE), None) \
        or places.find(state, library, name)


def key(way: str, base: str) -> str:
    """What such a place is called until the world says more: where it lies ("north of the woods", "beyond the junkyard")."""
    return f"{BEYOND} {places.label(base)}" if way == BEYOND else f"{way} of {places.label(base)}"


def strike_out(state, settings, library, way: str, base: str, now: float | None = None, rng: random.Random | None = None) -> tuple[dict | None, str]:
    """The place that lies `way` of `base`, recorded as heard-of the first time: (its record, "") or (None, why not)."""
    now, rng, name = now or time.time(), rng or random.Random(), key(way, base)
    if known := state.place_row(name):
        return (known, "") if known["status"] in invented.ACTIVE else (None, NO_ROOM)       # removed by the owner: not brought back
    rows = state.place_rows()
    if sum(r["status"] in invented.ACTIVE for r in rows) >= state.s.invented_places_max:
        return None, NO_ROOM
    if sum(r["created_at"] > now - invented.DAY and any(m["by"] == BY for m in r["mentions"]) for r in rows) >= PER_DAY:
        return None, TOO_MANY
    record = places.registry(state, settings, library).get(base)
    walk = min(invented.WALK_CAP, round((record.walk_minutes if record else 0) + rng.uniform(*FURTHER)))
    kind = kinds.guess(name)
    hours = kinds.hours_for(kind)
    mention = {"by": BY, "there": f"somewhere {name} that no one has spoken of", "items": [], "ts": now}
    rec = state.add_place(name, name, aliases=[], kind=kind, mentions=[mention], created_at=now, heard_at=now, distance="far",
                          walk_minutes=walk, hours=list(hours) if hours else None, daylight_only=int(not hours))
    state.log("struck_out", place=name, way=way, **{"from": base})
    return rec, ""
