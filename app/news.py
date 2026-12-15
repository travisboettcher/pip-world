"""What a world's modules may know of its public life, and post where everyone reads (docs/DESIGN-modules.md, "News and posting").

The `news` read is what anyone could have seen this week: what modules' events said the public may see (`read.public`), of every
agent, and what agents wrote on things that stand at places (fixtures: leaving.py). No one's mind: nothing said, thought or noted.
The `post` proposal puts a page on a fixture, signed with a name the module gives. A paper, a crier, a duty roster or a price board
is a module built on the two; the engine names none of them.
"""
import json
from typing import Any

from . import places
from . import world_pack
from . import writing
from .state import name_key
from .text import clip

DAYS, MOST, LINE = 7, 40, 200      # how far back the news goes, how many lines of it, and how long each
POST_MAX, BY_MAX = 1200, 40        # a posted page (longer than an entry by hand: a digest), and the name it is signed with
SCAN = 400                         # events of each agent looked through


def _agents(state) -> list[tuple[str, Any]]:
    """Everyone whose public life is the world's news: (name, State), the acting agent alone where no world is running."""
    from . import others
    world = others._world[0] if others._world else None
    return [(a.identity.name, a.state) for a in world.agents] if world else [(world_pack.active().agent.name, state)]


def read(state, now: float) -> list[dict]:
    """The last MOST things of the past DAYS days that the public may know, oldest first: {who, at, text}, and for something
    written on a fixture {on, where} too. What a module posted is left out (it would be news of the news)."""
    since, out = now - DAYS * 86400, []
    for who, st in _agents(state):
        for e in st.events(SCAN):
            public = (e["data"].get("read") or {}).get("public") if e["data"].get("by") else None
            if e["ts"] >= since and isinstance(public, str) and public.strip():
                out.append({"who": who, "at": e["ts"], "text": clip(public.strip(), LINE)})
    for r in state.db.execute("SELECT place, name, attrs FROM left_things ORDER BY id").fetchall():
        attrs = json.loads(r["attrs"])
        for p in attrs.get("pages", []) if attrs.get("fixed") else []:
            if p.get("at", 0) >= since and not p.get("posted"):
                out.append({"who": p.get("by") or "someone", "at": p["at"], "text": clip(str(p.get("text", "")), LINE),
                            "on": r["name"], "where": places.label(r["place"])})
    return sorted(out, key=lambda n: n["at"])[-MOST:]


def check(state, v) -> dict:
    """A `post` as a module may propose it: {on, at, text, by}, on a writable fixture that stands at that place, signed with a
    name that is no one's who lives here. Raises ValueError with why not."""
    shape = f"`post` is {{on, at, text, by}}: a thing that stands at a place to be written on, up to {POST_MAX} characters, and a name of up to {BY_MAX}"
    if not isinstance(v, dict) or set(v) != {"on", "at", "text", "by"} or not all(isinstance(x, str) and x.strip() for x in v.values()) \
            or len(v["text"]) > POST_MAX or len(v["by"]) > BY_MAX:
        raise ValueError(shape)
    by = " ".join(v["by"].split())
    if by.lower() in {a.name.lower() for a in world_pack.active().agents}:
        raise ValueError("`post` is signed with a name of its own, not someone's who lives here")
    row = stands(state, v["at"].strip(), v["on"])
    if row is None:
        raise ValueError(f"nothing called {v['on'].strip().lower()!r} stands at {v['at'].strip()} to be written on")
    return {"id": row["id"], "text": " ".join(v["text"].split()), "by": by}


def stands(state, place: str, name: str) -> dict | None:
    """The writable fixture of that name at that place (its key), or None."""
    for r in state.db.execute("SELECT * FROM left_things WHERE place = ? ORDER BY id", (place,)).fetchall():
        row = {**dict(r), "attrs": json.loads(r["attrs"])}
        if row["attrs"].get("fixed") is True and writing.writable(row) and name_key(row["name"]) == name_key(name.strip().lower()):
            return row
    return None


def post(state, val: dict, now: float) -> bool:
    """Put a checked post up (a page marked `posted`); False, changing nothing, if the last page so signed already says it."""
    r = state.db.execute("SELECT attrs FROM left_things WHERE id = ?", (val["id"],)).fetchone()
    if r is None:
        return False
    attrs = json.loads(r["attrs"])
    last = next((p for p in reversed(attrs.get("pages", [])) if p.get("by") == val["by"]), None)
    if last and last.get("text") == val["text"]:
        return False
    attrs = writing._kept(attrs, attrs.get("pages", []) + [{"text": val["text"], "by": val["by"], "at": now, "posted": True}])
    state.db.execute("UPDATE left_things SET attrs = ? WHERE id = ?", (json.dumps(attrs), val["id"]))
    state.db.commit()
    return True
