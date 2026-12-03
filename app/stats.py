"""The agent's stats (docs/DESIGN-world-packs.md, phase 3): the needs a world declares in its pack's stats.json, not two the engine knows.

Each stat says where it starts, how it changes an hour (and asleep, resting or at work), when it raises an alert, which way is good, how
low a value counts as "low" (so the world spares it), and what restores it: `eat` (food, or a plain meal), `rest`, `sleep`. The engine
keeps every declared stat in the `stats` table, decays them, raises their alerts, and shows them; `state.agent()` still carries each by
name (`a["hunger"]`), and `state.update_agent(hunger=...)` still sets it. Code that needs a role asks for it (`restored_by("eat")`,
`tiring()`) rather than naming a stat.
"""
from . import world_pack


def declared(settings=None) -> dict:
    """{name: definition} for the world's stats, with any overrides the settings carry (`Settings.stats`, for tests and tuning: one
    that names a stat the world hasn't adds it)."""
    base = (world_pack.load(settings) if settings is not None else world_pack.active()).data("stats")
    over = getattr(settings, "stats", None) or {}
    return {name: {**base.get(name, {}), **over.get(name, {})} for name in {**base, **over}}


def restored_by(action: str, settings=None) -> list[str]:
    """The stats an action restores: `eat` (food), `rest`, `sleep`."""
    return [n for n, d in declared(settings).items() if action in d.get("restored_by", ())]


DEFAULT_STAMINA = 2_500_000 # tokens a full bar of the tiring stat holds, unless the agent or the world says (docs/DESIGN-stamina.md)


def stamina(state) -> int:
    """How many tokens a full bar of the agent's tiring stat holds: its own (world.json), else the stat's (stats.json), else the default."""
    t = tiring(state.s)
    return state.identity().stamina or (declared(state.s)[t].get("stamina") if t else None) or DEFAULT_STAMINA


def spend(state, tokens: int) -> None:
    """A call's tokens tire the agent who made it: its tiring stat moves toward its bad side by tokens / stamina (never past its floor)."""
    t = tiring(state.s)
    if not t or tokens <= 0:
        return
    d, a = declared(state.s)[t], state.agent()
    state.update_agent(**{t: bounded(d, a[t] - good_sign(d) * tokens / stamina(state))})


def tiring(settings=None) -> str | None:
    """The stat that work wears down and that tiredness reads (the one marked `tires`), if the world has one."""
    return next((n for n, d in declared(settings).items() if d.get("tires")), None)


def good_sign(d: dict) -> int:
    """+1 when more of this stat is better (energy), -1 when less is (hunger)."""
    return 1 if d.get("good", "high") == "high" else -1


def is_low(d: dict, value: float) -> bool:
    """On the stat's bad side, past its `low_at` (the world doesn't make it worse)."""
    if "low_at" not in d:
        return False
    return value <= d["low_at"] if good_sign(d) > 0 else value >= d["low_at"]


def alerting(d: dict, value: float) -> bool:
    a = d.get("alert") or {}
    return ("above" in a and value >= a["above"]) or ("below" in a and value <= a["below"])


def rate(d: dict, activity: str, working: bool, away: bool = False) -> float:
    """How fast a stat changes an hour, given what the agent is doing (and, with `away_per_hour` or asleep, whether it is out of its home)."""
    r = d["away_per_hour"] if away and "away_per_hour" in d else d.get("per_hour", 0.0)
    if activity == "sleeping":
        r = asleep_rate(d, away) if "asleep_per_hour" in d or (away and "asleep_away_per_hour" in d) else r * d.get("asleep_factor", 1)
    elif activity == "resting" and "resting_per_hour" in d:
        r = d["resting_per_hour"]
    if working:
        r += d.get("working_per_hour", 0.0)
    return r


AWAY_SLEEP = 0.5            # away from home, the tiring stat recovers at this share of its asleep rate unless it says (`asleep_away_per_hour`)


def asleep_rate(d: dict, away: bool) -> float:
    """A stat's rate an hour asleep: `asleep_per_hour`, or away from home its `asleep_away_per_hour` (the tiring stat, without one, at
    AWAY_SLEEP of its asleep rate: a rough night out of one's own bed). 0 if it has none."""
    if away and "asleep_away_per_hour" in d:
        return d["asleep_away_per_hour"]
    r = d.get("asleep_per_hour", 0.0)
    return r * AWAY_SLEEP if away and d.get("tires") else r


def low(state) -> bool:
    """Whether any of the agent's stats is on its low side."""
    a = state.agent()
    return any(is_low(d, a[n]) for n, d in declared(state.s).items() if n in a)


def bounded(d: dict, value: float) -> float:
    """Within what the world may push a stat to (`floor`, `ceiling`) and 0..1."""
    return max(d.get("floor", 0.0), min(d.get("ceiling", 1.0), value))


def line(state) -> str:
    """The stats for a prompt: "hunger 0.2, energy 0.9"."""
    a = state.agent()
    return ", ".join(f"{d.get('label', n)} {a[n]:.1f}" for n, d in declared(state.s).items() if n in a)


def prompt_line(state) -> str:
    """The stats for the agent's own prompt: "hunger 0.20 (1=starving), energy 0.90 (0=exhausted; you feel wide awake)"."""
    a, t = state.agent(), tiring(state.s)
    def note(n, d):
        bits = ([d["scale"]] if d.get("scale") else []) + ([f"you feel {how_tired(state)}"] if n == t else [])
        return f" ({'; '.join(bits)})" if bits else ""
    return ", ".join(f"{d.get('label', n)} {a[n]:.2f}{note(n, d)}" for n, d in declared(state.s).items() if n in a)


WIDE_AWAKE = 0.55          # the tiring stat from here up feels wide awake; below `tired_below`, tired; within EXHAUSTED of its floor, exhausted
EXHAUSTED = 0.02


def how_tired(state) -> str | None:
    """How the agent feels, in words, from its tiring stat (None if the world has none)."""
    t = tiring(state.s)
    if not t:
        return None
    d, v = declared(state.s)[t], state.agent()[t]
    rested = v if good_sign(d) > 0 else 1 - v
    if exhausted(state):
        return "exhausted"
    return "tired" if tired(state) else "a little tired" if rested < WIDE_AWAKE else "wide awake"


def exhausted(state) -> bool:
    """At the end of what it can spend: the tiring stat within EXHAUSTED of its floor (DESIGN-stamina.md)."""
    t = tiring(state.s)
    if not t:
        return False
    d, v = declared(state.s)[t], state.agent()[t]
    end = d.get("floor", 0.0) if good_sign(d) > 0 else d.get("ceiling", 1.0)
    return round(abs(v - end), 9) <= EXHAUSTED


def tiredness(state) -> float:
    """The tiring stat's value (1.0 if the world has none), for the work dice."""
    t = tiring(state.s)
    return state.agent()[t] if t else 1.0


def tired(state, value: float | None = None) -> bool:
    """Whether the agent is too tired to work well (the tiring stat below its `tired_below`)."""
    t = tiring(state.s)
    if not t:
        return False
    return (tiredness(state) if value is None else value) < declared(state.s)[t].get("tired_below", 0.0)


def values(state) -> dict:
    """{name: value} for every stat."""
    a = state.agent()
    return {n: a[n] for n in declared(state.s) if n in a}
