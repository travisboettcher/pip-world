# Signs: the world's regularities, from its data (docs/DESIGN-regularities.md). Each sign is something about the world that moves by a
# rule nobody is told (a cycle of its own, or following another sign some hours behind, perhaps the other way up) and that a carried
# thing shows, at some places or anywhere. A reading says only what is seen, is logged, and settles what the agent said it expected.
# The rules are for the agents to find: by reading at different hours, writing readings down and predicting the next.
#
# A sign is one line of params.signs:
#   "<name>; with <item>; at <place>, <place>; shows <lowest>, ..., <highest>; every <n> hours from <phase>; off <0 to 0.3>"
#   "<name>; with <item>; shows <lowest>, ..., <highest>; after <another sign> by <n> hours"      (`against`: the other way up)
# `at` and `off` are optional. params.uses names the items (the engine asks this module when one of them is used).
import math
import random

HOUR = 3600.0
NOISE_MOST, LEVELS = 0.3, (2, 7)


def number(text):
    try:
        return float(text)
    except ValueError:
        return None


def parse(line):
    """A sign from its line, or None if the line doesn't say one."""
    if not isinstance(line, str):
        return None
    parts = [" ".join(p.split()) for p in line.split(";")]
    s = {"name": parts[0].lower(), "item": "", "places": [], "levels": [], "period": 0.0, "phase": 0.0, "follows": "", "lag": 0.0,
         "invert": False, "noise": 0.0}
    for p in parts[1:]:
        word, _, rest = p.partition(" ")
        rest = rest.strip()
        if word == "with":
            s["item"] = rest.lower()
        elif word == "at":
            s["places"] = [x.strip() for x in rest.split(",") if x.strip()]
        elif word == "shows":
            s["levels"] = [x.strip().lower() for x in rest.split(",") if x.strip()]
        elif word == "every":
            n, _, phase = rest.partition(" hours")
            s["period"], s["phase"] = number(n), number(phase.replace("from", "").strip() or "0")
        elif word in ("after", "against"):
            other, _, lag = rest.rpartition(" by ")
            s["follows"], s["lag"], s["invert"] = other.strip().lower(), number(lag.replace("hours", "").strip()), word == "against"
        elif word == "off":
            s["noise"] = number(rest)
    if not s["name"] or not s["item"] or not LEVELS[0] <= len(s["levels"]) <= LEVELS[1] or len(set(s["levels"])) != len(s["levels"]):
        return None
    if None in (s["period"], s["phase"], s["lag"], s["noise"]) or not 0 <= s["noise"] <= NOISE_MOST or s["lag"] < 0:
        return None
    if bool(s["follows"]) == (s["period"] > 0):               # a cycle of its own or one it follows: one or the other
        return None
    return s


def signs_of(ctx):
    return [s for s in (parse(x) for x in ctx["params"].get("signs") or []) if s]


def height(signs, s, now, depth=0):
    """How high a sign stands at a time, 0 to 1 (hidden: only its level is ever shown)."""
    if s["follows"]:
        other = next((o for o in signs if o["name"] == s["follows"] and o is not s), None)
        if other is None or depth >= 3:
            return 0.0
        h = height(signs, other, now - s["lag"] * HOUR, depth + 1)
        return 1 - h if s["invert"] else h
    return (1 - math.cos(2 * math.pi * (now / HOUR - s["phase"]) / s["period"])) / 2


def level(signs, s, now):
    """What a reading shows at a time: the index of one of the sign's words. Sometimes one off (`noise`), the same all that hour."""
    n = len(s["levels"])
    i = min(n - 1, int(height(signs, s, now) * n))
    if s["noise"] > 0:
        r = random.Random(s["name"] + ":" + str(int(now // HOUR)))
        if r.random() < s["noise"]:
            step = 1 if r.random() < 0.5 else -1
            i = i + step if 0 <= i + step < n else i - step
    return i


def on_action(ctx):
    if ctx["action"] != "use":
        return {}
    a, signs, here = ctx["args"], signs_of(ctx), ctx.get("here")
    item = a["item"]
    mine = [s for s in signs if s["item"] == item]
    if not mine:
        return {"reply": "Your " + item + " shows nothing."}
    if here is None:
        return {"reply": "You can't stop to use your " + item + " on the way."}
    can = [s for s in mine if not s["places"] or here["key"] in s["places"]]
    if not can:
        return {"reply": "Your " + item + " shows nothing here. " + " ".join(
            "It shows " + s["name"] + " at: " + ", ".join(s["places"]) + "." for s in mine)}
    read = [(s, s["levels"][level(signs, s, ctx["now"])]) for s in can]
    shown = "; ".join(s["name"] + ": " + word for s, word in read)
    line = "read " + shown + " (" + here["label"] + ")"
    event = {"kind": "observed", "data": {"item": item, "place": here["key"], "shown": {s["name"]: word for s, word in read}},
             "read": {"line": line, "public": line}}
    reply = "At " + here["label"] + ", your " + item + " shows " + shown
    expect = a.get("expect") or ""
    if not expect:
        return {"reply": reply + ".", "event": event}
    if len(read) > 1:
        return {"reply": reply + ". (Say what you expect when it shows one thing.)", "event": event}
    s, word = read[0]
    if expect not in s["levels"]:
        return {"reply": reply + ". (To say what you expect, use one of the words it can show: " + ", ".join(s["levels"]) + ".)", "event": event}
    error = s["levels"].index(word) - s["levels"].index(expect)
    event["expect"] = [{"kind": "reading", "subject": s["name"], "expected": expect, "actual": word, "error": error,
                        "surprise": ("higher" if error > 0 else "lower") if abs(error) >= 2 else None}]
    return {"reply": reply + (", as you expected." if error == 0 else ". You expected " + expect + "."), "event": event}
