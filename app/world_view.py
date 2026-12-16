"""The world view's data (docs/DESIGN-world-view.md): everything the browser needs to draw the parchment map, in one read-only call.

The map's land is invented in the browser from a world seed (made once, kept in meta) around the engine's own place spots (worldmap.py).
This adds what the drawing needs beyond `/map`: the seed, which places lie by water (so the coast comes close to them), how often the agent has
been to each and since when, the walk in progress with its times, and the hour, season and weather.
"""
import random
import re
from functools import lru_cache
import time
from datetime import datetime

from . import finds
from . import layouts
from . import modules
from . import places
from . import worldmap
from . import stats as stats_mod
from . import world_pack

def coastal() -> re.Pattern:
    """What makes a place by the water, in the world's words (the pack's scene.json `coastal_words`)."""
    return _coastal(tuple(world_pack.active().data("scene").get("coastal_words", ("sea",))))


@lru_cache(maxsize=8)
def _coastal(words: tuple) -> re.Pattern:
    return re.compile(r"\b(" + "|".join(words) + r")\b", re.I)


def seed(state) -> int:
    """The world's seed: made once, then the same forever, so the map always draws the same land. It is the world's, kept by its
    first agent (looks.keeper), whoever asks: another agent's own seed from before is never used."""
    from . import looks
    state = looks.keeper(state)
    have = state.meta("world_seed")
    if have:
        return int(have)
    new = random.randint(1, 999_999)
    state.set_meta(world_seed=str(new))
    return new


def _words(state, key: str, rows: dict) -> str:
    """What is known about a place, for spotting water: its record, or for someone's own home who lives there."""
    rec = rows.get(key)
    if rec:
        return " ".join([rec.get("description") or "", rec.get("blurb") or "", *[m.get("there", "") for m in rec.get("mentions") or []]])
    ch = places.resident_of(state, key)
    return f"{ch['about']} {ch['persona']}" if ch else ""


def map_view(state, settings, library, now: float | None = None) -> dict:
    now = now or time.time()
    snap = worldmap.snapshot(state, settings, library, now)
    rows = {r["key"]: r for r in state.place_rows()}
    for p in snap["places"]:
        seen = state.place_visits(p["key"])
        p["first_visited"] = seen["first_ts"] if seen else None
        p["visits"] = seen["count"] if seen else 0
        p["coastal"] = p["key"] != places.HOME and bool(coastal().search(_words(state, p["key"], rows)))
    sess = state.session()
    if snap["agent"]["walking"] and sess:
        snap["agent"]["walking"].update(started_at=sess["started_at"], ends_at=sess["ends_at"])
    return {**snap, "seed": seed(state), "land": land(state, rows), "now": moment(state, settings, now)}


def land(state, rows: dict) -> dict:
    """What the map's land is drawn from, the same for every agent (found on Ashfall, 2026-11-20: each agent's map had its own land):
    the world's seed, every place's spot, known to this agent or not, which are by the water, and which are someone's home."""
    from . import others
    homes = sorted({places.home_key(a.identity) for a in others.everyone()} or {places.home_key()})
    spots = [{"key": k, "x": x, "y": y, "coastal": k not in homes and bool(coastal().search(_words(state, k, rows)))}
             for k, (x, y) in state.map_positions().items()]
    return {"seed": seed(state), "spots": spots, "homes": homes}


def moment(state, settings, now: float) -> dict:
    """The time of day (minutes past midnight), the season and the weather, as the map and the scenes draw them."""
    w = modules.published(state, "weather")
    local = datetime.fromtimestamp(now)
    return {"ts": now, "minutes": local.hour * 60 + local.minute, "season": modules.world_season(state),
            "weather": w.get("condition") if isinstance(w, dict) else None}


def _clock(c: dict, now: float) -> dict:
    """A timekeeper's face as minutes past midnight, and whether it is going."""
    from . import creations as cr
    shown = datetime.fromtimestamp(cr.clock_face(c, now))
    return {"minutes": shown.hour * 60 + shown.minute, "running": cr.running(c, now)}


def _picture(w: dict | None) -> dict:
    """A pixel picture's grid, for drawing it in the scene (nothing for a picture without one)."""
    return {"picture": {"rows": w["rows"], "palette": w["palette"]}} if w else {}


def place_details(state, settings, key: str, kind: str) -> dict:
    """What a layout for a kind of place is told about one place: its name and kind, its scene details (walls, roof, palette, setting),
    its props and whether it is by the sea."""
    from . import looks
    known = looks.place_text(state, key)
    scene = looks.place_scene(state, key, kind, known)
    rows = {r["key"]: r for r in state.place_rows()}
    return {"key": key, "label": places.label(key), "kind": kind, "coastal": bool(coastal().search(_words(state, key, rows))),
            "props": list(dict.fromkeys(scene["props"] + looks.props(known))), **{k: v for k, v in scene.items() if k != "props"}}


def stat_list(state, settings) -> list[dict]:
    """The agent's stats as a page shows them: [{name, label, value}], in the order the world declares them."""
    vals = stats_mod.values(state)
    return [{"name": n, "label": d.get("label", n), "value": round(vals[n], 2)} for n, d in stats_mod.declared(settings).items() if n in vals]


def agent_look() -> dict:
    """How a scene draws the agent: the pack's own frames (`sprite`), else a look like a character's (`look`)."""
    from . import looks
    pack = world_pack.active()
    sprite = pack.sprite()
    return {"sprite": sprite} if sprite else {"look": looks.clean(dict(pack.agent.look), pack.agent.name, pack.persona())}


def scene_view(state, settings, library, place: str | None = None, now: float | None = None) -> dict | None:
    """Everything a scene draws from, for one place (where the agent is, by default): the place, who is there, what is for sale, the agent if it is
    there, and the place's own things (at home: the garden, the creations, the belongings). None if there is no such place."""
    from . import creations as cr
    now = now or time.time()
    reg = places.registry(state, settings, library)
    sess = state.session()
    a = state.agent()
    walking = bool(sess and sess["kind"] == "walk")
    key = place or (sess["target"] if walking else a["location"])
    if key not in reg:
        return None
    p, rows = reg[key], {r["key"]: r for r in state.place_rows()}
    kind = {q["key"]: q["kind"] for q in worldmap.snapshot(state, settings, library, now)["places"]}[key]
    agent_here = a["location"] == key and not walking
    session = None
    if sess:
        session = {k: sess[k] for k in ("kind", "started_at", "ends_at", "target")}
        if sess["kind"] == "module":
            session.update(label=sess["expect"], working=bool(sess["stage"]), **({"about": sess["about"]} if sess["about"] else {}))
    from . import looks
    look = lambda c: c.get("look") or looks.fallback(c["name"], c["persona"])           # not chosen yet: drawn from the persona for now
    present = [{"name": c["name"], "kind": c["kind"], "about": c["about"], "look": look(c)} for c in places.company_at(state, key)]
    from . import others
    for o in others.here(key):                                          # the other agents here, as they look (world.json's `look`)
        doing = o.state.agent()["activity"]
        present.append({"name": o.identity.name, "kind": "agent", "about": o.identity.kind + (f", {doing}" if doing not in ("idle", "") else ""),
                        "look": looks.clean(dict(o.identity.look), o.identity.name, world_pack.active().persona(o.identity))})
    trade = {}                                          # what live modules add to this place's scene (`scene` facts: booths, a stall, wares)
    for m in state.modules("live"):
        mine = ((m["facts"] or {}).get("scene") or {}).get(key) if isinstance((m["facts"] or {}).get("scene"), dict) else None
        trade.update(mine if isinstance(mine, dict) else {})
    owner = places.resident_of(state, key)
    lives_here = None
    if owner:
        lives_here = {"name": owner["name"], "about": owner["about"], "look": look(owner), "wares": [], "market_day": None, "away_at": None,
                      **(trade.get("lives_here") if isinstance(trade.get("lives_here"), dict) else {})}
    homed = None                                        # an agent's home names its owner (the layout's "$resident"), never drawn
    if not owner:
        homed = next((i for i in [world_pack.active().agent] + [o.identity for o in others.others()] if places.home_key(i) == key), None)
    by_name = {c["name"]: c for c in state.characters()}
    known = looks.place_text(state, key)
    scene = looks.place_scene(state, key, kind, known)
    booths = [{**b, **({"look": look(by_name[b.get("whose")])} if b.get("whose") in by_name else {})} for b in trade.get("booths") or [] if isinstance(b, dict)]
    out = {
        "place": {"key": key, "label": p.label, "kind": kind, "blurb": p.blurb, "description": (rows.get(key) or {}).get("description") or "",
                  "hours": list(p.hours) if p.hours else None, "open": places.open_now(p, settings, now) if not p.heard else False,
                  "heard_only": p.heard, "coastal": bool(coastal().search(_words(state, key, rows))),
                  "props": list(dict.fromkeys(scene["props"] + looks.props(known))),
                  "scene": {k: v for k, v in scene.items() if k != "props"},
                  "finds": [e[0] for e in finds.loot_for(state, key) or []][:12]},
        "lives_here": lives_here,
        "owner": {"name": homed.name, "about": homed.kind} if homed else None,
        "agent": {"name": world_pack.active().agent.name, "here": agent_here, "where": a["location"], "walking": walking, "activity": a["activity"], "description": a["description"],
                "mood": a["mood"], **{n: round(v, 2) for n, v in stats_mod.values(state).items()}, "asleep": a["activity"] == "sleeping",
                "session": session, "stats": stat_list(state, settings), **agent_look()},
        "present": present, "booths": booths,
        "stall": trade.get("stall") or [],
        "objects": modules.scene_objects(state, key, kind),     # what live modules show here, already placed on anchors
        "layout": layouts.for_scene(state, key, kind),           # a place built from parts by a module, or None (its hand-written scene)
        "facts": {m["name"]: m["facts"] for m in state.modules("live") if m["facts"]},   # what live modules publish (the garden's plots)
        "now": moment(state, settings, now),
    }
    if key == places.HOME:
        out["creations"] = [{"name": c["name"], "quality": c["quality"], "capabilities": sorted(c["spec"]["capabilities"]), "running": cr.running(c, now),
                             "description": c["description"], **({"clock": _clock(c, now)} if "timekeeper" in c["spec"]["capabilities"] else {}),
                             **({"tended_until": c["runtime"].get("tended_until")} if "upkeep" in c["spec"]["capabilities"] else {}),
                             **_picture(state.picture_of(subject=c["name"]))}
                            for c in state.creations()]
        out["items"] = [{"name": i["name"], "qty": i["qty"], "kind": i["kind"]} for i in state.items()]
        out["coins"] = state.coins()
    return out
