"""Leaving things at a place, and picking them up (docs/DESIGN-logbooks.md). What an agent leaves goes into the world's file
(`left_things`), at the place it is, with who left it and, if it was left for one person, who for: then only that person, or the one who
left it, can pick it up (a note held for someone, tools kept safe, a present for someone who's out). Whoever is there sees what's
left. An item goes as it is, attrs and all, so a writable thing keeps its pages.
"""
import json
import time

from . import places
from . import world_pack
from . import writing
from .state import name_key
from .text import clip

SHOWN = 6                  # how many things left at a place the perception lists
FIXTURES_MOST = 6          # fixtures a place's data may start it with
FIXTURE_NAME, FIXTURE_ABOUT = 60, 200


def _me():
    return world_pack.active().agent


def _here(state) -> list[dict]:
    """What's left where the agent is, oldest first (nothing while it's on its way somewhere)."""
    where = places.present_at(state)
    if not where:
        return []
    return [{**dict(r), "attrs": json.loads(r["attrs"])}
            for r in state.db.execute("SELECT * FROM left_things WHERE place = ? ORDER BY id", (where,)).fetchall()]


def fixed(row: dict) -> bool:
    """Whether a thing left at a place belongs there (a fixture): used where it stands, and not carried off."""
    return row["attrs"].get("fixed") is True


def _may_take(row: dict, key: str) -> bool:
    if fixed(row):
        return key == row["left_by"]                       # only whoever left it to stay takes it back; the world's own, no one
    return not row["left_for"] or key in (row["left_for"], row["left_by"])


def fixtures(state) -> None:
    """The fixtures the world's data starts its places with (places.json, `fixtures` of a start place or the library: up to FIXTURES_MOST of
    {name, description, writable}) are put there, each once: one already standing there by that name is left as it is."""
    d = world_pack.active().data("places")
    for p in [*d.get("start", []), *([d["library"]] if d.get("library") else [])]:
        there = {name_key(r["name"]) for r in state.db.execute("SELECT name FROM left_things WHERE place = ?", (p["key"],)).fetchall()}
        wanted = [f for f in (p.get("fixtures") or []) if isinstance(f, dict)][:FIXTURES_MOST]
        for f in wanted:
            name = " ".join(str(f.get("name") or "").lower().split())
            if not name or len(name) > FIXTURE_NAME or name_key(name) in there:
                continue
            attrs = {"fixed": True, **({"writable": True} if f.get("writable") is True else {})}
            state.db.execute("INSERT INTO left_things (place, name, kind, qty, description, attrs, left_by, left_by_name, left_at) "
                             "VALUES (?, ?, 'fixture', 1, ?, ?, '', '', ?)",
                             (p["key"], name, clip(str(f.get("description") or ""), FIXTURE_ABOUT), json.dumps(attrs), time.time()))
            there.add(name_key(name))
    state.db.commit()


def fixture(state, query: str) -> dict | None:
    """The fixture where the agent is that `query` names ("notice board", "the notice board"), or None."""
    q = name_key(str(query or "").strip().lower().removeprefix("the "))
    return next((r for r in _here(state) if fixed(r) and q and name_key(r["name"]) == q), None)


def set_attrs(state, row_id: int, attrs: dict) -> None:
    """What a thing left at a place holds (its pages) is kept on it there."""
    state.db.execute("UPDATE left_things SET attrs = ? WHERE id = ?", (json.dumps(attrs), row_id))
    state.db.commit()


def person(name: str):
    """Someone in this world a thing can be left for, by name or key (the agent itself too: to keep it safe), or None."""
    q = str(name or "").strip().lower()
    return next((a for a in world_pack.active().agents if q and q in (a.name.lower(), a.key)), None)


def leave(state, item: dict, qty: int, for_, now: float | None = None, stays: bool = False) -> str:
    """The agent acting now leaves `qty` of `item` where it is, for one person (a world_pack.Agent) or anyone (None); or, with
    `stays`, as a fixture: used there by anyone, and taken back only by the one who left it. The tool's answer."""
    me, where = _me(), places.present_at(state)
    state.take_item(item["id"], qty)
    item = {**item, "attrs": {**(item.get("attrs") or {}), **({"fixed": True} if stays else {})}}
    state.db.execute("INSERT INTO left_things (place, name, kind, qty, description, attrs, left_by, left_by_name, left_for, left_for_name, "
                     "left_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                     (where, item["name"], item["kind"], qty, item.get("description") or "", json.dumps(item.get("attrs") or {}), me.key,
                      me.name, for_.key if for_ else "", for_.name if for_ else "", now or time.time()))
    state.db.commit()
    state.log("left", item=item["name"], qty=qty, place=where, for_name=for_.name if for_ else "")
    it = "it" if qty == 1 else "them"
    if stays:
        return (f"you leave {qty} x {item['name']} at {places.label(where)}, to stay: anyone here can use {it} where "
                f"{'it stands' if qty == 1 else 'they stand'}, and only you can take {it} back")
    if not for_:
        return f"you leave {qty} x {item['name']} at {places.label(where)}; anyone here can pick {it} up"
    if for_.key == me.key:
        return f"you leave {qty} x {item['name']} at {places.label(where)} for yourself; only you can pick {it} up"
    return f"you leave {qty} x {item['name']} at {places.label(where)} for {for_.name}; only {for_.name}, or you, can pick {it} up"


def pick_up(state, query: str, qty: int | None) -> tuple[str, bool]:
    """The agent acting now picks up something left where it is (all of it, or `qty`): (the tool's answer, refused?)."""
    me, q = _me(), str(query or "").strip().lower()
    here = _here(state)
    named = [r for r in here if name_key(r["name"]) == name_key(q)] or [r for r in here if q and (q in r["name"].lower() or r["name"].lower() in q)]
    if not named:
        return f"error: nothing called {query!r} is left here" + (f" (left here: {', '.join(r['name'] for r in here)})" if here else ""), True
    mine = [r for r in named if _may_take(r, me.key)]
    if not mine and fixed(named[0]):
        r = named[0]
        whose = f" ({r['left_by_name']} left it to stay, and only {r['left_by_name']} can take it back)" if r["left_by"] else ""
        return f"error: the {r['name']} belongs here; use it where it stands (use_item){whose}", True
    if not mine:
        r = named[0]
        by = "" if r["left_by"] == r["left_for"] else f", or {r['left_by_name']} who left it,"
        return f"error: that's left for {r['left_for_name']}, not you: only {r['left_for_name']}{by} can pick it up", True
    row = sorted(mine, key=lambda r: (r["left_for"] != me.key, r["left_by"] != me.key))[0]   # left for you first, then your own
    qty = row["qty"] if qty is None else qty
    if qty < 1:
        return "error: pick up at least one", True
    if qty > row["qty"]:
        return f"error: there's only {row['qty']} x {row['name']} left here", True
    if qty == row["qty"]:
        state.db.execute("DELETE FROM left_things WHERE id = ?", (row["id"],))
    else:
        state.db.execute("UPDATE left_things SET qty = qty - ? WHERE id = ?", (qty, row["id"]))
    state.db.commit()
    state.add_item(row["name"], qty, row["kind"], row["description"], {k: v for k, v in row["attrs"].items() if k != "fixed"})
    state.log("picked_up", item=row["name"], qty=qty, place=row["place"], left_by=row["left_by_name"])
    whose = "you left it" if row["left_by"] == me.key else f"left by {row['left_by_name']}" + (" for you" if row["left_for"] == me.key else "")
    return f"you pick up {qty} x {row['name']} ({whose})", False


def _line(row: dict, me) -> str:
    by = "you" if row["left_by"] == me.key else row["left_by_name"]
    if not row["left_for"]:
        to = ""
    elif row["left_for"] == me.key:
        to = " for yourself" if by == "you" else " for you"
    elif row["left_for"] == row["left_by"]:
        owner = next((a for a in world_pack.active().agents if a.key == row["left_by"]), None)
        to = f" for {owner.themself} (only {owner.they} can take it)" if owner else " (not yours to take)"
    else:
        to = f" for {row['left_for_name']}"
    return f"- {row['qty']} x {row['name']}, left by {by}{to}"


def _standing(row: dict, me) -> str:
    about = f": {row['description']}" if row["description"] else ""
    by = f", left here by {'you' if row['left_by'] == me.key else row['left_by_name']}" if row["left_by"] else ""
    return f"- {row['name']}{about}{by}{writing.hint(row, 'on') if writing.writable(row) else ''}"


def perception(state, take: bool = True, use: bool = True) -> list[str]:
    """What stands where the agent is to be used there (fixtures, when it can `use`), and what's left there to pick up (when it
    can `take`): two short lists (SHOWN at most each)."""
    here, me = _here(state), _me()
    stands, left = [r for r in here if fixed(r)] if use else [], [r for r in here if not fixed(r)] if take else []
    more = len(left) - SHOWN
    return ((["Here to use, where it stands (use_item):"] + [_standing(r, me) for r in stands[:SHOWN]] if stands else [])
            + ((["Left here (pick_up to take something):"] + [_line(r, me) for r in left[:SHOWN]]
                + ([f"- and {more} more thing{'' if more == 1 else 's'}"] if more > 0 else [])) if left else []))
