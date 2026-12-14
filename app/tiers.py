"""An agent's own turns on the large tier (docs/DESIGN-model-tiers.md, "Large turns"): a few a day, chosen by facts the engine can see
without a model. Most turns stay small; the one after a night's sleep, after a program was turned down, after something major happened,
or with a plan a module says is stuck, is worth more. Each reason is used once (a waking, a refusal, a happening; a stuck plan once a
day), within the day's cap and the large tier's share of the budget."""
import json
from datetime import date

from . import modules
from .llm import router

NIGHT_HOURS = 3           # a sleep at least this long, slept through, is a night; a nap or a broken night isn't the day's start


def _used(state) -> list:
    """The reasons already used today."""
    try:
        d = json.loads(state.meta("large_turns") or "{}")
    except ValueError:
        return []
    return list(d.get("keys") or []) if isinstance(d, dict) and d.get("day") == date.today().isoformat() else []


def reason(state) -> tuple[str, str] | None:
    """(a key for it, why in a few words) if this turn has a reason to be a large one, the first that holds; None if it has none."""
    used = _used(state)
    woke = next(iter(state.events_of(["woke"], 1)), None)
    if woke and woke["data"].get("hours", 0) >= NIGHT_HOURS and not woke["data"].get("early") \
            and str(woke["id"]) != (state.meta("large_woke") or ""):
        return f"woke:{woke['id']}", "the first turn of the day"
    if (state.meta("program_refused") or "") not in ("", "0"):
        return "program", "a program was turned down"
    big = next((h for h in state.events_of(["happening"], 5) if h["data"].get("severity") == "major"), None)
    if big and str(big["id"]) != (state.meta("large_happening") or ""):
        return f"happening:{big['id']}", "something big happened"
    for p in modules.plans(state):
        key = f"stuck:{p['module']}:{p['id']}"
        if p["stuck"] and p["status"] == "active" and key not in used:
            return key, f"stuck on {p['name']}"
    return None


def turn(state, settings, backend) -> tuple[str, str, str]:
    """(tier, key, why) for the turn about to start: large only with a large tier that is on today, a reason, room under the day's cap
    of such turns, and room in the large tier's share of the budget. A turn keeps its tier from its first call to its last."""
    if router.pick(backend, "turn", "large")[1] != "large" or len(_used(state)) >= settings.large_turns_per_day:
        return "small", "", ""
    found = reason(state)
    if not found or not state.large_room():
        return "small", "", ""
    return "large", found[0], found[1]


def claim(state, key: str) -> None:
    """A large turn was had for this reason: it counts toward the day's, and the reason is spent."""
    state.set_meta(large_turns=json.dumps({"day": date.today().isoformat(), "keys": _used(state) + [key]}))
    kind, _, ref = key.partition(":")
    if kind == "woke":
        state.set_meta(large_woke=ref)
    elif kind == "happening":
        state.set_meta(large_happening=ref)
    elif kind == "program":
        state.set_meta(program_refused="0")
