"""Modules: features the world and the agent write as code (docs/DESIGN-modules.md).

A module is source code plus a manifest. Its hooks are pure functions run in the sandbox (sandbox.py, in the `pip-runner` container): each
gets one JSON `ctx` and returns a dict of proposals. Here the engine is the referee: it checks every proposal against the manifest and the
world's rules and applies the call's proposals together, or refuses them all with a reason the author can read. Step 1 (this file): things
and rules, with state, facts, lines for the agent, events, a schedule, offers, consuming the agent's materials, and their creation's runtime.
"""
import json
import logging
import random
import re
import shutil
import sqlite3
import tempfile
import time
from dataclasses import replace
from datetime import datetime
from pathlib import Path

from . import metrics
from . import public_view as pv
from . import sandbox
from . import world_pack
from . import stats as stats_mod

log = logging.getLogger(__name__)

API, APIS = 2, (1, 2)                                 # api 1 manifests are still taken, their old proposals made into api 2's (_from_api1)
KINDS = ("thing", "rule", "part", "place")
HOOKS = ("on_install", "on_tick", "on_time", "on_event", "on_action", "on_message", "on_answer", "on_request", "on_source")
READS_V1 = ("time", "weather", "agent", "subject", "items", "facts", "works", "places", "visitors", "people", "creations", "happenings", "here", "abilities", "made",
            "answers", "making", "found", "wishes", "agents", "joint", "news")
PROPOSES_V1 = ("state", "publish", "perceive", "log", "schedule", "offer", "consume", "runtime", "wake", "show", "affect", "find", "voices",
               "ask", "speak", "happen", "store", "status", "take", "give", "request", "session", "practice", "deplete", "doing",
               "character", "letter", "coins", "part_with", "whereabouts", "notes", "source", "event", "creation", "contribution", "post")
# api 2 (docs/DESIGN-engine-audit.md, D): a line for the record or a whole event is an `event` (api 1's `log`); things, coins and a
# creation go out by `take` (`consume`, `coins`, `part_with`) and in by `give` (`find`, `coins`); the weather is a published fact.
FOLDED = {"log", "consume", "find", "coins", "part_with"}
READS = tuple(r for r in READS_V1 if r != "weather")
PROPOSES = tuple(p for p in PROPOSES_V1 if p not in FOLDED)
SHIPPED = "library"                                   # the author of modules shipped with the engine (module_library/): reviewed like its code
AUTHORS = ("world", "agent", SHIPPED)
AGENT_READS_V1 = ("time", "weather", "agent", "subject", "items", "facts", "visitors")                   # what the agent's own programs may know, and do (step 3)
AGENT_PROPOSES_V1 = ("state", "perceive", "log", "schedule", "offer", "show", "consume", "runtime", "wake")
AGENT_READS = tuple(r for r in AGENT_READS_V1 if r != "weather")
AGENT_PROPOSES = ("state", "perceive", "event", "schedule", "offer", "show", "take", "runtime", "wake")
MISFIRE = {"rough": 0.25, "sound": 0.08, "fine": 0.02, "masterwork": 0.0}     # craft over code: how often the agent's work fails to fire
STATUSES = ("proposed", "waiting", "live", "disabled", "rejected", "replaced")
RUNTIME_KEYS = {"clock_set_at": "number", "clock_offset": "number", "tended_until": "number", "halted_at": "number", "stop_logged": "bool",
                "needs_part": "part"}                       # a thing's creation fields the engine's readers use (creations.py)
NAME = re.compile(r"^[a-z][a-z0-9-]{2,39}$")
SHOW_ID = re.compile(r"^[a-z0-9][a-z0-9-]{0,23}$")
SHOW_MAX, SIZE_RANGE, MOTIONS, WORKS_SHOWN = 8, (0.2, 1.5), ("bob", "sway", "spin"), 12
RULES = (  # the modules the engine ships (module_library/), in the order they are offered; each says what it is in its manifest's `reason`
    "round-tree", "pine-tree", "well", "stall", "cutaway", "scrap-heap", "shed", "bench", "standing-stones", "lighthouse", "outdoors", "neighbor", "market", "shop", "library", "garden", "gathering", "neighborhood", "trade", "reading", "sky", "crafting", "happenings", "signs", "paper")
OFFER_NAME = re.compile(r"^[a-z][a-z ]{0,23}$")
STATE_MAX, FACTS_MAX, TEXT_MAX, OFFERS_MAX, CONSUME_MAX = 16_000, 8_000, 200, 4, 5
WISHES_READ = 12                                      # the agent's open wishes a module may read
QUALITIES_MADE = ("rough", "sound", "fine", "masterwork")
MAP_MOST, LIST_STRING_MAX = 12, 240                  # names in a map argument (materials); a string in a list of them
SOURCE_DEPTH, SOURCE_ARGS_MAX = 3, 16_000           # sources asked in one go: judged, narrated, designed; a question's size (a narrator's task)
# a module's own events, and how the engine reads one (`read`): what is remembered of it and shown among recent events (`line`), the
# agent's day (`moment`), its weight (`importance`), feelings, firsts, a turning point (`goal`), what it says of the agent's abilities
# (`tally`), the day's counts and the public feed's line
READ_KEYS = ("line", "moment", "importance", "feel", "firsts", "goal", "tally", "counts", "public", "precedent")
READ_TEXT, READ_FEEL_MOST, READ_FIRSTS, READ_TALLY, READ_COUNTS = 1_200, 20, 8, 8, 8
TALLY_GROUPS, TALLY_OUTCOMES = ("craft", "ability", "tool"), ("good", "neutral", "bad")
USES_MAX, EXPECT_WORDS = 8, 40                         # carried things a module may answer for; the length of what a reading is expected to show
EXPECT_KINDS, EVENT_MAX = ("session", "step", "experiment", "reading"), 4_000  # the expectations an event may settle; an event's size
REPLY_MAX, LOG_MAX = 1_500, 1_200                     # what a tool says back (a shop's shelves); a moment (what was read)
LINE_BREAK = re.compile("[\r\n\v\f\x1c-\x1e\x85\u2028\u2029]")   # what splits a line, to str.splitlines() and to a model alike
PER_DAY = {"calls": 600, "source": 60, "event": 24, "creation": 2, "perceive": 12, "log": 24, "wake": 4, "affect": 6, "ask": 12, "speak": 24, "happen": 2,
           "take": 24, "give": 24, "request": 24, "character": 1, "letter": 2, "post": 2}
SHIPPED_PER_DAY = {**PER_DAY, "calls": 3000, "source": 600, "event": 200, "creation": 6, "perceive": 100, "log": 100, "wake": 12, "ask": 150, "speak": 150, "happen": 8, "take": 200, "give": 200,
                   "request": 200, "character": 2, "letter": 6, "post": 12}
# What a feature needs to be a module (docs/DESIGN-world-packs.md, "Phase 4 in detail"): tools, storage, belongings, status, requests, sessions.
TOOL_NAME, TOOLS_MAX, TOOL_PARAMS_MAX, PARAM_TYPES = re.compile(r"^[a-z][a-z_]{1,23}$"), 6, 8, ("string", "integer", "number", "boolean")
STORE_MAX, STORE_KEYS, STORE_COLLECTIONS = 64_000, 200, 8
COLLECTION, STORE_KEY = re.compile(r"^[a-z][a-z0-9_]{0,23}$"), re.compile(r"^[A-Za-z0-9 _:.-]{1,40}$")
FIRST_KEY = re.compile(r"^\S[^\n]{0,79}$")                 # a first's key ("found:jay's feather"): it only names a row
STATUS_LINES, STATUS_TITLE, GIVE_LINES, ATTRS_MAX, FEEL_MOST, ANSWERS_MAX = 12, 40, 8, 8, 5, 8
STATUS_LINE_MAX = 400                                 # a project's line: its stage, what it needs, and where that was found
PRACTICE_MOST, DEPLETE_MOST, COINS_MOST = 240, 240, 500
SESSION_MINUTES, KIND_WORD, ARGS_MAX, SCHEMA_MAX = (1, 240), re.compile(r"^[a-z][a-z_]{0,23}$"), 2_000, 12
HEARS_MAX = 4
VOICES_MAX, ASKS_WAITING, ASK_PROMPT_MAX, ASK_MOST, SPEAK_MAX = 4, 3, 2000, 600, 400   # the engine's own: a creation ticking every minute
AFFECT_ENERGY, FINDS_MAX = 0.1, 8
FAILS_TO_DISABLE = 3
DRY_HOURS, DRY_STEP_MINUTES = 24, 30                  # a whole day, so what happens at dusk or on the hour is tried too
TICK_ONLY_HOOKS = ("on_tick", "on_time", "on_event")      # hooks the engine runs on its own each step


class Refused(ValueError):
    """A proposal the referee won't apply; the message is for the module's author."""


# --- manifests ---------------------------------------------------------------------------------------------------------------------
def _params(m: dict, lists: bool = True) -> dict:
    """Settings a module is given: plain values (and, except for a part, short lists of them)."""
    params = m.get("params") or {}
    plain = (int, float, str, bool)
    if not isinstance(params, dict) or len(params) > 16 or not all(isinstance(v, plain) or (lists and isinstance(v, list) and len(v) <= 8 and all(isinstance(x, plain) for x in v))
                                                                    for v in params.values()):
        raise Refused("`params` maps up to 16 names to plain default values")
    return params


def check_manifest(m, author: str, state=None) -> dict:
    """A manifest as the referee will hold the module to it; raises Refused with what to fix."""
    if not isinstance(m, dict):
        raise Refused("the manifest must be an object")
    if author not in AUTHORS:
        raise Refused(f"unknown author {author!r}")
    name, kind = str(m.get("name") or ""), m.get("kind")
    if not NAME.match(name):
        raise Refused("`name` is 3 to 40 lowercase letters, digits and dashes, starting with a letter")
    if kind not in KINDS:
        raise Refused(f"`kind` is one of {', '.join(KINDS)}")
    api = m.get("api")
    if api not in APIS or isinstance(api, bool):
        raise Refused(f"`api` is {' or '.join(map(str, APIS))}")
    out = {"name": name, "kind": kind, "api": api}
    builds, v1 = kind in ("part", "place"), api == 1
    for key, allowed in (("hooks", ("on_build",) if builds else HOOKS), ("reads", READS_V1 if v1 else READS), ("proposes", PROPOSES_V1 if v1 else PROPOSES)):
        vals = m.get(key) or []
        if not isinstance(vals, list) or any(v not in allowed for v in vals):
            raise Refused(f"`{key}` is a list drawn from: {', '.join(allowed)}")
        out[key] = list(dict.fromkeys(vals))
    if not out["hooks"]:
        raise Refused("`hooks` needs at least one hook")
    hears = m.get("hears")
    if hears is not None:                                    # people in the world it hears for: what is said to them reaches on_message too
        if author == "agent" or not isinstance(hears, list) or not 1 <= len(hears) <= HEARS_MAX \
                or not all(isinstance(n, str) and n.strip() and len(n.strip()) <= 40 for n in hears):
            raise Refused(f"`hears` lists up to {HEARS_MAX} names of people in the world whose hearing it shares: what the agent says to "
                          "them, in person, reaches on_message")
        if "on_message" not in out["hooks"]:
            raise Refused("`hears` is heard through on_message: add it to `hooks`")
        names = [n.strip() for n in hears]
        out["hears"] = [n for i, n in enumerate(names) if n.lower() not in (x.lower() for x in names[:i])]
    if "on_message" in out["hooks"] and "voices" not in out["proposes"] and not hears:
        raise Refused(f"`on_message` hears what {world_pack.active().agent.name} says to the module's voices, or to the people it `hears` for: "
                      "it needs `voices` among what it proposes, or `hears`")
    if "on_answer" in out["hooks"] and "ask" not in out["proposes"]:
        raise Refused("`on_answer` gets the words it asked for: it needs `ask` among what it proposes")
    if kind in ("part", "place"):
        if author == "agent" or out["hooks"] != ["on_build"] or out["reads"] or out["proposes"]:
            raise Refused("parts and places are the world's; they have just on_build, and read and propose nothing")
        if kind == "part":
            out["params"] = _params(m, lists=False)
        elif m.get("kinds") is not None:                     # every place of these kinds that has no layout of its own
            from . import layouts
            ks = m["kinds"]
            if not isinstance(ks, list) or not ks or any(k not in layouts.kinds() for k in ks):
                raise Refused(f"`kinds` is a list drawn from: {', '.join(layouts.kinds())}")
            out["kinds"] = list(dict.fromkeys(ks))
        elif m.get("new") is not None:                       # a place that doesn't exist yet (step 6): it enters the world when approved
            from . import invented_places, module_places
            try:
                out["new"] = module_places.check_new(m["new"], state, name)
            except ValueError as e:
                raise Refused(str(e)) from None
            out["place"] = invented_places.key_for(out["new"]["label"])
        else:
            if not isinstance(m.get("place"), str) or not m["place"].strip():
                raise Refused("a place module names the place it lays out: `place` (or describes a new one: `new`, or covers `kinds`)")
            out["place"] = m["place"].strip()[:60]
        out.update(events=[], consumes={}, scope="world")
        return out
    if author == "agent":
        if kind != "thing":
            raise Refused("your programs make one of your creations work")
        extra = [v for v in out["reads"] if v not in (AGENT_READS_V1 if v1 else AGENT_READS)] \
            + [v for v in out["proposes"] if v not in (AGENT_PROPOSES_V1 if v1 else AGENT_PROPOSES)]
        if extra:
            raise Refused(f"your programs can't use: {', '.join(extra)}")
    scope = m.get("scope", "agent")                    # whose its working data is (docs/DESIGN-multi-agent.md)
    if scope not in ("agent", "world"):
        raise Refused("`scope` is agent (each agent has its own working data) or world (one, the world's)")
    if scope == "world" and kind != "rule":
        raise Refused("only a rule's working data can be the world's: a thing's is its maker's")
    out["scope"] = scope
    subject = str(m.get("subject") or "").strip()
    if kind == "thing":
        if not subject:
            raise Refused("a thing needs a `subject`: the name of the creation it makes work")
        if state is not None and not _creation(state, subject):
            raise Refused(f"there is no creation called {subject!r}")
        out["subject"] = subject
    elif subject or "subject" in out["reads"] or "runtime" in out["proposes"]:
        raise Refused("only a thing has a subject (and reads or changes its runtime)")
    events = m.get("events") or []
    if not isinstance(events, list) or any(e not in pv.EVENT_FIELDS for e in events):
        raise Refused("`events` is a list of public event kinds: " + ", ".join(sorted(pv.EVENT_FIELDS)))
    if bool(events) != ("on_event" in out["hooks"]):
        raise Refused("`on_event` and `events` go together: list the event kinds the hook wants")
    out["events"] = events
    consumes = m.get("consumes") or {}
    if not isinstance(consumes, dict) or any(not isinstance(k, str) or not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= CONSUME_MAX
                                             for k, v in consumes.items()):
        raise Refused(f"`consumes` maps item names (or \"*\" for any material) to at most {CONSUME_MAX} per call")
    if bool(consumes) != ("consume" in out["proposes"]):
        raise Refused("`consume` and `consumes` go together: say which materials it may use up" if v1
                      else "`consumes` is api 1's: say what it may `take` in `belongings`")
    if v1:
        out["consumes"] = consumes
    if m.get("params"):                                      # settings the module is given (ctx["params"]): plain values, or lists of them
        out["params"] = _params(m)
    finds = m.get("finds")
    if finds is not None and (not isinstance(finds, list) or not finds or len(finds) > FINDS_MAX
                              or not all(isinstance(f, str) and f.strip() and len(f) <= 40 for f in finds)):
        raise Refused(f"`finds` is a list of up to {FINDS_MAX} names of things it may find")
    if bool(finds) != ("find" in out["proposes"]):
        raise Refused(f"`find` and `finds` go together: say what it may find (up to {FINDS_MAX} names)" if v1
                      else "`finds` is api 1's: say what it may `give` in `belongings`")
    if finds:
        out["finds"] = list(dict.fromkeys(f.strip().lower() for f in finds))
    tends = m.get("tends")
    if tends is not None and (kind != "thing" or not isinstance(tends, str) or not OFFER_NAME.match(tends)):
        raise Refused("`tends` is the name of the offer that tending the thing means")
    if tends:
        out["tends"] = tends
    if m.get("tools") is not None:
        out["tools"] = _tools(m["tools"], author)
    if out.get("tools") and "on_action" not in out["hooks"]:
        raise Refused("a module's `tools` are used through on_action: add it to `hooks`")
    belongings = m.get("belongings")
    if bool(belongings) != bool({"take", "give", "coins"} & set(out["proposes"])):
        raise Refused("`take`/`give` and `belongings` go together: say which kinds of thing it may take and give, and how many at most")
    if belongings:
        out["belongings"] = _belongings(belongings)
    answers = m.get("answers") or {}
    if not isinstance(answers, dict) or len(answers) > ANSWERS_MAX or not all(KIND_WORD.match(str(k)) and isinstance(v, str) and 0 < len(v) <= TEXT_MAX
                                                                          for k, v in answers.items()):
        raise Refused(f"`answers` maps up to {ANSWERS_MAX} words (what it can be asked to do) to a line saying what each does")
    if bool(answers) != ("on_request" in out["hooks"]):
        raise Refused("`on_request` and `answers` go together: say what it can be asked to do")
    if answers:
        out["answers"] = dict(answers)
    if "session" in out["proposes"] and not {"on_action", "on_time"} <= set(out["hooks"]):
        raise Refused("a `session` starts from on_action and ends in on_time: it needs both hooks")
    from . import sources as src
    names = m.get("sources") or []
    if not isinstance(names, list) or any(n not in src.KINDS for n in names) or len(set(names)) != len(names):
        raise Refused(f"`sources` lists the engine's sources it asks: {', '.join(src.KINDS)}")
    if bool(names) != ("source" in out["proposes"]) or bool(names) != ("on_source" in out["hooks"]):
        raise Refused("`sources`, the `source` proposal and the `on_source` hook go together: say which sources it asks")
    if names:
        out["sources"] = list(names)
    logs = m.get("logs") or []
    if not isinstance(logs, list) or any(not isinstance(k, str) or not KIND_WORD.match(k) or k in engine_event_kinds() for k in logs) \
            or len(set(logs)) != len(logs) or (logs and author == "agent"):
        raise Refused("`logs` lists the kinds of event it logs: its own (a word, not a kind the engine logs itself), and not for "
                      f"{world_pack.active().agent.name}'s programs")
    if (bool(logs) != ("event" in out["proposes"])) if v1 else (logs and "event" not in out["proposes"]):   # api 2's event may be just a line
        raise Refused("`logs` and the `event` proposal go together: say which public events it logs")
    if logs:
        out["logs"] = list(logs)
    uses = m.get("uses")
    if uses == "params":                                    # a module a world configures: the world's data names the things
        uses = (m.get("params") or {}).get("uses") if isinstance(m.get("params"), dict) else None
        uses = [] if uses is None else uses
    if uses is not None:                                    # carried things it answers for when they are used (DESIGN-regularities.md)
        if not isinstance(uses, list) or not uses or len(uses) > USES_MAX \
                or not all(isinstance(u, str) and u.strip() and len(u.strip()) <= 40 for u in uses):
            raise Refused(f"`uses` lists up to {USES_MAX} names of things someone may carry that it answers for when they are used")
        if author == "agent":
            raise Refused("`uses` is for the world's modules, not for a program of the agent's own")
        if "on_action" not in out["hooks"]:
            raise Refused("a thing in `uses` is used through on_action: add it to `hooks`")
        out["uses"] = list(dict.fromkeys(u.strip().lower() for u in uses))
    return out


def _tools(tools, author: str) -> list:
    """Tools a module offers the agent: each a name, a line of help, the arguments it takes (a small JSON schema) and where it works."""
    if author == "agent" or not isinstance(tools, list) or not 1 <= len(tools) <= TOOLS_MAX:
        raise Refused(f"`tools` is a list of up to {TOOLS_MAX} {{name, help, params?, where?}} (and not for {world_pack.active().agent.name}'s programs)")
    out = []
    for t in tools:
        if not isinstance(t, dict) or not TOOL_NAME.match(str(t.get("name") or "")):
            raise Refused("a tool's `name` is 2 to 24 lowercase letters and underscores")
        name = t["name"]
        if name in (x["name"] for x in out):                 # an engine tool's name is fine: where this one applies, it answers
            raise Refused(f"there is already a tool called {name}")
        params = t.get("params") or {"type": "object", "properties": {}}
        props, required = params.get("properties") if isinstance(params, dict) else None, (params or {}).get("required", []) if isinstance(params, dict) else None
        if not isinstance(props, dict) or params.get("type") != "object" or len(props) > TOOL_PARAMS_MAX or not isinstance(required, list) \
                or any(r not in props for r in required) or not all(_param_ok(k, v) or _list_ok(k, v) or _map_ok(k, v) or _strings_ok(k, v) for k, v in props.items()):
            raise Refused(f"`{name}`'s `params` is {{type: object, properties, required?}}: up to {TOOL_PARAMS_MAX} arguments, each "
                          f"{{type ({', '.join(PARAM_TYPES)}), description?, enum?}}, a list of small objects or of strings, or a map of names to values")
        where = t.get("where", "anywhere")
        wheres = where if isinstance(where, list) else [where]
        if not 1 <= len(wheres) <= 4 or not all(isinstance(w, str) and w.strip() and len(w) <= 60 for w in wheres):
            raise Refused(f"`{name}`'s `where` is anywhere, home, offered, or a place's key (or a list of them)")
        kinds = t.get("kinds")
        if kinds is not None and (not isinstance(kinds, list) or not 1 <= len(kinds) <= 8 or not all(isinstance(k, str) and KIND_WORD.match(k) for k in kinds)):
            raise Refused(f"`{name}`'s `kinds` is a list of the kinds of place it works at")
        first = t.get("first")
        if first is not None and (not isinstance(first, str) or not first.strip() or len(first) > 60):
            raise Refused(f"`{name}`'s `first` is a few words for the first time it's used (\"planted something\")")
        out.append({"name": name, "help": _text(t.get("help"), f"{name}.help"),
                    "where": [w.strip() for w in wheres] if isinstance(where, list) else where.strip(), **({"kinds": kinds} if kinds else {}),
                    "params": {"type": "object", "properties": props, "required": list(required)}, **({"first": first.strip()} if first else {})})
    return out


def _strings_ok(name, p) -> bool:
    """An argument or answer that is a list of short strings (steps to drop, open questions): `{type: array, items: {type: string}}`."""
    return (KIND_WORD.match(str(name)) is not None and isinstance(p, dict) and p.get("type") == "array" and set(p) <= {"type", "description", "items"}
            and p.get("items") == {"type": "string"} and isinstance(p.get("description", ""), str) and len(p.get("description", "")) <= TEXT_MAX)


def _map_ok(name, p) -> bool:
    """An argument that is a map of names to counts or words (`{"brass wire": 2}`): `{type: object, additionalProperties: {type}}`."""
    each = p.get("additionalProperties") if isinstance(p, dict) else None
    return (KIND_WORD.match(str(name)) is not None and isinstance(p, dict) and p.get("type") == "object"
            and set(p) <= {"type", "description", "additionalProperties"} and isinstance(each, dict) and set(each) == {"type"}
            and each["type"] in ("integer", "number", "string") and isinstance(p.get("description", ""), str)
            and len(p.get("description", "")) <= TEXT_MAX)


def _param_ok(name, p) -> bool:
    return (KIND_WORD.match(str(name)) is not None and isinstance(p, dict) and p.get("type") in PARAM_TYPES and set(p) <= {"type", "description", "enum"}
            and isinstance(p.get("description", ""), str) and len(p.get("description", "")) <= TEXT_MAX
            and (p.get("enum") is None or (isinstance(p["enum"], list) and 0 < len(p["enum"]) <= 12)))


def _list_ok(name, p) -> bool:
    """An answer that is a list of small objects (a neighbour's wares): `{type: array, items: {type: object, properties, required?}}`."""
    items = p.get("items") if isinstance(p, dict) else None
    if not isinstance(items, dict):
        return False
    props = items.get("properties")
    return (KIND_WORD.match(str(name)) is not None and p.get("type") == "array" and set(p) <= {"type", "description", "items"}
            and isinstance(p.get("description", ""), str) and len(p.get("description", "")) <= TEXT_MAX
            and items.get("type") == "object" and set(items) <= {"type", "properties", "required"} and isinstance(props, dict)
            and 1 <= len(props) <= TOOL_PARAMS_MAX and all(_param_ok(k, q) or _map_ok(k, q) or _strings_ok(k, q) for k, q in props.items())
            and isinstance(items.get("required", []), list) and all(r in props for r in items.get("required", [])))


def _belongings(b) -> dict:
    from . import world as world_content
    kinds = set(world_content.kinds())
    if not isinstance(b, dict) or set(b) - {"takes", "gives", "most", "coins"} or not _number(b.get("most"), 1, 20) \
            or not _number(b.get("coins", 0), 0, COINS_MOST) \
            or not all(isinstance(b.get(k, []), list) and all(isinstance(x, str) and (x in kinds or k == "takes" and x == "creation") for x in b.get(k, []))
                       for k in ("takes", "gives")):
        raise Refused(f"`belongings` is {{takes?, gives?, most, coins?}}: kinds of thing ({', '.join(sorted(kinds)) or 'this world has none'}; it may "
                      f"also take a creation, one of the agent's things going to someone), at most 1 to 20 at a time, and coins (at most {COINS_MOST} a call)")
    return {"takes": list(b.get("takes", [])), "gives": list(b.get("gives", [])), "most": int(b["most"]), **({"coins": int(b["coins"])} if b.get("coins") else {})}


def _creation(state, name: str) -> dict | None:
    return next((c for c in state.creations() if c["name"].lower() == name.lower()), None)


# --- running a hook --------------------------------------------------------------------------------------------------------------
class LocalRunner:
    """Runs hooks in a subprocess here. For tests and development; production uses the pip-runner container."""
    name = "local"

    async def run(self, source: str, hook: str, ctx: dict) -> dict:
        return await sandbox.run(source, hook, ctx)


class HttpRunner:
    """The pip-runner container (runner_service.py): on a Unix socket in a shared volume (unix:///path), so the runner needs no network
    at all, or over HTTP for development."""
    name = "http"

    def __init__(self, url: str):
        self.url = url.rstrip("/")
        self.socket = self.url[len("unix://"):] if self.url.startswith("unix://") else None

    async def run(self, source: str, hook: str, ctx: dict) -> dict:
        import httpx
        base, transport = ("http://runner", httpx.AsyncHTTPTransport(uds=self.socket)) if self.socket else (self.url, None)
        try:
            async with httpx.AsyncClient(timeout=sandbox.WALL_SECONDS + 5, transport=transport) as c:
                r = await c.post(base + "/run", json={"source": source, "hook": hook, "ctx": ctx})
            return r.json()
        except Exception as e:  # the runner is down: the call fails like any other, and is retried next step
            return {"ok": False, "error": f"the runner couldn't be reached ({type(e).__name__})", "runner_down": True}


def runner_for(settings):
    """The runner settings ask for, or None when modules can't run."""
    if settings.modules != "on":
        return None
    if settings.module_runner == "local":
        return LocalRunner()
    if settings.module_runner.startswith(("http", "unix://")):
        return HttpRunner(settings.module_runner)
    return None


def context(state, settings, m: dict, now: float, **extra) -> dict:
    """What a hook may know: the clock, a seed, its own state, and what its manifest says it reads."""
    man = m["manifest"]
    ctx = {"now": now, "seed": int(now) * 7919 + m["id"], "state": m["state"], "offers": m["offers"], **extra}
    if "store" in man["proposes"]:
        ctx["store"] = state.store(m["name"])
    if man.get("params") and m["kind"] != "part":
        ctx["params"] = man["params"]
    if "voices" in m["manifest"]["proposes"]:
        ctx["voices"] = m.get("voices") or []
    if "ask" in m["manifest"]["proposes"]:
        ctx["asking"] = len(m.get("asks") or [])          # questions still waiting for the model's words
    reads = man["reads"]
    if "time" in reads:
        t = datetime.fromtimestamp(now)
        ctx["time"] = {"hour": t.hour, "minute": t.minute, "weekday": t.strftime("%A"), "season": world_season(state),
                       "utc_offset": round(t.astimezone().utcoffset().total_seconds())}
    if "weather" in reads:
        w = published(state, "weather")
        ctx["weather"] = {k: w.get(k) for k in ("condition", "temp", "unit", "daylight")} if isinstance(w, dict) else None
    if "agent" in reads:
        a = state.agent()
        from . import places
        me = {"where": a["location"], "at_home": a["location"] == places.HOME, "activity": a["activity"], "asleep": a["activity"] == "sleeping",
                      **{n: a[n] for n in stats_mod.declared(settings) if n in a}, "mood": a["mood"], "walking": (state.session() or {}).get("kind") == "walk",
                      "coins": state.coins(), "name": world_pack.active().agent.name, "lives": world_pack.active().agent.lives,
                      "tired": stats_mod.tired(state), "tiring": stats_mod.tiring(settings), "busy": busy_line(state, now),
                      "tools": sorted(set(settings.tools)),           # the engine's tools the agent has (TOOLS), for a hint that names one
                      **{k: getattr(world_pack.active().agent, k) for k in ("they", "them", "their", "possessive")}}
        ctx["agent"] = me
    if "subject" in reads:
        c = _creation(state, man["subject"])
        from . import creations as cr, finds
        ctx["subject"] = None if not c else {"name": c["name"], "quality": c["quality"], "description": c["description"],
                                              "capabilities": cr.at_work(state, c["spec"]["capabilities"], now), "runtime": c["runtime"],
                                              "quirks": c["spec"]["quirks"], "mends_with": finds.mending()}
    if "items" in reads:
        ctx["items"] = [{"name": i["name"], "qty": i["qty"], "kind": i["kind"], "description": i["description"], "attrs": i["attrs"]} for i in state.items()]
    if "works" in reads:
        ctx["works"] = state.pictures(WORKS_SHOWN)
    if "places" in reads:
        from . import finds, worldmap
        from . import place_kinds as kinds
        rows = {r["key"]: r for r in state.place_rows()}
        ctx["places"] = [{"key": p["key"], "label": p["label"], "kind": p["kind"], "trades": bool(kinds.KINDS.get(p["kind"]) and kinds.KINDS[p["kind"]].trades),
                          "stalls": bool(kinds.KINDS.get(p["kind"]) and kinds.KINDS[p["kind"]].stalls),
                          "hours": (rows.get(p["key"]) or {}).get("hours"),
                          "goods": [{"name": e[0], "kind": e[1], "weight": e[2], "span": list(e[3]), "attrs": e[5]} for e in finds.goods(state, p["key"])]
                          if kinds.KINDS.get(p["kind"]) and kinds.KINDS[p["kind"]].trades else []}
                         for p in worldmap.snapshot(state, settings, None, now)["places"] if not p["heard_only"]]
    if "people" in reads:                                   # who lives in the world (not what they're like), and where
        ctx["people"] = [{"name": c["name"], "kind": c["kind"], "about": c["about"], "home": c["place"], "writes": bool(c["writes"])}
                         for c in state.characters() if c["place"]]                  # a made thing that talks lives nowhere
    if "creations" in reads:
        from . import creations as cr
        things = bound(state)                                   # a creation's workings, by its name: what to ask of it (`stop`)
        ctx["creations"] = [{"name": c["name"], "running": cr.running(c, now), "tended": "upkeep" in c["spec"]["capabilities"], "quality": c["quality"],
                             "description": c["description"], "workings": (things.get(c["name"].lower()) or {}).get("name")} for c in state.creations()]
    if "found" in reads:                                    # where things have turned up for the agent, most often first
        from . import places
        ctx["found"] = [{"item": r["item"], "place": r["place"], "label": places.label(r["place"])}
                        for r in state.db.execute("SELECT item, place FROM place_finds ORDER BY times DESC, last_ts DESC LIMIT 60")]
    if "making" in reads:                                   # what a made thing can do: the engine's menu, as it checks a `creation`
        from . import creations as cr
        ctx["making"] = {"capabilities": cr.menu(False, state), "companion": cr.menu(True)[-1], "companion_from": cr.COMPANION_MIN_DIFFICULTY,
                         "qualities": list(QUALITIES_MADE)}
    if "agents" in reads:                                   # the world's agents, as anyone could see them (others.py: no one's mind)
        from . import others
        ctx["agents"] = others.read(state)
    if "news" in reads:                                     # what anyone could have seen this week (news.py: no one's mind)
        from . import news
        ctx["news"] = news.read(state, now)
    if "joint" in reads:                                    # the plans of this module that others publish naming this agent (joint.py)
        from . import joint
        ctx["joint"] = joint.read(state, m["name"])
    if "answers" in reads:                                  # what each live module can be asked to do (a `request` to one that can't is refused)
        ctx["answers"] = {x["name"]: sorted(x["manifest"].get("answers") or {}) for x in state.modules("live") if x["manifest"].get("answers")}
    if "made" in reads:                                     # the agent's works: what it drew and wrote
        ctx["made"] = [{"title": w["title"], "kind": w["kind"]} for w in state.works(limit=500)]
    if "happenings" in reads:
        from . import happenings as hp
        recent = state.happenings(30)
        ctx["happenings"] = {"recent": [{k: h[k] for k in ("category", "tone", "severity", "ts", "status")} for h in recent],
                             "today": sum(1 for h in recent if h["ts"] >= hp._today_start(now)), "room": hp.room_for(state, settings, now),
                             "can_remember": len(state.memories("diary", limit=hp.MIN_DIARY)) >= hp.MIN_DIARY
                             and any(n["ts"] < now - hp.OLD_NOTE_DAYS * 86400 for n in state.memories("diary", limit=500))}
    if "here" in reads:
        ctx["here"] = here_read(state, settings, now)
    if "abilities" in reads:
        from . import projects as proj
        ctx["abilities"] = {n: proj.level(xp) for n, xp in state.abilities().items()}
    if "visitors" in reads:
        ctx["visitors"] = {"waiting": len(state.pending_inbox())}
    if "wishes" in reads:                                   # what the agent wishes for, still open: [{id, text}]
        ctx["wishes"] = [{"id": w["id"], "text": w["text"]} for w in state.memories("wishlist", status="open", limit=WISHES_READ)]
    if "facts" in reads:
        ctx["facts"] = {o["name"]: o["facts"] for o in state.modules("live") if o["id"] != m["id"] and o["facts"]}
    return ctx


# --- the referee -----------------------------------------------------------------------------------------------------------------
def _text(v, what: str, most: int = TEXT_MAX, lines: bool = False) -> str:
    """A line of text (or, `lines`, a few): a line break inside a line could pass for the engine's own framing (docs/DESIGN-security.md)."""
    if not isinstance(v, str) or not v.strip():
        raise Refused(f"`{what}` is a line of text")
    if len(v) > most:
        raise Refused(f"`{what}` is at most {most} characters")
    if not lines and LINE_BREAK.search(v.strip()):
        raise Refused(f"`{what}` is one line of text")
    return v.strip()


def _size(v) -> int:
    return len(json.dumps(v))


def _day(now: float) -> str:
    return datetime.fromtimestamp(now).strftime("%Y-%m-%d")


def limits(m: dict) -> dict:
    """A module's daily allowance: the engine's own modules run creations that tick every minute."""
    return SHIPPED_PER_DAY if m["author"] == SHIPPED else PER_DAY


def _budget(m: dict, now: float) -> dict:
    b = m["budget"] if m["budget"].get("day") == _day(now) else {"day": _day(now)}
    return {k: b.get(k, 0) for k in PER_DAY} | {"day": b["day"]}


def plan(state, m: dict, result: dict, now: float, hook: str, settings=None) -> list:
    """Check a hook's proposals and return the changes to make, in order; raises Refused (and changes nothing) if any is not allowed."""
    man, budget, changes, cap = m["manifest"], _budget(m, now), [], limits(m)
    if hook.startswith("on_source:"):                         # a source's answer, handed on within the hook that asked: that hook's rights
        _, depth, hook = hook.split(":", 2)
        if "source" in result and int(depth) >= SOURCE_DEPTH:
            raise Refused(f"it may ask its sources {SOURCE_DEPTH} times in one go")
    allowed = set(man["proposes"]) - ({"session"} if hook != "on_action" else set()) | ({"reply"} if hook in ("on_action", "on_request") else set()) \
        | ({"refuse"} if hook == "on_request" else set())
    extra = sorted(set(result) - allowed)
    if extra:
        raise Refused("only on_action can reply" if extra == ["reply"] else "only on_action can start a session" if extra == ["session"]
                      else f"it returned {', '.join(extra)}, which its manifest doesn't propose")
    if "refuse" in result:                                    # a module asked to do something says why it won't
        raise Refused(_text(result["refuse"], "refuse"))
    legacy = []
    if man.get("api", 1) == 1:                              # a manifest from before api 2
        result, legacy = _from_api1(state, m, result)
    if "state" in result:
        if not isinstance(result["state"], dict) or _size(result["state"]) > STATE_MAX:
            raise Refused(f"`state` is an object of at most {STATE_MAX} bytes")
        changes.append(("state", result["state"]))
    if "publish" in result:
        if not isinstance(result["publish"], dict) or _size(result["publish"]) > FACTS_MAX:
            raise Refused(f"`publish` is an object of at most {FACTS_MAX} bytes")
        changes.append(("facts", result["publish"]))
    for key in ("perceive", "log"):
        if key in result:
            if budget[key] >= cap[key]:
                raise Refused(f"it has used today's {cap[key]} `{key}` lines")
            changes.append((key, _log(result[key]) if key == "log" else _text(result[key], key)))
    if isinstance(result.get("event"), str):                  # an event that is only a line for the record (api 1's `log`): a line, as it was
        if budget["log"] >= cap["log"]:
            raise Refused(f"it has used today's {cap['log']} lines for the record")
        changes.append(("log", _text(result["event"], "event")))
    if "store" in result:
        changes.append(("store", _store(state, m["name"], result["store"])))
    if "status" in result:
        changes.append(("standing", _status(result["status"])))
    for key in ("take", "give", "request"):
        if key in result:
            if budget[key] >= cap[key]:
                raise Refused(f"it has used today's {cap[key]} `{key}`")
            changes.append((key, _take(state, man, result[key]) if key == "take" else _give(state, man, result[key]) if key == "give"
                            else _request(state, m, result[key], now)))
    if "session" in result:
        changes.append(("session", _session(state, result["session"], m)))
    if "contribution" in result:
        changes.append(("contribution", _contribution(state, m, result["contribution"])))
    if "practice" in result:
        changes.append(("practice", _practice(result["practice"])))
    if "deplete" in result:
        changes.append(("deplete", _deplete(state, result["deplete"])))
    if "doing" in result:
        changes.append(("doing", _doing(result["doing"])))
    if "whereabouts" in result:
        changes.append(("whereabouts", _whereabouts(state, result["whereabouts"])))
    if "creation" in result:
        if budget["creation"] >= cap["creation"]:
            raise Refused(f"it has made {cap['creation']} things today")
        changes.append(("creation", _creation_made(result["creation"], state, m)))
    if "event" in result and not isinstance(result["event"], str):
        if budget["event"] >= cap["event"]:
            raise Refused(f"it has logged {cap['event']} public events today")
        changes.append(("event", _event(man, result["event"])))
    if "source" in result:
        if budget["source"] >= cap["source"]:
            raise Refused(f"it has asked its sources {cap['source']} times today")
        changes.append(("source", _source(man, result["source"])))
    if "notes" in result:
        changes.append(("notes", _notes(state, result["notes"])))
    if "post" in result:                                      # a page on a thing that stands at a place to be written on (news.py)
        from . import news
        if budget["post"] >= cap["post"]:
            raise Refused(f"it has posted {cap['post']} times today")
        try:
            changes.append(("post", news.check(state, result["post"])))
        except ValueError as e:
            raise Refused(str(e)) from None
    for key in ("character", "letter"):
        if key in result:
            if budget[key] >= cap[key]:
                raise Refused(f"it has used today's {cap[key]} `{key}`")
            changes.append((key, _character(state, result[key]) if key == "character" else _letter(state, result[key])))
    if result.get("wake"):
        if budget["wake"] >= cap["wake"]:
            raise Refused(f"it has woken {world_pack.active().agent.name} {cap['wake']} times today")
        changes.append(("wake", True))
    if "schedule" in result and result["schedule"] is not None:
        at = result["schedule"]
        if not isinstance(at, (int, float)) or isinstance(at, bool) or at <= now - 60:
            raise Refused("`schedule` is a time (seconds, like ctx['now']) still to come")
        changes.append(("due", float(at)))
    if "offer" in result:
        offers = result["offer"]
        if not isinstance(offers, list) or len(offers) > OFFERS_MAX or not all(
                isinstance(o, dict) and OFFER_NAME.match(str(o.get("name") or "")) and isinstance(o.get("help"), str) for o in offers):
            raise Refused(f"`offer` is a list of at most {OFFERS_MAX} {{name, help}}; a name is a few lowercase words")
        changes.append(("offers", [{"name": o["name"], "help": _text(o["help"], "offer help")} for o in offers]))
    if "runtime" in result:
        changes.append(("runtime", _runtime(result["runtime"])))
    if "show" in result:
        shown = _show(result["show"])
        if m["author"] == "agent" and any(o["at"]["place"] != "subject" for o in shown):
            raise Refused("your things show themselves where they are: `at.place` is \"subject\"")
        changes.append(("show", shown))
    voices = m.get("voices") or []
    if "voices" in result:
        voices = _voices(state, m, result["voices"])
        changes.append(("voices", voices))
    if "speak" in result:
        if budget["speak"] >= cap["speak"]:
            raise Refused(f"it has used today's {cap['speak']} `speak`")
        changes.append(("speak", _speak(voices, result["speak"])))
    if "ask" in result:
        if budget["ask"] >= cap["ask"]:
            raise Refused(f"it has used today's {cap['ask']} `ask`")
        if len(m.get("asks") or []) >= ASKS_WAITING:
            raise Refused(f"it already has {ASKS_WAITING} questions waiting for words")
        changes.append(("ask", _ask(result["ask"])))
    if "happen" in result:
        from . import happenings as hp
        if budget["happen"] >= cap["happen"]:
            raise Refused(f"it has used today's {cap['happen']} `happen`")
        if m.get("happen"):
            raise Refused("its last happening is still being written")
        why = hp.room_for(state, settings, now) if settings is not None else "happenings can't be checked here"
        if why:
            raise Refused(f"nothing can happen now: {why}")
        try:
            hp.shape(result["happen"])                         # the world is checked when it's written (or it's dropped, saying why)
        except ValueError as e:
            raise Refused(str(e)) from None
        p = result["happen"]
        changes.append(("happen", {k: p[k] for k in ("category", "tone", "severity", "effects", "about", "names", "fallback", "night") if k in p}))
    if "affect" in result:
        if budget["affect"] >= cap["affect"]:
            raise Refused(f"it has used today's {cap['affect']} `affect`")
        changes.append(("affect", _affect(result["affect"])))
    for key, _ in legacy:                                     # an api 1 module's old proposals, checked and counted as api 2's
        if budget[key] >= cap[key]:
            raise Refused(f"it has used today's {cap[key]} `{key}`")
    changes += legacy
    if "reply" in result:
        changes.append(("reply", _text(result["reply"], "reply", REPLY_MAX, lines=True)))
    return changes


def _number(v, lo: float, hi: float) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and lo <= v <= hi


def _affect(v) -> dict:
    """How the agent is: a little of any of its stats either way (the world's own: stats.py), a mood."""
    names = list(stats_mod.declared())
    if not isinstance(v, dict) or not v or set(v) - {*names, "mood"}:
        raise Refused("`affect` is {" + ", ".join(f"{n}?" for n in [*names, "mood"]) + "}")
    for k in names:
        if k in v and not _number(v[k], -AFFECT_ENERGY, AFFECT_ENERGY):
            raise Refused(f"`affect.{k}` is a number from -{AFFECT_ENERGY} to {AFFECT_ENERGY}")
    if "mood" in v and not (isinstance(v["mood"], str) and v["mood"].strip() and len(v["mood"]) <= 40):
        raise Refused("`affect.mood` is a word or two")
    return {k: (v[k].strip() if k == "mood" else float(v[k])) for k in v}


def _find(man, v) -> dict:
    """Something found: only what its manifest says it may find, one or two at a time."""
    if not isinstance(v, dict) or not isinstance(v.get("item"), str):
        raise Refused("`find` is {item, qty}")
    item = v["item"].strip().lower()
    if item not in man.get("finds", []):
        raise Refused(f"it can only find: {', '.join(man.get('finds', []))}")
    qty = v.get("qty", 1)
    if qty not in (1, 2) or isinstance(qty, bool):
        raise Refused("`find.qty` is 1 or 2")
    return {"item": item, "qty": qty}


def _from_api1(state, m: dict, result: dict) -> tuple[dict, list]:
    """An api 1 module's old proposals made into api 2's (docs/DESIGN-engine-audit.md, D), held to the old limits: what it uses up
    (`consume`, as its `consumes` allows) and parts with go out as a `take`, what it finds (`find`, only its `finds`) comes in as a
    `give`, coins either way. Returns the rest of what it proposed and the checked changes."""
    man, rest = m["manifest"], {k: v for k, v in result.items() if k not in ("consume", "find", "coins", "part_with")}
    take, give = [], []
    if "consume" in result:
        want, may = result["consume"], man.get("consumes") or {}
        if not isinstance(want, dict):
            raise Refused("`consume` maps item names to quantities")
        for name, qty in want.items():
            limit = may.get(name, may.get("*"))
            if limit is None:
                raise Refused(f"its manifest doesn't let it use up {name}")
            if not isinstance(qty, int) or isinstance(qty, bool) or not 1 <= qty <= limit:
                raise Refused(f"it may use up 1 to {limit} {name} at a time")
            take += _take(state, {"belongings": {"takes": ["material"], "most": limit}}, [{"item": name, "qty": qty, "kind": "material"}])
    if "part_with" in result:
        v = result["part_with"]
        if not isinstance(v, dict) or set(v) != {"creation", "to"} or not isinstance(v["creation"], str):
            raise Refused("`part_with` is {creation, to}")
        take += _take(state, {"belongings": {"takes": ["creation"]}}, [v])
    if "coins" in result:
        v, most = result["coins"], (man.get("belongings") or {}).get("coins", 0)
        if not isinstance(v, int) or isinstance(v, bool) or v == 0 or abs(v) > most:
            raise Refused(f"`coins` is a whole number of coins to the agent (or less than 0, from it), at most {most} either way")
        if v < 0:
            take += _take(state, {"belongings": {"coins": most}}, [{"coins": -v}])
        else:
            give.append({"coins": v})
    if "find" in result:
        f = _find(man, result["find"])
        give.append({"item": f["item"], "qty": f["qty"], "kind": "material", "description": f"found by your {man.get('subject') or m['name']}",
                     "attrs": {}})
    return rest, [(k, v) for k, v in (("take", take), ("give", give)) if v]



def _log(v):
    """A line for the event log: text, or {text, kind, feel?}: a kind of moment (a first of its kind may be the pack's: content.json's
    `module_firsts`), and how it moves the agent's feelings a little."""
    if not isinstance(v, dict):
        return _text(v, "log")
    if set(v) - {"text", "kind", "feel", "items", "tool"} or not KIND_WORD.match(str(v.get("kind") or "")):
        raise Refused("`log` is a line, or {text, kind, feel?, items?, tool?}: kind is a word (lowercase letters and underscores)")
    items = v.get("items")
    if items is not None and (not isinstance(items, list) or len(items) > GIVE_LINES or not all(
            isinstance(x, dict) and isinstance(x.get("name"), str) and x["name"].strip() and _number(x.get("qty", 1), 0, 1000) for x in items)):
        raise Refused(f"`log.items` is a list of up to {GIVE_LINES} {{name, qty}}: what came of it")
    if v.get("tool") is not None and not TOOL_NAME.match(str(v["tool"])):
        raise Refused("`log.tool` is the name of the tool the moment comes of")
    feel = v.get("feel") or {}
    from . import emotions as emo
    if not isinstance(feel, dict) or any(k not in emo.NAMES or not isinstance(n, int) or isinstance(n, bool) or not -FEEL_MOST <= n <= FEEL_MOST
                                         for k, n in feel.items()):
        raise Refused(f"`log.feel` maps emotions ({', '.join(emo.NAMES)}) to whole numbers from -{FEEL_MOST} to {FEEL_MOST}")
    return {"text": _text(v.get("text"), "log.text", LOG_MAX), "kind": v["kind"], **({"feel": feel} if feel else {}),
            **({"items": [{"name": x["name"].strip()[:40], "qty": x.get("qty", 1)} for x in items]} if items is not None else {}),
            **({"tool": v["tool"]} if v.get("tool") else {})}


def _store(state, name: str, v) -> dict:
    """Changes to a module's collections: {collection: {key: value or null}}, within its size."""
    shape = f"`store` is {{collection: {{key: value or null}}}}: up to {STORE_COLLECTIONS} collections (lowercase words) of {STORE_KEYS} keys"
    if not isinstance(v, dict) or not all(isinstance(c, str) and COLLECTION.match(c) and isinstance(keys, dict)
                                          and all(isinstance(k, str) and STORE_KEY.match(k) for k in keys) for c, keys in v.items()):
        raise Refused(shape)
    merged = state.store(name)
    for c, keys in v.items():
        coll = merged.setdefault(c, {})
        for k, val in keys.items():
            coll.pop(k, None) if val is None else coll.__setitem__(k, val)
    merged = {c: keys for c, keys in merged.items() if keys}
    if len(merged) > STORE_COLLECTIONS or any(len(keys) > STORE_KEYS for keys in merged.values()):
        raise Refused(shape)
    if _size(merged) > STORE_MAX:
        raise Refused(f"its store would be over {STORE_MAX} bytes")
    return v


def _status(v) -> dict:
    """What the agent sees every time while it holds: a titled section of the prompt, replaced on each call ({} clears it)."""
    if v == {} or v is None:
        return {}
    if not isinstance(v, dict) or set(v) - {"title", "lines", "ready", "next_at"} or not isinstance(v.get("lines"), list) \
            or len(v["lines"]) > STATUS_LINES or not isinstance(v.get("ready", False), bool) \
            or (v.get("next_at") is not None and not _number(v["next_at"], 0, 1e12)):
        raise Refused(f"`status` is {{title, lines, ready?, next_at?}}: up to {STATUS_LINES} lines; ready says something waits for "
                      f"{world_pack.active().agent.name} now, next_at when something next will")
    title = _text(v.get("title"), "status.title")
    if len(title) > STATUS_TITLE:
        raise Refused(f"`status.title` is at most {STATUS_TITLE} characters")
    return {"title": title, "lines": [_text(x, "status line", STATUS_LINE_MAX) for x in v["lines"]], "ready": v.get("ready", False),
            **({"next_at": float(v["next_at"])} if v.get("next_at") is not None else {})}


TAKE_SHAPE = "each thing in `take` is {item, qty?, kind?}, {coins} or {creation, to}"


def _coins_of(key: str, b: dict, v) -> int:
    most = b.get("coins", 0)
    if not isinstance(v, int) or isinstance(v, bool) or not 1 <= v <= most:
        raise Refused(f"`{key}` coins is a whole number from 1 to {most}")
    return v


def _take(state, man: dict, v) -> list:
    """What goes out of the agent's belongings (api 2): things of the kinds the manifest takes, only what the agent has ({id, qty,
    name}); coins, at most the manifest's `coins` a call ({coins}); one of the agent's creations, to someone ({creation, to})."""
    b, name = man["belongings"], world_pack.active().agent.name
    if not isinstance(v, list) or not 1 <= len(v) <= GIVE_LINES:
        raise Refused(f"`take` is a list of up to {GIVE_LINES} {{item, qty}}, {{coins}} or {{creation, to}}")
    out, coins = [], 0
    for x in v:
        if not isinstance(x, dict) or not (set(x) == {"coins"} or "creation" in x and set(x) <= {"creation", "to"}
                                           or isinstance(x.get("item"), str) and set(x) <= {"item", "qty", "kind"}):
            raise Refused(TAKE_SHAPE)
        if "coins" in x:
            coins += _coins_of("take", b, x["coins"])
            if state.coins() < coins:
                raise Refused(f"{name} has only {state.coins()} coins")
            out.append({"coins": x["coins"]})
            continue
        if "creation" in x:
            if "creation" not in b["takes"]:
                raise Refused(f"it can only take: {', '.join(b['takes']) or 'nothing'}")
            if not isinstance(x["creation"], str) or "to" not in x:
                raise Refused("`take` of a creation is {creation, to}: who has it now")
            c = _creation(state, x["creation"])
            if not c:
                raise Refused(f"{name} has no creation called {x['creation']!r}")
            out.append({"creation": c["name"], "to": _text(x["to"], "take.to")})
            continue
        qty, kind = x.get("qty", 1), x.get("kind")
        if not isinstance(qty, int) or isinstance(qty, bool) or not 1 <= qty <= b["most"]:
            raise Refused(f"`take` qty is 1 to {b['most']}")
        if kind is not None and kind not in b["takes"]:
            raise Refused(f"it can only take: {', '.join(b['takes']) or 'nothing'}")
        item, err = state.find_item(x["item"], kind=kind)
        if not item and err.startswith("which one"):
            raise Refused(err)
        if item and item["kind"] not in b["takes"]:
            raise Refused(f"it can only take: {', '.join(b['takes']) or 'nothing'}")
        if not item or item["qty"] < qty:
            raise Refused(f"you need {qty} {item['name'] if item else x['item']} for that" + (f" (you have {item['qty']})" if item else ""))
        out.append({"id": item["id"], "qty": qty, "name": item["name"]})
    return out


def _built_in_places() -> set:
    from . import finds
    return set(finds.loot())


def _give(state, man: dict, v) -> list:
    """What comes into the agent's belongings (api 2): things of the kinds the manifest gives, a few at a time, with plain attributes;
    coins, at most the manifest's `coins` a call ({coins})."""
    b = man["belongings"]
    if not isinstance(v, list) or not 1 <= len(v) <= GIVE_LINES:
        raise Refused(f"`give` is a list of up to {GIVE_LINES} {{item, qty, kind, description?, attrs?}}")
    out = []
    for x in v:
        if isinstance(x, dict) and set(x) == {"coins"}:                     # coins to the agent
            out.append({"coins": _coins_of("give", b, x["coins"])})
            continue
        if not isinstance(x, dict) or set(x) - {"item", "qty", "kind", "description", "attrs", "at"}:
            raise Refused("each thing in `give` is {item, qty, kind, description?, attrs?, at?} or {coins}")
        if x.get("at") is not None and (not isinstance(x["at"], str) or not state.place_row(x["at"]) and x["at"] not in _built_in_places()):
            raise Refused("`give.at` is the key of the place it was found")
        name = _text(x.get("item"), "give.item")
        if len(name) > 40:
            raise Refused("`give.item` is a name of at most 40 characters")
        if x.get("kind") not in b["gives"]:
            raise Refused(f"it can only give: {', '.join(b['gives']) or 'nothing'}")
        qty = x.get("qty", 1)
        if not isinstance(qty, int) or isinstance(qty, bool) or not 1 <= qty <= b["most"]:
            raise Refused(f"`give` qty is 1 to {b['most']}")
        out.append({"item": name, "qty": qty, "kind": x["kind"], "description": _text(x["description"], "give.description") if x.get("description") else "",
                    "attrs": _attrs(x.get("attrs") or {}), **({"at": x["at"]} if x.get("at") else {})})
    return out


def _as_known(g: dict) -> dict:
    """A given thing's attributes: what it was given with, or (none) the world's own for a thing it knows by that name and kind (a find
    table's carrot seeds plant like the ones the agent could find), and the world's defaults for its kind."""
    from . import finds
    from .state import name_key
    from .world import normalize_attrs
    known = next((e for table in finds.loot().values() for e in table if name_key(e[0]) == name_key(g["item"]) and e[1] == g["kind"]), None)
    return normalize_attrs(g["item"], g["kind"], g["attrs"] or (dict(known[5]) if known else {}))


def _attrs(a) -> dict:
    """A given thing's attributes: plain values, and `restores` only naming the world's stats."""
    plain = (int, float, str, bool)
    stats = stats_mod.declared()
    if not isinstance(a, dict) or len(a) > ATTRS_MAX or _size(a) > 500 or not all(
            KIND_WORD.match(str(k)) and (isinstance(v, plain) if k != "restores" else
                                         isinstance(v, dict) and all(s in stats and _number(n, 0, 1) for s, n in v.items()))
            for k, v in a.items()):
        raise Refused(f"`attrs` is up to {ATTRS_MAX} plain values; `restores` maps the world's stats ({', '.join(stats)}) to 0 to 1")
    return a


def _request(state, m: dict, v, now: float | None = None) -> dict:
    """Something asked of another live module, which answers it in its on_request; with `to`, of the same module's instance of another
    agent, between the parties of a plan (joint.py)."""
    if not isinstance(v, dict) or set(v) - {"module", "what", "args", "to", "plan"} or not isinstance(v.get("args", {}), dict) \
            or _size(v.get("args", {})) > ARGS_MAX or ("plan" in v) != ("to" in v) or ("plan" in v and not _plan_id(v["plan"])):
        raise Refused("`request` is {module, what, args?}" + (", or {module, what, args?, to, plan} to the same module of another's"
                                                             if isinstance(v, dict) and ("to" in v or "plan" in v) else ""))
    if "to" in v:
        from . import joint
        if v.get("module") != m["name"]:
            raise Refused(f"a `request` with `to` asks the same module of someone else's ({m['name']})")
        other = joint.agent(v["to"])
        if other is None:
            raise Refused(f"there is no one called {v['to']!r} to ask")
        answering(state, m["name"], v.get("what"))
        me = world_pack.active().agent.name
        if not joint.shared(state, other, m["name"], v["plan"]):
            raise Refused(f"{me} and {other.identity.name} aren't together on plan {v['plan']}")
        if joint.asked(state, other.identity.key, now or time.time()) >= joint.JOINT_REQUESTS_PER_DAY:
            raise Refused(f"it has asked {other.identity.name} {joint.JOINT_REQUESTS_PER_DAY} times today")
        return {"module": m["name"], "what": v["what"], "args": v.get("args", {}), "to": v["to"], "plan": v["plan"]}
    target = answering(state, v.get("module"), v.get("what"))
    if target["id"] == m["id"]:
        raise Refused("a module changes its own state itself, not by asking")
    return {"module": target["name"], "what": v["what"], "args": v.get("args", {})}


def answering(state, name, what) -> dict:
    """The live module called `name` that answers `what`; raises Refused saying why there isn't one."""
    target = live_named(state, str(name or ""))
    if not target:
        raise Refused(f"there is no live module called {name!r}")
    answers = target["manifest"].get("answers") or {}
    if what not in answers:
        raise Refused(f"{target['name']} answers: {', '.join(answers) or 'nothing'}")
    return target


def here_read(state, settings, now: float) -> dict | None:
    """The place the agent is at, as a module may know it (None on the way somewhere): what it is, what it holds, how picked over."""
    from . import finds, places
    from .state import name_key
    key = places.present_at(state)
    if key is None:
        return None
    p = places.here(state, settings, None)
    from . import place_kinds
    kind = place_kinds.KINDS.get(places.kind_of(state, key))                # what kind of place it is (a shop, a market) for what it allows
    lo, hi = finds.session_for(state, key)
    most, refill = finds.capacity(state, key)
    from . import worldmap
    kinds_ = {q["key"]: q["kind"] for q in worldmap.snapshot(state, settings, None, now)["places"]}
    return {"key": key, "label": places.label(key), "kind": kinds_.get(key, ""),
            "open": places.open_now(p, settings), "verbs": {v: list(x) for v, x in p.verbs.items()},
            "finds": [list(e[:3]) + [list(e[3]), e[4], e[5]] for e in finds.goods(state, key)],
            "weights": {name_key(e[0]): e[2] for table in finds.loot().values() for e in table},
            "stock": round(finds.stock(state, key, now), 2), "full_at": finds.full_yield_at(state, key),
            "gerund": finds.verb_for(state, key), "session": [lo, hi], "capacity": most, "refill": refill, "shop_hours": bool(kind and kind.shop_hours), "trades": bool(kind and kind.trades),
            "stalls": bool(kind and kind.stalls)}


def _practice(v) -> dict:
    """Practice at the world's abilities: minutes each, a few hours at most a call."""
    from . import projects as proj
    known = proj.abilities()
    if not isinstance(v, dict) or not v or any(k not in known or not _number(n, 0, PRACTICE_MOST) for k, n in v.items()) \
            or sum(v.values()) > PRACTICE_MOST:
        raise Refused(f"`practice` maps abilities ({', '.join(known) or 'this world has none'}) to minutes, {PRACTICE_MOST} in all at most")
    return {k: float(n) for k, n in v.items()}


def _deplete(state, v) -> dict:
    """Draw down what a place holds (the place the agent is at, unless it says)."""
    from . import places
    if not isinstance(v, dict) or set(v) - {"amount", "place"} or not _number(v.get("amount"), 0, DEPLETE_MOST):
        raise Refused(f"`deplete` is {{amount (0 to {DEPLETE_MOST}), place?}}")
    place = v.get("place") or places.present_at(state)
    if not isinstance(place, str) or not place:
        raise Refused("`deplete.place` is a place's key (the agent is between places)")
    return {"place": place, "amount": float(v["amount"])}


def _doing(v) -> dict:
    """What the agent is doing now, as the engine's own tools say it."""
    if not isinstance(v, dict) or set(v) - {"activity", "description"} or not KIND_WORD.match(str(v.get("activity") or "")):
        raise Refused("`doing` is {activity (a word), description}")
    return {"activity": v["activity"], "description": _text(v.get("description"), "doing.description")}


def _character(state, v) -> dict:
    """Someone new in the world: a name nobody has (and not the agent's), a word for their role (the module's: villager, neighbor), who
    they are (private to the engine and this module), what the agent would know of them, where they live (`home`: a place in the
    world; without one they get a home of their own, places.py), and perhaps a first letter."""
    if not isinstance(v, dict) or set(v) - {"name", "kind", "persona", "about", "home", "writes", "letter", "mentions_place"}:
        raise Refused("`character` is {name, kind (a word for their role), persona, about, home?, writes?, letter?, mentions_place?}")
    if not isinstance(v.get("writes", False), bool) or (v.get("letter") is not None and v.get("writes") is not True):
        raise Refused("`character.writes` is true for someone letters go between, and a first `letter` needs it")
    if not isinstance(v.get("kind"), str) or not KIND_WORD.match(v["kind"]) or v["kind"] == "creation":
        raise Refused("`character.kind` is a word for their role (villager, neighbor...), not creation")
    home = v.get("home")
    if home is not None:
        from . import places
        home = places.home_key() if home == "home" else home
        if not isinstance(home, str) or not (home == places.home_key() or home in places._start_keys() or state.place_row(home)):
            raise Refused(f"`character.home` is a place in the world, not {v.get('home')!r}")
    name = _text(v.get("name"), "character.name")
    if len(name) > 40:
        raise Refused("`character.name` is at most 40 characters")
    if name.lower() == world_pack.active().agent.name.lower() or any(c["name"].lower() == name.lower() for c in state.characters()):
        raise Refused(f"someone called {name} is already in the world")
    for key, most in (("persona", 800), ("about", 160), ("letter", 1200)):
        if (key != "letter" or v.get(key) is not None) and (not isinstance(v.get(key), str) or not v[key].strip() or len(v[key]) > most):
            raise Refused(f"`character.{key}` is a line of text of at most {most} characters")
    if v.get("mentions_place") is not None and not isinstance(v["mentions_place"], dict):
        raise Refused("`character.mentions_place` is the place their words point to, as an ask with `mentions` gave it")
    return {"name": name, "kind": v["kind"], "persona": v["persona"].strip(), "about": v["about"].strip(), **({"home": home} if home else {}),
            **({"writes": True} if v.get("writes") else {}),
            **({"letter": v["letter"].strip()} if v.get("letter") else {}), **({"mentions_place": v["mentions_place"]} if v.get("mentions_place") else {})}


def _letter(state, v) -> dict:
    """Someone the agent writes to writes first (the engine writes it, as it answers letters), when none of theirs is already on the way."""
    if not isinstance(v, dict) or set(v) != {"from"} or not isinstance(v["from"], str):
        raise Refused("`letter` is {from: the name of someone who writes to the agent}")
    ch = next((c for c in state.correspondents() if c["name"].lower() == v["from"].strip().lower()), None)
    if not ch:
        raise Refused(f"nobody called {v['from']!r} writes to {world_pack.active().agent.name}")
    return {"from": ch["name"]}






def _whereabouts(state, v) -> dict:
    """Where the characters it speaks for are just now, if not where they live (a neighbour at a market stall): {name: {at, doing}}."""
    names = {c["name"] for c in state.characters() if c["kind"] != "creation"}
    if not isinstance(v, dict) or len(v) > 8 or not all(
            k in names and isinstance(x, dict) and set(x) <= {"at", "doing"} and isinstance(x.get("at"), str) and x["at"].strip()
            and isinstance(x.get("doing", ""), str) and len(x.get("doing", "")) <= TEXT_MAX for k, x in v.items()):
        raise Refused("`whereabouts` maps people in the world to {at: a place's key, doing?}; {} when they are all at home")
    return {k: {"at": x["at"].strip(), **({"doing": x["doing"].strip()} if x.get("doing", "").strip() else {})} for k, x in v.items()}


def _creation_made(v, state=None, m: dict | None = None) -> dict:
    """One of the agent's creations, made: its design (the engine checks it as it checks the narrator's: sanitize_spec) and what it was
    made of ({id?, name, goal?, difficulty, stages?}: what a world effect or an ability may need of it)."""
    from .projects import QUALITIES
    shape = ("`creation` is {name, description, quality, capabilities?, quirks?, scars?, made_of: {id?, name, goal?, difficulty (1 to 5), "
             "stages?}}: quality is one of " + ", ".join(QUALITIES))
    made_with = None
    if isinstance(v, dict) and "made_with" in v and state is not None and m is not None:              # the parties it was made with, as far as the ledger confirms (joint.py)
        from . import joint
        w = v["made_with"]
        if not isinstance(w, dict) or set(w) != {"plan", "who"} or not _plan_id(w["plan"]) or not isinstance(w["who"], list) \
                or len(w["who"]) > joint.PARTIES_MAX + 1 or not all(isinstance(k, str) for k in w["who"]):
            raise Refused("`creation.made_with` is {plan, who}: a plan it publishes and the keys of those it was made with")
        me = world_pack.active().agent.key
        did = {r["who"] for r in joint.ledger(state, me, m["name"], w["plan"])} - {me}
        made_with = [k for k in dict.fromkeys(w["who"]) if k in did]
        v = {k: x for k, x in v.items() if k != "made_with"}
    of = v.get("made_of") if isinstance(v, dict) else None
    strs = lambda x, n: isinstance(x, list) and len(x) <= n and all(isinstance(i, str) for i in x)  # noqa: E731
    if not isinstance(v, dict) or set(v) - {"name", "description", "quality", "capabilities", "quirks", "scars", "made_of"} \
            or v.get("quality") not in QUALITIES or not isinstance(v.get("name"), str) or not isinstance(v.get("description"), str) \
            or not isinstance(v.get("capabilities", []), list) or len(v.get("capabilities", [])) > 6 or _size(v) > EVENT_MAX \
            or not strs(v.get("quirks", []), 5) or not strs(v.get("scars", []), 5) or not isinstance(of, dict) \
            or set(of) - {"id", "name", "goal", "difficulty", "stages"} or not isinstance(of.get("name"), str) or not of["name"].strip() \
            or not _number(of.get("difficulty"), 1, 5) or not isinstance(of.get("goal", ""), str) or not strs(of.get("stages", []), 8) \
            or not (of.get("id") is None or (isinstance(of["id"], int) and not isinstance(of["id"], bool))):
        raise Refused(shape)
    return {"raw": {k: v.get(k) for k in ("name", "description", "capabilities", "quirks")}, "quality": v["quality"], "scars": list(v.get("scars", [])),
            **({"made_with": made_with} if made_with is not None else {}),
            "made_of": {"id": of.get("id"), "name": of["name"].strip(), "goal": of.get("goal", ""), "difficulty": int(of["difficulty"]),
                        "stages": [{"name": n} for n in of.get("stages", [])]}}


def engine_event_kinds() -> set:
    """The kinds of event the engine logs itself, which a module's own can't be called."""
    from .memory import RECALL_EVENT_KINDS
    return set(pv.EVENT_FIELDS) | set(RECALL_EVENT_KINDS) | {"tool", "tool_error", "error", "recovered", "felt"}


def _event(man: dict, v) -> dict:
    """An event of a kind the manifest logs (its data, at most EVENT_MAX bytes), how the engine reads it (`read`), and the expectations it
    settles (each {kind, subject, expected, actual, error, surprise}: what was guessed and how it came out, for the agent's sense of its own
    judgement)."""
    shape = (f"`event` is {{kind, data, read?, expect?}}: kind is one it logs ({', '.join(man.get('logs', [])) or 'none'}), data at most "
             f"{EVENT_MAX} bytes, and up to 2 expectations")
    if not isinstance(v, dict) or set(v) - {"kind", "data", "expect", "read"} or v.get("kind") not in man.get("logs", []) \
            or not isinstance(v.get("data"), dict) or "by" in v["data"] or "read" in v["data"] or _size(v["data"]) > EVENT_MAX:
        raise Refused(shape)
    read = _read(v.get("read") or {})
    expect = v.get("expect") or []
    if not isinstance(expect, list) or len(expect) > 2 or not all(
            isinstance(e, dict) and set(e) <= {"kind", "subject", "group", "expected", "actual", "error", "surprise", "phrase"} and e.get("kind") in EXPECT_KINDS
            and isinstance(e.get("group", ""), str) and len(e.get("group", "")) <= 40
            and isinstance(e.get("subject"), str) and e["subject"].strip() and isinstance(e.get("actual"), str) and _number(e.get("error"), -100, 100)
            and e.get("surprise") in (None, "better", "worse", "longer", "shorter", "higher", "lower") and isinstance(e.get("expected"), (str, int, float)) for e in expect):
        raise Refused(shape)
    return {"kind": v["kind"], "data": {**v["data"], **({"read": read} if read else {})}, "expect": [dict(e) for e in expect]}


def _read(v) -> dict:
    """How the engine reads a module's event (READ_KEYS): checked, and only what was given."""
    from . import emotions as emo
    if not isinstance(v, dict) or set(v) - set(READ_KEYS):
        raise Refused(f"`event.read` is {{{', '.join(k + '?' for k in READ_KEYS)}}}")
    out = {}
    for k in ("line", "moment", "goal", "public"):
        if v.get(k) is not None:
            out[k] = _text(v[k], f"event.read.{k}", READ_TEXT)
    if "importance" in v:
        if not isinstance(v["importance"], int) or isinstance(v["importance"], bool) or not 1 <= v["importance"] <= 9:
            raise Refused("`event.read.importance` is a whole number from 1 to 9")
        out["importance"] = v["importance"]
    given = lambda k, empty: empty if v.get(k) is None else v[k]  # noqa: E731
    feel = given("feel", {})
    if not isinstance(feel, dict) or any(k not in emo.NAMES or not isinstance(n, int) or isinstance(n, bool) or not -READ_FEEL_MOST <= n <= READ_FEEL_MOST
                                         for k, n in feel.items()):
        raise Refused(f"`event.read.feel` maps emotions ({', '.join(emo.NAMES)}) to whole numbers from -{READ_FEEL_MOST} to {READ_FEEL_MOST}")
    if feel:
        out["feel"] = dict(feel)
    firsts = given("firsts", [])
    if not isinstance(firsts, list) or len(firsts) > READ_FIRSTS or not all(
            isinstance(f, dict) and set(f) <= {"key", "label", "major"} and isinstance(f.get("key"), str) and FIRST_KEY.match(f["key"])
            and isinstance(f.get("label"), str) and f["label"].strip() and len(f["label"]) <= 120 and isinstance(f.get("major", False), bool) for f in firsts):
        raise Refused(f"`event.read.firsts` is up to {READ_FIRSTS} {{key, label, major?}}: label reads after \"the first time you\"")
    if firsts:
        out["firsts"] = [{"key": f["key"], "label": f["label"].strip(), "major": f.get("major", False)} for f in firsts]
    tally = given("tally", [])
    if not isinstance(tally, list) or len(tally) > READ_TALLY or not all(
            isinstance(x, dict) and set(x) == {"group", "name", "outcome"} and x["group"] in TALLY_GROUPS and isinstance(x["name"], str)
            and x["name"].strip() and len(x["name"]) <= 40 and x["outcome"] in TALLY_OUTCOMES for x in tally):
        raise Refused(f"`event.read.tally` is up to {READ_TALLY} {{group ({', '.join(TALLY_GROUPS)}), name, outcome ({', '.join(TALLY_OUTCOMES)})}}")
    if tally:
        out["tally"] = [dict(x) for x in tally]
    counts = given("counts", {})
    if not isinstance(counts, dict) or len(counts) > READ_COUNTS or not all(
            isinstance(k, str) and KIND_WORD.match(k) and _number(n, 0, 10_000) for k, n in counts.items()):
        raise Refused(f"`event.read.counts` maps up to {READ_COUNTS} names (lowercase words) to numbers: the day's counts")
    if counts:
        out["counts"] = {k: n for k, n in counts.items()}
    if v.get("precedent") is not None:                      # what was faced, what was tried, how it went (docs/DESIGN-precedents.md)
        from . import precedents
        try:
            out["precedent"] = precedents.check(v["precedent"])
        except ValueError as e:
            raise Refused(f"`event.read.precedent`: {e}") from None
    return out


def _source(man: dict, v) -> dict:
    """One question to a source the manifest names: {name, op, args?}. The engine asks it and hands the answer to on_source."""
    if not isinstance(v, dict) or set(v) - {"name", "op", "args"} or v.get("name") not in man.get("sources", []) or not isinstance(v.get("op"), str) \
            or not KIND_WORD.match(v["op"]) or not isinstance(v.get("args", {}), dict) or _size(v.get("args", {})) > SOURCE_ARGS_MAX:
        raise Refused(f"`source` is {{name, op, args?}}: name is one of its sources ({', '.join(man.get('sources', [])) or 'none'})")
    return {"name": v["name"], "op": v["op"], "args": dict(v.get("args", {}))}


def _notes(state, v) -> dict:
    """A line about each of some people, which the agent sees beside their name and which they may bring up when they write or talk."""
    names = {c["name"] for c in state.characters() if c["kind"] != "creation"}
    if not isinstance(v, dict) or len(v) > 8 or not all(k in names and isinstance(x, str) and x.strip() and len(x) <= 300 for k, x in v.items()):
        raise Refused("`notes` maps people in the world to a line (at most 300 characters); {} clears them")
    return {k: " ".join(x.split()) for k, x in v.items()}


def whereabouts(state, name: str) -> dict | None:
    """Where a live module says a character is just now ({at, doing?}), or None."""
    return next((m["whereabouts"][name] for m in state.modules("live") if name in (m.get("whereabouts") or {})), None)


def queue_request(state, name: str, what: str, args: dict, by: str = "engine") -> bool:
    """Ask a live module, on its next step, to do something it answers (the night pass pausing a project). False if none answers it."""
    target = live_named(state, name)
    if not target or what not in (target["manifest"].get("answers") or {}):
        return False
    state.update_module(target["id"], requests=(target.get("requests") or [])[-9:] + [{"what": what, "args": args, "from": by, "ts": time.time()}])
    return True


def published(state, key: str, default=None):
    """What live modules publish as the world's `key` (the `sky` module's `weather` and `season`): the first that has it, else `default`."""
    for m in state.modules("live"):
        if key in (m.get("facts") or {}):
            return m["facts"][key]
    return default


NEEDS_MOST = 12


def _needs(raw) -> dict:
    """A plan's `needs` as {a thing's name: how many}: well-formed entries only, NEEDS_MOST at most."""
    if not isinstance(raw, dict):
        return {}
    out = {}
    for name, qty in raw.items():
        if isinstance(name, str) and 0 < len(name.strip()) <= 60 and isinstance(qty, int) and not isinstance(qty, bool) and qty > 0:
            out[name.strip()] = qty
    return dict(list(out.items())[:NEEDS_MOST])


def plans(state, module: str | None = None) -> list[dict]:
    """What live modules publish as the agent's `plans` (the crafting module's projects; a world's repairs or expeditions), for the night
    pass to look after: [{module, id, name, status, last_touched, progress, about, can, limit, needs}]. `can` is which of pause and resume the
    module answers (asked with {"plan": id}); `limit` the most it lets go at once (its `plan_limit`), or None. Malformed ones are left out.
    With `module`, only that module's (looked up by name: what joint.py asks of every other agent on every module call)."""
    from . import joint
    out, met = [], []

    def known() -> set:
        if not met:
            met.append(joint.met_keys(state))
        return met[0]
    for m in state.modules("live") if module is None else state.live_modules_named(module):   # one module's: a narrow read
        facts = m.get("facts") or {}
        raw = facts.get("plans")
        if not isinstance(raw, list):
            continue
        can = [w for w in ("pause", "resume") if w in (m["manifest"].get("answers") or {})]
        limit = facts.get("plan_limit") if isinstance(facts.get("plan_limit"), int) and not isinstance(facts.get("plan_limit"), bool) else None
        for p in raw:
            if not (isinstance(p, dict) and _plan_id(p.get("id")) and isinstance(p.get("name"), str) and p["name"].strip()
                    and isinstance(p.get("status"), str) and KIND_WORD.match(p["status"])):
                continue
            touched, progress = p.get("last_touched"), p.get("progress")
            out.append({"module": m["name"], "id": p["id"], "name": p["name"].strip()[:60], "status": p["status"],
                        "last_touched": float(touched) if _number(touched, 0, 1e11) else 0.0,
                        "progress": round(progress) if _number(progress, 0, 100) else None,
                        "about": p["about"][:TEXT_MAX] if isinstance(p.get("about"), str) else "", "can": can, "limit": limit,
                        "needs": _needs(p.get("needs")),         # what it is waiting on, by name (the builder looks for what can't be had)
                        "stuck": p.get("stuck") is True,                 # the module's word that the agent can't see its way on
                        "with": joint.parties(p.get("with"), known()) if p.get("with") else [],      # its parties (joint.py)
                        "open": p.get("open") is True,
                        "brief": p["brief"][:joint.BRIEF_MAX] if isinstance(p.get("brief"), str) else ""})
    return out


FACING_EACH, FACING_TEXT = 2, 200


def facing(state) -> list[dict]:
    """What live modules publish as what the agent is up against now (`facing`: a step of a plan, a place with something to find), for
    precedents to be brought back by (docs/DESIGN-precedents.md): [{module, situation, subject, hard}], two a module at most. `hard` is
    the module's word that the agent can't see its way on. Malformed ones are left out."""
    out = []
    for m in state.modules("live"):
        raw = (m.get("facts") or {}).get("facing")
        if not isinstance(raw, list):
            continue
        ok = [f for f in raw if isinstance(f, dict) and isinstance(f.get("situation"), str) and f["situation"].strip()
              and len(f["situation"]) <= FACING_TEXT]
        for f in ok[:FACING_EACH]:
            subject = f.get("subject") if isinstance(f.get("subject"), str) else ""
            out.append({"module": m["name"], "situation": " ".join(f["situation"].split()), "subject": " ".join(subject.lower().split()),
                        "hard": f.get("hard") is True})
    return out


def _plan_id(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and v >= 1


def world_season(state, settings=None, now: float | None = None) -> str:
    """The world's season: what a live module publishes (the sky's), or "" in a world where nothing does."""
    s = published(state, "season")
    return s if isinstance(s, str) else ""


def for_sale(state) -> list[tuple]:
    """What live modules say is for sale, by the `for_sale` fact: (place, item, price, whose: '' for the place's own)."""
    out = []
    for m in state.modules("live"):
        rows = (m.get("facts") or {}).get("for_sale")
        for r in rows if isinstance(rows, list) else []:
            if isinstance(r, list) and len(r) >= 3 and isinstance(r[0], str) and isinstance(r[1], str) and isinstance(r[2], int):
                out.append((r[0], r[1], r[2], r[3] if len(r) > 3 and isinstance(r[3], str) else ""))
    return out


def notes_on(state, name: str) -> list[str]:
    """What live modules say about a character."""
    return [m["notes"][name] for m in state.modules("live") if name in (m.get("notes") or {})]


def _session(state, v, m: dict | None = None) -> dict:
    """Something that takes real time: the agent is busy with it until it ends (then on_time runs). With someone (`with`, `plan`): the
    agent joins the owner of a plan it is party to, where they both are; both are busy, and its end is heard in the owner's instance."""
    if not isinstance(v, dict) or set(v) - {"minutes", "label", "working", "about", "with", "plan"} or not _number(v.get("minutes"), *SESSION_MINUTES) \
            or not isinstance(v.get("working", False), bool) or not isinstance(v.get("about", ""), str) or len(v.get("about", "")) > 60 \
            or ("with" in v) != ("plan" in v) or ("plan" in v and not _plan_id(v["plan"])):
        joint_too = isinstance(v, dict) and ("with" in v or "plan" in v)
        raise Refused(f"`session` is {{minutes ({SESSION_MINUTES[0]} to {SESSION_MINUTES[1]}), label, working?, about?"
                      + (", with?, plan?}: " if joint_too else "}: ") + "about is what it's about (a project's name), at most 60 characters"
                      + ("; `with` and `plan` are someone and their plan" if joint_too else ""))
    if state.session():
        raise Refused(f"{world_pack.active().agent.name} is busy with something else")
    label = _text(v.get("label"), "session.label")
    out = {"minutes": float(v["minutes"]), "label": label[:80], "working": v.get("working", False), "about": v.get("about", "").strip()}
    if "with" in v:
        from . import joint
        owner, why = joint.why_not(state, (m or {}).get("name", ""), v["with"], v["plan"])
        if owner is None:
            raise Refused(why)
        out.update({"with": owner.identity.key, "plan": v["plan"]})
    return out


def _contribution(state, m: dict, v) -> list:
    """What someone did on a plan this module publishes, for the ledger (joint.py): {plan, who, what, minutes?}, or a few of them. `who`
    is this agent or one of the plan's parties."""
    from . import joint
    rows, me, out = v if isinstance(v, list) else [v], world_pack.active().agent.key, []
    if not 1 <= len(rows) <= joint.PARTIES_MAX + 1 or not all(
            isinstance(c, dict) and not set(c) - {"plan", "who", "what", "minutes"} and isinstance(c.get("who"), str)
            and isinstance(c.get("what"), str) and c["what"].strip() and _number(c.get("minutes", 0), 0, joint.MINUTES_MAX) for c in rows):
        raise Refused("`contribution` is {plan, who, what, minutes?}, or a list of them")
    for c in rows:
        plan = joint.plan_of(state, m["name"], c.get("plan"))
        if not plan:
            raise Refused("`contribution.plan` is one of the plans it publishes")
        if c["who"] != me and not joint.party(state, plan, c["who"]):
            raise Refused("`contribution.who` is the plan's owner or one of its parties")
        out.append({"plan": plan["id"], "who": c["who"], "what": _text(c["what"], "contribution.what")[:joint.WHAT_MAX],
                    "minutes": float(c.get("minutes", 0))})
    return out


def _voices(state, m: dict, v) -> list:
    """The names a module speaks as: each somewhere ("home", "subject" or a place's key), never someone already in the world."""
    shape = f"`voices` is a list of up to {VOICES_MAX} {{name, at, about?}}: at is \"home\", \"subject\" or a place's key"
    if not isinstance(v, list) or len(v) > VOICES_MAX or not all(
            isinstance(x, dict) and isinstance(x.get("name"), str) and 1 <= len(x["name"].strip()) <= 40 and isinstance(x.get("at"), str)
            and x["at"].strip() and isinstance(x.get("about", ""), str) and len(x.get("about", "")) <= 200 for x in v):
        raise Refused(shape)
    names = [x["name"].strip().lower() for x in v]
    if len(names) != len(set(names)):
        raise Refused("two voices can't share a name")
    own = _creation(state, m["manifest"]["subject"]) if m["manifest"].get("subject") else None
    taken = {c["name"].lower() for c in state.characters() if not (own and c["kind"] == "creation" and c["creation_id"] == own["id"])} \
        | {x["name"].lower() for o in state.modules("live") if o["name"] != m["name"] for x in o["voices"]}   # its own other versions are it
    for x in v:
        if x["name"].strip().lower() in taken:
            raise Refused(f"someone called {x['name'].strip()} is already in the world")
    return [{"name": x["name"].strip(), "at": x["at"].strip()[:60], "about": x.get("about", "").strip()} for x in v]


def _speak(voices: list, v) -> dict:
    """A line spoken as one of the module's own voices (to the agent, or just aloud)."""
    if not isinstance(v, dict) or not isinstance(v.get("as"), str) or not isinstance(v.get("text"), str) \
            or not v["text"].strip() or len(v["text"]) > SPEAK_MAX:
        raise Refused(f"`speak` is {{as, text, to_agent?}}: text is a line of up to {SPEAK_MAX} characters")
    voice = next((x for x in voices if x["name"].lower() == v["as"].strip().lower()), None)
    if not voice:
        raise Refused("it can only speak as its own voices: " + (", ".join(x["name"] for x in voices) or "it has none"))
    return {"name": voice["name"], "text": v["text"].strip(), "to_agent": v.get("to_agent") is True}


def _ask(v) -> dict:
    """A prompt for the model; the words come back later, to on_answer. With a `schema`, the answer is data, checked against it."""
    if not isinstance(v, dict) or not isinstance(v.get("prompt"), str) or not v["prompt"].strip() or len(v["prompt"]) > ASK_PROMPT_MAX \
            or not isinstance(v.get("purpose", ""), str) or len(v.get("purpose", "")) > 40 or not _number(v.get("most", 300), 20, ASK_MOST) \
            or set(v) - {"prompt", "purpose", "most", "schema", "mentions"} or not isinstance(v.get("mentions", False), bool):
        raise Refused(f"`ask` is {{prompt, purpose?, most?, schema?, mentions?}}: a prompt of up to {ASK_PROMPT_MAX} characters, at most "
                      f"{ASK_MOST} characters back")
    out = {"prompt": v["prompt"].strip(), "purpose": v.get("purpose", ""), "most": int(v.get("most", 300))}
    if v.get("schema") is not None:
        schema = v["schema"]
        props = schema.get("properties") if isinstance(schema, dict) else None
        if not isinstance(props, dict) or not 1 <= len(props) <= SCHEMA_MAX or set(schema) - {"properties", "required"} \
                or not isinstance(schema.get("required", []), list) or any(r not in props for r in schema.get("required", [])) \
                or not all(_param_ok(k, p) or _list_ok(k, p) or _strings_ok(k, p) for k, p in props.items()):
            raise Refused(f"`ask.schema` is {{properties, required?}}: up to {SCHEMA_MAX} answers, each {{type ({', '.join(PARAM_TYPES)}), "
                          "description?, enum?}, or a list of up to 12 objects ({type: array, items: {type: object, properties, required?}})")
        out["schema"] = {"type": "object", "properties": props, "required": list(schema.get("required", []))}
    if v.get("mentions"):
        out["mentions"] = True
    return out
def _show(objs) -> list:
    """Things to draw in scenes: pixel pictures, each asking for an anchor (anchors.py)."""
    from . import anchors, art
    if not isinstance(objs, list) or len(objs) > SHOW_MAX:
        raise Refused(f"`show` is a list of at most {SHOW_MAX} objects")
    out, ids = [], set()
    for o in objs:
        if not isinstance(o, dict) or not SHOW_ID.match(str(o.get("id") or "")) or o["id"] in ids:
            raise Refused("each object in `show` needs its own `id`: up to 24 lowercase letters, digits and dashes")
        oid, ids = o["id"], ids | {o["id"]}
        sprite = o.get("sprite")
        try:
            rows, palette = art.clean_pixels((sprite or {}).get("rows"), (sprite or {}).get("palette")) if isinstance(sprite, dict) else (None, None)
        except art.SvgRejected as e:
            raise Refused(f"`show` {oid}: {e}") from None
        if rows is None:
            raise Refused(f"`show` {oid}: `sprite` is {{rows, palette}}, a pixel picture")
        size = o.get("size", 0.6)
        if not isinstance(size, (int, float)) or isinstance(size, bool) or not SIZE_RANGE[0] <= size <= SIZE_RANGE[1]:
            raise Refused(f"`show` {oid}: `size` is {SIZE_RANGE[0]} to {SIZE_RANGE[1]}")
        at = o.get("at")
        if not isinstance(at, dict) or at.get("type") not in anchors.TYPES or not isinstance(at.get("place"), str) or not at["place"].strip():
            raise Refused(f"`show` {oid}: `at` is {{type, place, tags?, near?}}; type is one of {', '.join(anchors.TYPES)}")
        tags = at.get("tags") or []
        if not isinstance(tags, list) or len(tags) > 4 or not all(isinstance(t, str) for t in tags):
            raise Refused(f"`show` {oid}: `at.tags` is a list of up to 4 words")
        motion = o.get("motion")
        if motion is not None and motion not in MOTIONS:
            raise Refused(f"`show` {oid}: `motion` is one of {', '.join(MOTIONS)}")
        tip = o.get("tip")
        if tip is not None and not (isinstance(tip, dict) and isinstance(tip.get("title", ""), str) and isinstance(tip.get("text", ""), str)):
            raise Refused(f"`show` {oid}: `tip` is {{title, text}}")
        clean = {"id": oid, "sprite": {"rows": rows, "palette": palette}, "size": float(size), "frame": bool(o.get("frame")),
                 "at": {"type": at["type"], "place": at["place"].strip()[:60], "tags": [t.strip().lower()[:24] for t in tags],
                        **({"near": str(at["near"])[:40]} if at.get("near") else {})}}
        if motion:
            clean["motion"] = motion
        if tip:
            clean["tip"] = {"title": str(tip.get("title", ""))[:60], "text": str(tip.get("text", ""))[:200]}
        out.append(clean)
    return out




def _runtime(rt) -> dict:
    if not isinstance(rt, dict):
        raise Refused("`runtime` maps runtime fields to values")
    for k, v in rt.items():
        kind = RUNTIME_KEYS.get(k)
        if kind is None:
            raise Refused(f"`runtime` can only set: {', '.join(RUNTIME_KEYS)}")
        ok = v is None or (kind == "number" and isinstance(v, (int, float)) and not isinstance(v, bool)) or (kind == "bool" and isinstance(v, bool)) \
            or (kind == "part" and isinstance(v, dict) and isinstance(v.get("name"), str) and isinstance(v.get("qty"), int))
        if not ok:
            raise Refused(f"`runtime.{k}` must be a {kind} (or null to clear it)")
    return rt


def apply(state, m: dict, changes: list, now: float) -> dict:
    """Make the checked changes. Returns what the caller needs: {"wake": bool, "reply": str}."""
    budget, fields, out = _budget(m, now), {}, {"wake": False, "reply": ""}
    for kind, val in changes:
        if kind == "facts" and "plans" in val:                # someone newly named on a plan hears it, if they are here (joint.py)
            from . import joint
            joint.tell_named(state, m.get("facts"), val)
        if kind in ("state", "facts", "offers", "due", "show"):
            fields[kind] = val
        elif kind == "perceive":
            fields["lines"] = (fields.get("lines", m["lines"]) + [{"ts": now, "text": val}])[-PER_DAY["perceive"]:]
            budget["perceive"] += 1
        elif kind == "log":
            state.log("module", name=m["name"], author=m["author"], **({"text": val} if isinstance(val, str) else
                                                                     {"text": val["text"], "moment": val["kind"], **{k: val[k] for k in ("feel", "items", "tool") if k in val}}))
            budget["log"] += 1
        elif kind == "store":
            state.merge_store(m["name"], val)
        elif kind == "standing":
            fields["standing"] = val
        elif kind == "take":
            for x in val:
                if "coins" in x:
                    state.add_coins("agent", -x["coins"])
                elif "creation" in x:
                    state.give_creation(_creation(state, x["creation"])["id"], x["to"])
                else:
                    state.take_item(x["id"], x["qty"])
            budget["take"] += 1
        elif kind == "give":
            for g in val:
                if "coins" in g:
                    state.add_coins("agent", g["coins"])
                    continue
                state.add_item(g["item"], g["qty"], g["kind"], g["description"], _as_known(g))
                if g.get("at"):
                    state.add_find(g["at"], g["item"], now)
            budget["give"] += 1
        elif kind == "request" and val.get("to"):               # the same module's instance of another agent (joint.py)
            from . import joint
            joint.ask(state, joint.agent(val["to"]), val["module"], val["what"], val["args"], val["plan"], now)
            budget["request"] += 1
        elif kind == "contribution":
            for c in val:
                state.add_contribution(world_pack.active().agent.key, m["name"], str(c["plan"]), c["who"], c["what"], c["minutes"], now)
        elif kind == "request":
            target = live_named(state, val["module"])
            if target:
                state.update_module(target["id"], requests=(target.get("requests") or [])[-9:] + [{"what": val["what"], "args": val["args"], "from": m["name"], "ts": now}])
            budget["request"] += 1
        elif kind == "practice":
            state.add_ability_xp(val)
        elif kind == "deplete":
            from . import finds
            finds.deplete(state, val["place"], val["amount"], now)
        elif kind == "doing":
            state.update_agent(**val)
        elif kind == "character":
            from . import neighbors as nb
            nb.arrive(state, state.s, val, now)
            budget["character"] += 1
        elif kind == "letter":
            ch = next(c for c in state.correspondents() if c["name"] == val["from"])
            state.update_character(ch["id"], next_chatter_at=now)            # written on the engine's next step, as letters are answered
            budget["letter"] += 1
        elif kind == "post":
            from . import news
            news.post(state, val, now)
            budget["post"] += 1
        elif kind in ("whereabouts", "notes"):
            fields[kind] = val
        elif kind == "source":
            out["source"] = val
            budget["source"] += 1
        elif kind == "creation":
            out["creation"] = val
            budget["creation"] += 1
        elif kind == "event":
            event_id = state.log(val["kind"], **val["data"], by=m["name"])                # `read`, if given, among its data
            if (val["data"].get("read") or {}).get("precedent"):
                from . import precedents
                precedents.record(state, f"module:{m['name']}", val["data"]["read"]["precedent"], event_id, now)
            for e in val["expect"]:
                state.add_expectation(e["kind"], None, e.get("group", ""), e["subject"], e, event_id)        # `group`: what it's about (a craft)
            budget["event"] += 1
        elif kind == "session" and val.get("with"):           # with someone: both busy, heard in the owner's instance (joint.py)
            from . import joint
            joint.start(state, m["name"], val, now)
        elif kind == "session":
            state.start_session(0, int(val["working"]), val["minutes"], now + val["minutes"] * 60, kind="module", target=m["name"], expect=val["label"],
                                about=val["about"])
        elif kind == "wake":
            out["wake"] = True
            budget["wake"] += 1
        elif kind == "runtime":
            c = _creation(state, m["manifest"]["subject"])
            if c:
                rt = {**c["runtime"], **{k: v for k, v in val.items() if v is not None}}
                for k in [k for k, v in val.items() if v is None]:
                    rt.pop(k, None)
                state.set_runtime(c["id"], rt)
        elif kind == "affect":
            from .state import clamp
            a = state.agent()
            state.update_agent(**{k: (v if k == "mood" else clamp(a[k] + v)) for k, v in val.items() if k == "mood" or k in a})
            budget["affect"] += 1
        elif kind == "voices":
            fields["voices"] = val
        elif kind == "happen":
            fields["happen"] = [val]
            budget["happen"] += 1
        elif kind == "speak":
            state.log("companion", name=val["name"], text=val["text"], reply=val["to_agent"], module=m["name"])
            out["wake"] = out["wake"] or val["to_agent"]
            budget["speak"] += 1
        elif kind == "ask":
            asks = fields.get("asks", m.get("asks") or [])
            fields["asks"] = asks + [{**val, "id": max([a["id"] for a in asks] + [0]) + 1, "ts": now}]
            budget["ask"] += 1
        elif kind == "reply":
            out["reply"] = val
    if "due" not in fields and m.get("due") and m["due"] <= now:
        fields["due"] = None                                    # it was due and didn't ask again
    budget["calls"] += 1
    state.update_module(m["id"], **fields, budget=budget)
    m.update(fields, budget=budget)
    return out


def _summary(res: dict, changes: list | None, refused: str = "") -> str:
    if not res.get("ok"):
        return "error: " + res.get("error", "?")
    if res.get("missing"):
        return "(no such hook)"
    if refused:
        return "refused: " + refused
    return ", ".join(k for k, _ in changes) or "nothing"


async def call(state, settings, runner, m: dict, hook: str, now: float, trial: bool = False, **extra) -> dict:
    """Run one hook and apply what it proposes. Returns {"ok", "error", "refused", "wake", "reply"}; never raises."""
    budget = _budget(m, now)
    if budget["calls"] >= limits(m)["calls"]:
        return {"ok": False, "error": "", "refused": f"it has used today's {limits(m)['calls']} calls", "wake": False, "reply": "", "changed": False}
    if not trial and misfires(state, m, hook, now):                # a trial shows the program itself, not its luck
        state.add_module_call(m["id"], now, hook, True, 0, "misfired (the work is rough)")
        return {"ok": True, "error": "", "refused": "", "wake": False, "reply": "", "misfired": True, "changed": False}
    t0 = time.monotonic()
    res = await metrics.run_hook(runner, m["source"], hook.split(":")[0], context(state, settings, m, now, **extra))
    ms = round((time.monotonic() - t0) * 1000)
    changes, refused, out = None, "", {"wake": False, "reply": ""}
    if res.get("ok") and not res.get("missing"):
        try:
            changes = plan(state, m, res["result"], now, hook, settings)
        except Refused as e:
            refused = str(e)
        else:
            out = apply(state, m, changes, now)
    if not res.get("runner_down"):
        state.add_module_call(m["id"], now, hook, bool(res.get("ok")) and not refused, ms, _summary(res, changes, refused)[:300])
        fails = 0 if res.get("ok") else m["fails"] + 1
        if fails != m["fails"]:
            state.update_module(m["id"], fails=fails)
            m["fails"] = fails
        if fails >= FAILS_TO_DISABLE and m["status"] == "live":
            disable(state, m["id"], f"its code failed {fails} times in a row: {res.get('error', '')}")
            m["status"] = "disabled"
    done = {"ok": bool(res.get("ok")), "error": res.get("error", ""), "refused": refused, **out,
            "changed": any(k != "reply" for k, _ in changes or [])}
    if out.get("creation"):                                 # made after the rest applies: its world effect may ask another module
        from . import creations as cr
        c = done.pop("creation")
        from . import joint
        made = await cr.made(state, c["raw"], c["made_of"], c["quality"], c["scars"], random.Random(f"{m['id']}:{now}"),
                             made_with=[joint.name_of(k) for k in c.get("made_with") or []])
        joint.made_together(state, made["name"], c.get("made_with") or [])
    if not out.get("source"):
        return done
    from . import sources as src
    q = done.pop("source")
    depth, origin = (int(hook.split(":")[1]), hook.split(":", 2)[2]) if hook.startswith("on_source:") else (0, hook)
    args = q["args"] if m["author"] == SHIPPED else {k: v for k, v in q["args"].items() if k != "weight"}   # only a reviewed module's
    answer = await src.ask(q["name"], q["op"], args, settings, int(now) * 7919 + m["id"])                    # question may be heavy
    then = await call(state, settings, runner, m, f"on_source:{depth + 1}:{origin}", now, trial=trial, **{**extra, "source": {**q, "answer": answer}})
    return {**done, "ok": done["ok"] and then["ok"], "error": then["error"] or done["error"], "refused": then["refused"],   # asking was a change
            "wake": done["wake"] or then["wake"], "reply": then["reply"] or done["reply"]}


def misfires(state, m: dict, hook: str, now: float) -> bool:
    """The agent's programs run in things the agent made, and a thing is only as good as its making: now and then a rough one doesn't fire."""
    if m["author"] != "agent" or hook == "on_install":
        return False
    c = _creation(state, m["manifest"].get("subject", ""))
    chance = MISFIRE.get(c["quality"], 0.0) if c else 0.0
    return chance > 0 and random.Random(f"{m['id']}:{hook}:{int(now)}").random() < chance


# --- the engine's step -----------------------------------------------------------------------------------------------------------
def ours(state, m: dict, scope: str | None) -> bool:
    """Whether a step for `scope` runs this module (None: every one): the world's step the world's modules, an agent's step its own, and
    a thing's workings only for the agent whose creation it is (docs/DESIGN-multi-agent.md)."""
    if scope is None:
        return True
    if state.scope_of(m["kind"], m["manifest"]) != scope:
        return False
    return not (m["kind"] == "thing" and not _creation(state, m["manifest"].get("subject", "")))


async def step(state, settings, runner, now: float | None = None, scope: str | None = None) -> bool:
    """Run every live module's hooks that are due (of a scope, when given): its tick, its scheduled time, the events it listens for. An
    agent new to an agent-scoped module is installed first, from now. True if the agent should wake."""
    now, wake, local = now or time.time(), False, LocalRunner()
    for m in state.modules("live"):
        if not ours(state, m, scope):
            continue
        hooks = m["manifest"]["hooks"]
        run = runner or (local if m["author"] == SHIPPED else None)       # shipped modules run even without the runner
        if run is None:
            continue
        if m.get("fresh"):
            last = state.events(limit=1)
            m["cursor"] = last[0]["id"] if last else 0
            state.update_module(m["id"], cursor=m["cursor"])
            m.update(state.module(m["id"]))
            if "on_install" in hooks:
                wake |= (await call(state, settings, run, m, "on_install", now))["wake"]
                m.update(state.module(m["id"]))
        if "on_time" in hooks and m["due"] and m["due"] <= now and m["status"] == "live":
            wake |= (await call(state, settings, run, m, "on_time", now, due=m["due"]))["wake"]
        if "on_event" in hooks and m["status"] == "live":
            kinds = set(m["manifest"]["events"])
            for e in state.events(limit=50, after_id=m["cursor"]):
                if e["kind"] in kinds and (pub := pv.public_event(e)):
                    wake |= (await call(state, settings, run, m, "on_event", now, event=pub))["wake"]
                m["cursor"] = e["id"]
            state.update_module(m["id"], cursor=m["cursor"])
        if "on_tick" in hooks and m["status"] == "live":
            wake |= (await call(state, settings, run, m, "on_tick", now))["wake"]
        if m.get("heard") and m["status"] == "live":           # what the agent said to its voices, once each
            heard = m["heard"]
            state.update_module(m["id"], heard=[])
            m["heard"] = []
            if "on_message" in hooks:
                for msg in heard:
                    wake |= (await call(state, settings, run, m, "on_message", now, message=msg))["wake"]
        if m.get("requests") and m["status"] == "live":        # what other modules asked of it, once each
            asked = m["requests"]
            state.update_module(m["id"], requests=[])
            m["requests"] = []
            for r in asked:
                wake |= (await call(state, settings, run, m, "on_request", now, request={**r, "apply": True}))["wake"]
    return wake


async def ask_module(state, settings, runner, name: str, what: str, args: dict, apply: bool, now: float | None = None, **about) -> str:
    """Ask a live module, now, to do what it answers (or, with apply false, to say what it would do): its reply. Raises Refused when it
    can't (it doesn't answer that, its code failed, or it refused). `about` is more for it to go on: a happening's tone and severity."""
    now = now or time.time()
    m = answering(state, name, what)
    run = runner or (LocalRunner() if m["author"] == SHIPPED else None)
    if run is None:
        raise Refused(f"{m['name']} can't run right now")
    r = await call(state, settings, run, m, "on_request", now, request={"what": what, "args": args, "from": "engine", "apply": apply, **about})
    if r["refused"] or not r["ok"]:
        raise Refused(r["refused"] or f"{m['name']} failed: {r['error']}")
    return r["reply"]


# --- tools a module offers, and the sessions they start ------------------------------------------------------------------------
def tools_offered(state) -> list[tuple[dict, dict]]:
    """(module, tool) for every tool live modules offer: not a module's whose sources aren't here (no books, no reading)."""
    from . import sources as src
    return [(m, t) for m in state.modules("live") if all(src.available(n) for n in m["manifest"].get("sources") or [])
            for t in m["manifest"].get("tools") or []]


def check_args(params: dict, args) -> tuple[dict, str]:
    """A tool's arguments against its schema: (clean, '') or ({}, what's wrong). A number given as a string is taken as the number."""
    if not isinstance(args, dict):
        return {}, "the arguments are an object"
    props, out = params["properties"], {}
    for k in args:
        if k not in props:
            return {}, f"it takes: {', '.join(props) or 'nothing'}"
    for k in params["required"]:
        if args.get(k) in (None, ""):
            return {}, f"`{k}` is needed"
    for k, v in args.items():
        if v is None or v == "":
            continue
        kind = props[k]["type"]
        if kind == "array":                                     # a list of small objects: each checked, those that don't fit left out
            if not isinstance(v, list):
                return {}, f"`{k}` is a list"
            if props[k]["items"] == {"type": "string"}:         # a list of strings: the strings, trimmed
                out[k] = [" ".join(x.split())[:LIST_STRING_MAX] for x in v[:12] if isinstance(x, str) and x.strip()]
                continue
            out[k] = [got for got, why in (check_args({"required": [], **props[k]["items"]}, x) for x in v[:12]) if not why]
            continue
        if kind == "object":                                    # a map of names to values: the names that fit, with values that fit
            each = props[k]["additionalProperties"]["type"]
            if not isinstance(v, dict):
                return {}, f"`{k}` is a map of names to {each} values"
            got = {}
            for name, x in list(v.items())[:MAP_MOST]:
                x, why = check_args({"properties": {"x": {"type": each}}, "required": []}, {"x": x})
                if not why and str(name).strip() and len(str(name).strip()) <= 40 and "x" in x:
                    got[str(name).strip()] = x["x"]
            out[k] = got
            continue
        if kind in ("integer", "number") and isinstance(v, str):
            try:
                v = int(v) if kind == "integer" else float(v)
            except ValueError:
                return {}, f"`{k}` is a {kind}"
        ok = {"string": isinstance(v, str), "boolean": isinstance(v, bool), "integer": isinstance(v, int) and not isinstance(v, bool),
              "number": isinstance(v, (int, float)) and not isinstance(v, bool)}[kind]
        if not ok:
            return {}, f"`{k}` is a {kind}"
        if props[k].get("enum") and v not in props[k]["enum"]:
            return {}, f"`{k}` is one of {', '.join(map(str, props[k]['enum']))}"
        out[k] = v
    return out, ""


async def use_tool(state, settings, runner, m: dict, tool: dict, args, now: float | None = None) -> tuple[str, bool]:
    """The agent uses a module's tool: its arguments checked, then the module's on_action. Returns (the result for the agent, whether
    anything changed)."""
    now = now or time.time()
    clean, why = check_args(tool["params"], args)
    if why:
        return f"error: {why}", False
    run = runner or (LocalRunner() if m["author"] == SHIPPED else None)
    if run is None:
        return "error: that can't be done right now", False
    r = await call(state, settings, run, m, "on_action", now, tool=tool["name"], args=clean)
    if r["refused"]:
        return f"error: {r['refused']}", False
    if not r["ok"]:
        return f"error: it didn't work ({r['error']})", False
    return r["reply"] or f"you {tool['name'].replace('_', ' ')}.", r["changed"]


def busy_with(sess: dict) -> str:
    return sess["expect"] or "something"


def busy_line(state, now: float) -> str:
    """What the agent is in the middle of, as the engine's tools say it ('' when nothing): a walk, or a module's session."""
    from . import places
    sess = state.session()
    if not sess:
        return ""
    left = max(1, round((sess["ends_at"] - now) / 60))
    if sess["kind"] == "walk":
        return f"you're on your way to {places.label(sess['target'])} (about {left} min to go)"
    if sess["kind"] in ("module", "joint"):
        from . import joint
        who = sess["party"] if sess["kind"] == "module" else sess["target"]
        return (f"you're {busy_with(sess)}{' with ' + joint.name_of(who) if who else ''} (about {left} min left); rest, or going "
                "somewhere, stops it early")
    return f"you're in the middle of something (about {left} min left); rest, or going somewhere, stops it early"


async def end_session(state, settings, runner, interrupted: bool = False, now: float | None = None) -> dict | None:
    """A module's session is over (its time is up, or the agent rested): the module's on_time hears it. Returns {label, module}."""
    now = now or time.time()
    sess = state.session()
    if not sess or sess["kind"] != "module":
        return None
    state.end_session()
    m = live_named(state, sess["target"])
    done = {"label": busy_with(sess), "module": sess["target"], "interrupted": interrupted}
    run = runner or (LocalRunner() if m and m["author"] == SHIPPED else None)
    if m and run and "on_time" in m["manifest"]["hooks"]:
        await call(state, settings, run, m, "on_time", now, session={
            "label": done["label"], "interrupted": interrupted, "minutes": round((now - sess["started_at"]) / 60),
            **({"parties": [sess["party"]], "plan": int(sess["plan"])} if sess["party"] else {})})
    return done


UNTIL = re.compile(r"\{in:(\d+(?:\.\d+)?)\}")


def until(line: str, now: float) -> str:
    """A status line as it reads now: `{in:<time>}` becomes how long until then ("45 min", "3 hours")."""
    from .text import span
    return UNTIL.sub(lambda m: span(max(0, -(-(float(m.group(1)) - now) // 60))), line)


def standing(state, now: float | None = None) -> list[dict]:
    """Live modules' status sections, oldest module first: [{title, lines, ready?, next_at?, module}], each line as it reads now."""
    now = now or time.time()
    return [{**m["standing"], "lines": [until(l, now) for l in m["standing"]["lines"]], "module": m["name"]}
            for m in state.modules("live") if m.get("standing")]


def status_lines(state) -> list[str]:
    """The status sections for the agent's prompt."""
    out = []
    for s in standing(state):
        out += [f"{s['title']}:"] + [f"- {l}" for l in s["lines"]]
    return out


async def answer(state, settings, gm, runner, now: float | None = None, scope: str | None = None) -> bool:
    """Ask the model what live modules (of a scope, when given) asked for, and hand each its words (empty when there were none). True if
    the agent should wake."""
    now, wake, local = now or time.time(), False, LocalRunner()
    for m in state.modules("live"):
        if not ours(state, m, scope):
            continue
        run = runner or (local if m["author"] == SHIPPED else None)
        if not m.get("asks") or run is None:
            continue
        asks = m["asks"]
        state.update_module(m["id"], asks=[])
        m["asks"] = []
        for a in asks:
            got = await _answered(state, settings, gm, a)
            if "on_answer" in m["manifest"]["hooks"] and m["status"] == "live":
                wake |= (await call(state, settings, run, m, "on_answer", now, answer={"purpose": a["purpose"], **got}))["wake"]
    return wake


async def _answered(state, settings, gm, a: dict, purpose: str | None = None) -> dict:
    """The model's answer to an ask: {text} for words; {text: "", data} for a schema (data None if what came back didn't fit), with the
    place a character mentioned when the ask carries `mentions`."""
    if "schema" not in a:
        return {"text": (await gm.words(a["prompt"], a["most"]) if gm else None) or ""}
    mention = ""
    if a.get("mentions"):
        from . import invented_places
        mention = invented_places.mention_instruction(state, settings)
    heavy = {"purpose": purpose} if purpose else {}             # an ordinary question is asked as it always was
    raw = await gm.structured(a["prompt"] + (f"\n{mention}" if mention else ""), a["schema"], bool(mention), **heavy) if gm else None
    data, why = check_args(a["schema"], {k: v for k, v in (raw or {}).items() if k in a["schema"]["properties"]}) if raw else ({}, "none")
    out = {"text": "", "data": None if why else {k: (clip_text(v) if isinstance(v, str) else v) for k, v in data.items()}}
    if raw and mention and isinstance(raw.get("mentions_place"), dict):
        out["mentions_place"] = raw["mentions_place"]
    return out


def clip_text(v: str) -> str:
    return " ".join(v.split())[:ASK_MOST * 4]


def voice_named(state, name: str):
    """(module, voice) for a live module's voice by name (case aside), or None."""
    q = str(name or "").strip().lower()
    return next(((m, v) for m in state.modules("live") for v in m.get("voices") or [] if v["name"].lower() in (q, f"the {q}")), None)


def voice_where(state, m: dict, v: dict) -> str | None:
    return where(state, m, v["at"])


def voices_here(state) -> list[str]:
    """Who the agent can talk to where it is, among modules' voices."""
    from . import places
    here = places.present_at(state)
    found = [v for m in state.modules("live") for v in m.get("voices") or [] if here and voice_where(state, m, v) == here]
    if not found:
        return []
    return ["Here to talk to (say with `to`): " + "; ".join(v["name"] + (f" ({v['about']})" if v["about"] else "") for v in found) + "."]


def hear(state, m: dict, voice: dict, text: str, now: float | None = None) -> bool:
    """The agent spoke to a module's voice: kept for its on_message. False if the module has no ears."""
    if "on_message" not in m["manifest"]["hooks"]:
        return False
    state.update_module(m["id"], heard=(m.get("heard") or [])[-4:] + [{"to": voice["name"], "text": str(text)[:1000], "from": f"{world_pack.active().agent.name}", "ts": now or time.time()}])
    return True


def overhear(state, name: str, text: str, now: float | None = None) -> None:
    """The agent spoke, in person, to someone in the world: the live modules that hear for them (`hears`) get it on their on_message."""
    for m in state.modules("live"):
        if name.lower() in (n.lower() for n in m["manifest"].get("hears") or []):
            hear(state, m, {"name": name}, text, now)


def perception(state) -> list[str]:
    """Lines live modules have for the agent since it last looked (each is shown once)."""
    lines = []
    for m in state.modules("live"):
        if m["lines"]:
            lines += [f"- {l['text']}" for l in m["lines"]]
            state.update_module(m["id"], lines=[])
    return ["Things in the world:"] + lines if lines else []


def where(state, m: dict, place: str) -> str | None:
    """The place key an object's `at.place` means: "home"; "subject" (where a thing's creation is: at home while the agent has it); or a key."""
    from . import places
    if place == "home":
        return places.HOME
    if place == "subject":
        return places.HOME if m["kind"] == "thing" and _creation(state, m["manifest"]["subject"]) else None
    return place


def objects_for(state, key: str, kind: str) -> tuple[list[dict], list[str]]:
    """What live modules show at one place, packed onto its anchors: (placed, unplaced). Oldest module first, objects in their order."""
    from . import anchors
    wanted = [{**o, "key": f"{m['name']}:{o['id']}", "id": f"{m['name']}:{o['id']}"} for m in state.modules("live") for o in m["show"]
              if where(state, m, o["at"]["place"]) == key]
    from . import layouts
    return anchors.place(layouts.anchors_for(state, key, kind) or (), wanted)       # no layout built yet: nowhere to put anything


def scene_objects(state, key: str, kind: str) -> list[dict]:
    """The objects for the scene view: what to draw and where (anchors.py worked out the where)."""
    placed, _ = objects_for(state, key, kind)
    name, now = world_pack.active().agent.name, time.time()
    told = lambda tip: {k: until(v.replace("$name", name), now) for k, v in tip.items()}  # noqa: E731   # "$name": the agent; "{in:<time>}": how long
    return [{"key": o["key"], "rows": o["sprite"]["rows"], "palette": o["sprite"]["palette"], "frame": o["frame"], "w": o["w"], "h": o["h"],
             "pos": o["pos"], "normal": o["normal"], "upright": o["upright"], "anchor": o["anchor"], **({"motion": o["motion"]} if "motion" in o else {}),
             **({"tip": told(o["tip"])} if "tip" in o else {})} for o in placed]


def live_named(state, name: str) -> dict | None:
    """The live module with this name, if there is one."""
    return next((m for m in state.modules("live") if m["name"] == name), None)


def bound(state) -> dict:
    """Live things by their creation's name (lowercase): the creations whose workings are code."""
    return {m["manifest"]["subject"].lower(): m for m in state.modules("live") if m["kind"] == "thing"}


# --- The agent's own programs (step 3) -------------------------------------------------------------------------------------------------
PROGRAMS_PER_DAY = 6


def program_manifest(source: str, creation: dict, events=None) -> dict:
    """The manifest for one of the agent's programs, worked out from the code: the hooks it defines; everything the agent's programs may read and do.
    Raises sandbox.Rejected (bad code) or Refused (a hook without what it needs)."""
    import ast
    tree = sandbox.check(source)
    own = [h for h in HOOKS if h not in ("on_request", "on_source")]   # a program isn't asked things by other modules, nor asks sources
    hooks = [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in own]
    if not hooks:
        raise Refused(f"define at least one of {', '.join(own)}")
    events = [e for e in (events or []) if isinstance(e, str)]
    if ("on_event" in hooks) != bool(events):
        raise Refused("on_event needs `events`: the kinds of thing that happen it listens for" if "on_event" in hooks
                      else "`events` is only for a program with on_event")
    man = {"name": f"{slug(creation['name'])}-by-agent", "kind": "thing", "api": API, "subject": creation["name"], "hooks": hooks,
           "reads": list(AGENT_READS), "proposes": list(AGENT_PROPOSES), "events": events,
           "belongings": {"takes": ["material"], "gives": [], "most": 2}}               # what it uses up: materials, two at a time
    if "upkeep" in creation["spec"]["capabilities"]:
        man["tends"] = "tend"                                       # if the program offers "tend", the tend tool uses it
    return man


def programs(state) -> dict:
    """The agent's newest program for each of its creations (by creation name, lowercase), whatever became of it."""
    out = {}
    for m in state.modules():
        if m["author"] == "agent" and m["status"] != "replaced":
            out[m["subject"].lower()] = m
    return out


def program_status(m: dict) -> str:
    return {"live": f"working (version {m['version']})", "waiting": f"version {m['version']} waiting to be tried",
            "proposed": f"version {m['version']} waiting to be tried", "disabled": "switched off" + (f": {m['note']}" if m["note"] else ""),
            "rejected": f"version {m['version']} not taken up" + (f": {m['note']}" if m["note"] else "")}.get(m["status"], m["status"])


def trial_text(report: dict) -> str:
    """A dry run, told to the agent in a few lines."""
    if report.get("skipped"):
        return "It couldn't be tried just now."
    parts = [f"On a trial run it was called {report['calls']} times."]
    for key, label in (("errors", "It went wrong"), ("refused", "Not allowed"), ("perceived", "It would tell you"), ("logged", "It would note"),
                       ("replies", "Using it"), ("unplaced", "Couldn't show"), ("asked", "It would ask the model"), ("spoken", "It would say"), ("happened", "It would make happen")):
        items = list(dict.fromkeys(report.get(key) or []))[:3]
        if items:
            parts.append(f"{label}: " + "; ".join(items) + ".")
    if report.get("offers"):
        parts.append("It offers: " + ", ".join(report["offers"]) + ".")
    if report.get("placed"):
        parts.append("It shows itself: " + "; ".join(report["placed"][:3]) + ".")
    return " ".join(parts)


# --- telling the owner -----------------------------------------------------------------------------------------------------------
def owner_notices(state, settings) -> list[tuple[int, str, str]]:
    """What the owner hasn't been told yet: a module waiting for approval, or one switched off because its code kept failing.
    (module id, the status being told, the message)."""
    link = f" {settings.dashboard_url.rstrip('/')}/ui/#work" if settings.dashboard_url else ""
    out = []
    for m in state.modules(("waiting", "disabled")):
        if m["notified"] == m["status"] or (m["status"] == "disabled" and not m["note"].startswith("its code failed")):
            continue
        who = "the world" if m["author"] == "world" else f"{world_pack.active().agent.name}"
        what = f"{m['name']} v{m['version']} by {who}" + (f", for {m['subject']}" if m["subject"] else "")
        if m["status"] == "waiting":
            r = m["report"]
            trial = (f" Trial run: {r['calls']} calls, " + ("clean." if r.get("clean") else "with problems.")) if r.get("calls") is not None else ""
            text = f"pip-world: a module is waiting for your approval - {what}." + (f" {m['reason']}" if m["reason"] else "") + trial
        else:
            text = f"pip-world: module {what} was switched off: {m['note']}"
        out.append((m["id"], m["status"], text + f"{link} (pipchat modules show {m['id']})"))
    return out


async def notify_owner(state, settings, outreach) -> int:
    """Send the owner what they haven't been told (see owner_notices); each once. Returns how many went."""
    if settings.modules_notify != "on" or outreach is None:
        return 0
    sent = 0
    for mid, status, text in owner_notices(state, settings):
        ok = await outreach.notify_owner(text, settings.modules_notify_room or None)
        if ok:
            state.update_module(mid, notified=status)
            sent += 1
    return sent


def offers_line(m: dict) -> str:
    return "; ".join(f"{o['name']} ({o['help']})" for o in m["offers"])


async def act(state, settings, runner, m: dict, action: str, args: dict, now: float | None = None) -> str:
    """The agent uses one of a module's offers (through use_item or tend). Returns the result for the agent."""
    now = now or time.time()
    names = [o["name"] for o in m["offers"]]
    if action not in names:
        return f"error: that isn't something it offers; it offers: {', '.join(names) or 'nothing right now'}"
    runner = runner or (LocalRunner() if m["author"] == SHIPPED else None)
    if runner is None:
        return "error: that can't be done right now"
    r = await call(state, settings, runner, m, "on_action", now, action=action, args=args)
    if r.get("misfired"):
        return "it doesn't respond this time (it's rough work; try again)"
    if r["refused"]:
        return f"that didn't work: {r['refused']}"
    if not r["ok"]:
        return f"it doesn't respond (its workings failed: {r['error']})"
    return r["reply"] or f"you {action} it."


def user_of(state, item_name: str) -> dict | None:
    """The live module that answers for a carried thing of this name when it is used (its manifest's `uses`), the oldest if several."""
    name = str(item_name).strip().lower()
    return next((m for m in state.modules("live") if name in (m["manifest"].get("uses") or [])), None)


async def use(state, settings, runner, m: dict, item: str, purpose: str, expect: str = "", now: float | None = None) -> str:
    """The agent uses a carried thing a module answers for: its on_action, action `use`, with the thing's name, what the agent means
    to do and what it expects to see (a word or two, or ""). The module's reply, for the agent."""
    now = now or time.time()
    runner = runner or (LocalRunner() if m["author"] == SHIPPED else None)
    if runner is None:
        return "error: that can't be done right now"
    args = {"item": item.strip().lower(), "purpose": str(purpose)[:200], "expect": " ".join(str(expect or "").lower().split())[:EXPECT_WORDS]}
    r = await call(state, settings, runner, m, "on_action", now, action="use", args=args)
    if r.get("misfired"):
        return "error: nothing comes of it this time (try again)"
    if r["refused"]:
        return f"that didn't work: {r['refused']}"
    if not r["ok"]:
        return f"error: nothing comes of it ({r['error']})"
    return r["reply"] or f"you use your {args['item']}."


# --- lifecycle -------------------------------------------------------------------------------------------------------------------
def needs_approval(settings, author: str) -> bool:
    return author in {a.strip() for a in settings.modules_approval.split(",")}


async def propose(state, settings, runner, author: str, manifest: dict, source: str, reason: str = "", replaces: int | None = None,
                  now: float | None = None) -> dict:
    """A new module (or a new version of one): checked, dry-run, then waiting for the owner, or live if its author needs no approval.
    Returns {"id", "status", "report"} or {"error"} with what to fix."""
    now = now or time.time()
    try:
        man = check_manifest(manifest, author, state)
        sandbox.check(source)
    except (Refused, sandbox.Rejected) as e:
        return {"error": str(e)}
    old = state.module(replaces) if replaces else None
    if replaces and (not old or old["name"] != man["name"] or old["author"] not in (author, *(["world"] if author == SHIPPED else []))):
        return {"error": f"there is no module #{replaces} called {man['name']} by {author} to replace"}
    if not old and any(o["name"] == man["name"] and o["status"] in ("proposed", "waiting", "live", "disabled") for o in state.modules()):
        return {"error": f"a module called {man['name']} already exists; send a new version of it instead"}
    mid = state.add_module(name=man["name"], kind=man["kind"], author=author, api=man["api"], subject=man.get("subject", ""), manifest=man,
                           source=source, reason=str(reason or "")[:500], status="proposed", version=(old["version"] + 1) if old else 1,
                           replaces=replaces, created_at=now)
    if old and old["status"] in ("proposed", "waiting"):
        state.update_module(old["id"], status="replaced")              # a newer version supersedes one still waiting
    report = await dry_run(state, settings, runner, state.module(mid), now) if runner else {"skipped": "no runner"}
    state.update_module(mid, report=report, status="waiting")
    if report.get("clean") and not needs_approval(settings, author):
        await approve(state, settings, runner, mid, now=now, by="auto")
    return {"id": mid, "status": state.module(mid)["status"], "report": report}


def _covers(new: dict, old: dict) -> bool:
    """Whether a place module takes over from another: the same place, or every kind of place the other laid out."""
    if "place" in new or "place" in old:
        return new.get("place") == old.get("place")
    return set(old.get("kinds", [])) <= set(new.get("kinds", []))


async def approve(state, settings, runner, module_id: int, note: str = "", now: float | None = None, by: str = "owner") -> dict:
    """Make a waiting (or disabled) module live: the version it replaces steps aside, and it installs."""
    now = now or time.time()
    m = state.module(module_id)
    if not m or m["status"] not in ("waiting", "disabled"):
        return {"error": "only a waiting or disabled module can go live"}
    if m["report"].get("offers") is not None and (why := untended(state, m, m["report"]["offers"])):
        return {"error": why}
    for o in state.modules("live"):
        if o["name"] == m["name"] or (m["kind"] == "thing" and o["kind"] == "thing" and o["subject"].lower() == m["subject"].lower()) \
                or (m["kind"] == "place" and o["kind"] == "place" and _covers(m["manifest"], o["manifest"])):
            state.update_module(o["id"], status="replaced")                # one module runs a thing at a time
    last = state.events(limit=1)
    state.update_module(module_id, status="live", decided_at=now, note=str(note or "")[:500], fails=0, cursor=last[0]["id"] if last else 0)
    state.log("module_live", name=m["name"], author=m["author"], version=m["version"], by=by, subject=m["subject"])
    m = state.module(module_id)
    if m["kind"] == "place" and m["manifest"].get("new"):
        from . import module_places
        module_places.introduce(state, m, now)                       # someone tells the agent about it
    if runner and "on_install" in m["manifest"]["hooks"]:
        await call(state, settings, runner, m, "on_install", now)
    return {"id": module_id, "status": "live"}


def reject(state, module_id: int, note: str = "", now: float | None = None) -> dict:
    m = state.module(module_id)
    if not m or m["status"] not in ("waiting", "proposed"):
        return {"error": "only a waiting module can be rejected"}
    state.update_module(module_id, status="rejected", note=str(note or "")[:500], decided_at=now or time.time())
    state.log("module_rejected", name=m["name"], author=m["author"], version=m["version"], note=str(note or "")[:500], subject=m["subject"])
    return {"id": module_id, "status": "rejected"}


def disable(state, module_id: int, why: str = "", now: float | None = None) -> dict:
    m = state.module(module_id)
    if not m or m["status"] != "live":
        return {"error": "only a live module can be switched off"}
    state.update_module(module_id, status="disabled", note=str(why or "")[:500], decided_at=now or time.time())
    state.log("module_disabled", name=m["name"], author=m["author"], why=str(why or "")[:300], subject=m["subject"])
    return {"id": module_id, "status": "disabled"}


# --- the dry run -----------------------------------------------------------------------------------------------------------------
async def _try_build(state, settings, runner, m: dict, now: float) -> dict:
    """A part or place's trial: build it (a part with its default params; a place with the parts it names, live or still waiting)."""
    from . import layouts
    report = {"calls": 1, "errors": [], "refused": [], "perceived": [], "logged": [], "replies": [], "offers": [], "placed": [], "unplaced": []}
    try:
        if m["kind"] == "part":
            b = await layouts.build_part(runner, m, {}, layouts.season(state), layouts.seed_of(m["name"]))
        elif "kinds" in m["manifest"]:                           # a kind's layout: tried on a made-up place of each kind
            from .looks import fallback_scene
            shapes = anchors_n = 0
            for k in m["manifest"]["kinds"]:
                scene = fallback_scene(f"trial-{k}", k, "")
                details = {"key": f"trial-{k}", "label": "a place", "kind": k, "coastal": False, **{x: y for x, y in scene.items()}}
                b = await layouts.build_place(state, settings, runner, m, now, waiting=True, key=details["key"], details=details)
                shapes, anchors_n = shapes + len(b["shapes"]), anchors_n + len(b["anchors"])
                report["calls"] += 1 + len(b["parts"])
            b = {"shapes": [None] * shapes, "anchors": [None] * anchors_n}
        else:
            b = await layouts.build_place(state, settings, runner, m, now, waiting=True)
            report["calls"] += len(b["parts"])
        report["built"] = f"{len(b['shapes'])} shapes, {len(b['anchors'])} anchors"
    except layouts.Bad as e:
        report["errors"].append(f"on_build: {e}")
    report["clean"] = not report["errors"]
    return report


async def dry_run(state, settings, runner, m: dict, now: float) -> dict:
    """Run a module on a copy of the world for DRY_HOURS simulated hours, then each declared event once and each offer once, noting where
    everything it showed along the way went.
    Returns a report; `clean` means no errors and nothing refused."""
    from .state import State
    if m["kind"] in ("part", "place"):
        return await _try_build(state, settings, runner, m, now)
    tmp = Path(tempfile.mkdtemp(prefix="module-dry-"))
    copy_db, copy_world = tmp / "agent.db", tmp / "world.db"
    try:
        with state.lock:
            for path, name in ((copy_db, "main"), (copy_world, "world")):          # the agent's file and the world's (state.WORLD_TABLES)
                dst = sqlite3.connect(path)
                state.db.backup(dst, name=name)
                dst.close()
        world = State(replace(settings, db_path=str(copy_db), world_db_path=str(copy_world)))
        world.update_module(m["id"], status="live", cursor=(world.events(limit=1) or [{"id": 0}])[0]["id"])
        sim = world.module(m["id"])
        report = {"calls": 0, "errors": [], "refused": [], "perceived": [], "logged": [], "replies": [], "offers": [], "slowest_ms": 0,
                  "asked": [], "spoken": [], "happened": []}
        placed, unplaced = {}, {}                                       # every placement seen along the way, not just the last

        async def run(hook, at, **extra):
            last, shown = (world.events(limit=1) or [{"id": 0}])[0]["id"], sim["show"]
            t0 = time.monotonic()
            r = await call(world, settings, runner, sim, hook, at, trial=True, **extra)
            report["slowest_ms"] = max(report["slowest_ms"], round((time.monotonic() - t0) * 1000))
            report["calls"] += 1
            if r["error"]:
                report["errors"].append(f"{hook}: {r['error']}")
            if r["refused"]:
                report["refused"].append(f"{hook}: {r['refused']}")
            if r["reply"]:
                report["replies"].append(f"{extra.get('action')}: {r['reply']}")
            report["logged"] += [e["data"]["text"] if e["kind"] == "module" else e["data"]["read"]["line"] for e in world.events(after_id=last)
                                 if e["kind"] == "module" or e["data"].get("by") and (e["data"].get("read") or {}).get("line")]   # a line, or its own event
            report["spoken"] += [f"{e['data']['name']}: {e['data']['text']}" for e in world.events(after_id=last) if e["kind"] == "companion"]
            sim.update(world.module(sim["id"]))
            if sim.get("happen"):                                       # what would happen, not written on a trial
                h = sim["happen"][0]
                report["happened"].append(f"{h['tone']} {h['category']} ({h.get('severity', 'minor')})")
                world.update_module(sim["id"], happen=[])
                sim["happen"] = []
            asks = sim.get("asks") or []
            if asks:                                                    # the model isn't asked on a trial: the words are stood in for
                report["asked"] += [a["prompt"] for a in asks]
                world.update_module(sim["id"], asks=[])
                sim["asks"] = []
                if "on_answer" in sim["manifest"]["hooks"] and hook != "on_answer":
                    for a in asks:                                   # a schema's answer stands in as none: the module must manage without
                        await run("on_answer", at, answer={"purpose": a["purpose"], **({"text": "", "data": None} if "schema" in a
                                                                                          else {"text": "(the model's words)"})})
            report["perceived"] += [l["text"] for l in sim["lines"]]
            world.update_module(sim["id"], lines=[])
            sim["lines"] = []
            if sim["show"] != shown:
                p, u = _placement(world, settings, sim, at)
                placed.update(dict.fromkeys(p))
                unplaced.update(dict.fromkeys(u))

        hooks = m["manifest"]["hooks"]
        if "on_install" in hooks:
            await run("on_install", now)
        at = now
        while at < now + DRY_HOURS * 3600 and len(report["errors"]) < FAILS_TO_DISABLE:
            at += DRY_STEP_MINUTES * 60
            if "on_time" in hooks and sim["due"] and sim["due"] <= at:
                await run("on_time", at, due=sim["due"])
            if "on_tick" in hooks:
                await run("on_tick", at)
        for kind in m["manifest"]["events"]:
            sample = next((e for e in state.events(limit=500) if e["kind"] == kind), None)
            if sample:
                await run("on_event", at, event=pv.public_event(sample))
        if "on_message" in hooks:
            for name in [v["name"] for v in sim.get("voices") or []][:2] + (m["manifest"].get("hears") or [])[:2]:
                await run("on_message", at, message={"to": name, "text": "Hello.", "from": f"{world_pack.active().agent.name}", "ts": at})
        report["offers"] = [o["name"] for o in sim["offers"]]
        if (why := untended(state, m, report["offers"])):
            report["refused"].append(why)
        if "on_action" in hooks:
            for o in list(sim["offers"]):
                await run("on_action", at, action=o["name"], args={"purpose": "trying it"})
        report["placed"], report["unplaced"] = list(placed), list(unplaced)
        report["asked"], report["spoken"] = list(dict.fromkeys(report["asked"]))[:10], list(dict.fromkeys(report["spoken"]))[:10]
        report["happened"] = report["happened"][:10]
        report["clean"] = not report["errors"] and not report["refused"] and not report["unplaced"] and sim["status"] == "live"
        return report
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def untended(state, m: dict, offers) -> str:
    """Why a thing's workings can't go live ('' if they can): a creation that runs down needs its workings to offer tending it."""
    c = _creation(state, m["manifest"]["subject"]) if m["kind"] == "thing" else None
    if c and "upkeep" in c["spec"]["capabilities"] and m["manifest"].get("tends", "tend") not in offers:
        return f"the {c['name']} runs down: its workings must offer `{m['manifest'].get('tends', 'tend')}`, or nobody could keep it going"
    return ""


def _placement(state, settings, m: dict, now: float) -> tuple[list[str], list[str]]:
    """Where a module's objects would go at the end of its dry run, and which wouldn't fit."""
    from . import worldmap
    kinds = {p["key"]: p["kind"] for p in worldmap.snapshot(state, settings, None, now)["places"]}
    placed, unplaced = [], []
    for key in dict.fromkeys(where(state, m, o["at"]["place"]) for o in m["show"]):
        if key not in kinds:
            unplaced += [f"{o['id']}: {o['at']['place']!r} isn't a place in the world" for o in m["show"] if where(state, m, o["at"]["place"]) == key]
            continue
        from . import layouts
        if layouts.anchors_for(state, key, kinds[key]) is None:   # no layout yet (a first start offers modules before building any)
            placed += [f"{o['id']}: at {key}, once a layout is built there" for o in m["show"] if where(state, m, o["at"]["place"]) == key]
            continue
        ok, bad = objects_for(state, key, kinds[key])
        placed += [f"{o['key'][len(m['name']) + 1:]}: {o['anchor']} at {key}" for o in ok if o["key"].startswith(m["name"] + ":")]
        unplaced += [line[len(m["name"]) + 1:] for line in bad if line.startswith(m["name"] + ":")]
    return placed, unplaced


# --- the library: modules the world proposes for itself ---------------------------------------------------------------------------
LIBRARY = Path(__file__).parent / "module_library"


def library(name: str) -> tuple[dict, str]:
    """A module from the library: (manifest template, source)."""
    return json.loads((LIBRARY / f"{name}.json").read_text()), (LIBRARY / f"{name}.py").read_text()


def world_modules(settings) -> dict:
    """{name: (manifest, source)} for the rules, parts and layouts this world runs, in the order they are offered: its pack's `modules`
    (the engine's and the pack's own, with the params the pack sets over those the settings carry), or, when the pack names none,
    everything the engine ships (RULES)."""
    pack = world_pack.active()
    out = {}
    for where, name, params in pack.modules if pack.modules is not None else (("std", n, {}) for n in RULES):
        man, source = library(name) if where == "std" else pack.module(name)
        if man.get("name") != name:
            raise world_pack.PackError(f"world pack {pack.dir}: modules/{name}.json names itself {man.get('name')!r}")
        base = settings_params(settings, name, man.get("params", {})) if where == "std" and name in SETTINGS_PARAMS else man.get("params", {})
        man = {**man, "params": {**base, **params}} if base or params else man
        if man.get("belongings"):                            # only the kinds of thing this world has (a world without seeds gathers none)
            from . import world as world_content
            kinds, b = set(world_content.kinds()), man["belongings"]
            keep = lambda k, x: x in kinds or k == "takes" and x == "creation"   # noqa: E731  (a creation isn't a kind of item: it's always the world's)
            man = {**man, "belongings": {**b, **{k: [x for x in b[k] if keep(k, x)] for k in ("takes", "gives") if k in b}}}
        out[name] = (man, source)
    return out


SETTINGS_PARAMS = {"gathering": {"speed": "work_speed"}, "crafting": {"speed": "work_speed", "most": "max_active_projects", "cap": "max_active_projects_cap"}, "sky": {"hemisphere": "hemisphere"}, "reading": {"speed": "work_speed"}, "neighborhood": {"invent": "neighbor", "every_hours": "neighbor_writes_every_hours"}, "trade": {"wares": "character_booths"}, "garden": {"plots": "garden_plots", "plots_max": "garden_plots_max", "speed": "garden_speed"},
                   "happenings": {"chance": "happenings_chance", "slot_hours": "happenings_slot_hours", "severity": "happenings_severity",
                                  "seasons": "happenings_seasons", "wake_hour": "wake_hour", "bedtime_hour": "bedtime_hour"}}


def settings_params(settings, name: str, defaults: dict) -> dict:
    """A shipped module's params from the engine's settings (HAPPENINGS_CHANCE and the like), so the owner's tuning still applies."""
    out = dict(defaults)
    for key, attr in SETTINGS_PARAMS.get(name, {}).items():
        val = getattr(settings, attr)
        out[key] = list(val) if isinstance(val, tuple) else val
    return out


RUNS = {"upkeep", "periodic", "sensor", "helper", "companion"}          # capabilities a creation's workings run (a clock that never stops has nothing to run)
WORKS = {"upkeep": "it stops when it runs down, and can be tended", "timekeeper": "it keeps time, and can be set",
         "periodic": "it says something now and then", "sensor": "it tells you when something happens", "helper": "it helps on its own",
         "companion": "it talks, and answers when you talk to it", "provides": "it brings news when you listen"}


def workings_manifest(c: dict) -> tuple[dict, str]:
    """The shipped workings for one creation: (manifest, source), with only the hooks and effects its capabilities need."""
    man, source = library("workings")
    caps = c["spec"]["capabilities"]
    talks, news = "companion" in caps, caps.get("provides", {}).get("ability") == "news"
    hooks = ["on_install"] + (["on_time"] if "upkeep" in caps else []) + (["on_tick"] if {"periodic", "sensor", "helper", "companion"} & set(caps) else []) \
        + (["on_action"] if "upkeep" in caps or "timekeeper" in caps or news else []) + (["on_message"] if talks else []) \
        + (["on_answer"] if talks or news else []) + (["on_request"] if "upkeep" in caps else [])     # a thing that needs tending can be stopped
    finds = caps.get("helper", {}).get("finds") or []
    out = {**man, "name": f"{slug(c['name'])}-workings", "subject": c["name"], "hooks": hooks,
           "proposes": [p for p in man["proposes"] if (p != "give" or finds) and (p not in ("voices", "speak") or talks) and (p != "ask" or talks or news)],
           "belongings": {**man["belongings"], "gives": man["belongings"]["gives"] if finds else []}}    # it gives what it finds
    if "upkeep" not in caps:
        out.pop("tends")
        out.pop("answers")
    return out, source


def slug(text: str) -> str:
    return re.sub(r"-+", "-", re.sub(r"[^a-z0-9]+", "-", text.lower())).strip("-")[:28] or "thing"


async def offer_library(state, settings, runner, now: float | None = None, rules: bool = True, things: bool = True) -> list[int]:
    """The modules shipped with the engine (module_library/), proposed once each whatever the owner later decides: its rules, parts and
    layouts (RULES), and for a timekeeper that needs tending, its clock's workings. They're the engine's own code, so they go live without
    waiting for approval when their trial is clean, and run in a local sandbox when there is no runner. When a new release changes one
    that is live, its new version is proposed the same way; one the owner disabled or rejected is left alone."""
    if settings.module_library != "on":
        return []
    runner = runner or LocalRunner()
    made = []
    runs = world_modules(settings)
    for m in state.modules("live"):                        # one the engine shipped and ships no more (it became part of another), or one
        if m["author"] == SHIPPED and m["kind"] != "thing" and m["name"] not in runs:     # this world doesn't run, steps aside
            disable(state, m["id"], "the engine no longer ships it" if m["name"] not in RULES else "this world doesn't include it", now)
    for name, (man, source) in (runs.items() if rules else ()):                 # the world's own rules, once each, and again when one changes
        reason = man.pop("reason", "")
        last = ([o for o in state.modules() if o["name"] == name] or [None])[-1]
        if last and not (last["author"] in (SHIPPED, "world") and last["status"] == "live"           # once shipped as the world's
                         and (last["source"] != source or last["manifest"] != check_manifest(man, SHIPPED))):
            continue
        r = await propose(state, settings, runner, SHIPPED, man, source, reason, replaces=last["id"] if last else None, now=now)
        if "id" in r:
            made.append(r["id"])
        else:
            log.warning("library module %s refused: %s", name, r["error"])
    for c in (state.creations() if things else ()):                              # a creation's workings, for each one that does something on its own
        caps = c["spec"]["capabilities"]
        if not set(caps) & RUNS and caps.get("provides", {}).get("ability") != "news":
            continue
        man, source = workings_manifest(c)
        last = ([o for o in state.modules() if o["subject"].lower() == c["name"].lower()] or [None])[-1]
        if last and not (last["author"] in (SHIPPED, "world") and last["status"] == "live" and last["name"] == man["name"]
                         and (last["source"] != source or last["manifest"] != check_manifest(man, SHIPPED))):
            continue
        r = await propose(state, settings, runner, SHIPPED, man, source,
                          f"Your {c['name']}'s workings as code: " + "; ".join(WORKS[k] for k in caps if k in WORKS) + ".",
                          replaces=last["id"] if last else None, now=now)
        if "id" in r:
            made.append(r["id"])
        else:
            log.warning("library module for %s refused: %s", c["name"], r["error"])
    return made


def public_row(m: dict, full: bool = False) -> dict:
    """What anyone may see of a module (the code too, once it's live); `full` adds what only the owner sees."""
    out = {k: m[k] for k in ("id", "name", "kind", "author", "subject", "status", "version", "reason", "created_at", "decided_at")}
    out["offers"], out["hooks"] = m["offers"], m["manifest"]["hooks"]
    if full or m["status"] in ("live", "disabled", "replaced"):
        out["source"], out["manifest"] = m["source"], m["manifest"]
    if full:
        out.update(report=m["report"], note=m["note"], state=m["state"], facts=m["facts"], fails=m["fails"], budget=m["budget"])
    return out
