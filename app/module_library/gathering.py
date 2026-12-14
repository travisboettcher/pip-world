# Gathering (docs/DESIGN-world-packs.md, phase 5a): the `gather` tool wherever a place lists it, a session of real time, and when it
# ends a haul drawn from the place's find table (the engine's place data: `here`), smaller the more picked over the place is and a
# little kinder to rare things the better the agent's practice. What is found is given (and remembered where), the place is drawn
# down, the practice counts, a shop's haul goes on account (trade keeps it), and the model is asked for the words.
#
# Two can go out together (docs/DESIGN-together.md, "Joint plans"): `gather` with someone here asks them along (a plan published
# naming them, which lasts as long as the trip); their own `gather` with the first is the yes, and starts a session for both. When it
# ends, the one who asked draws the haul (two pairs of hands), keeps half, and hands the other's instance its share.
import random

RARE_WEIGHT = 6          # things at or below this weight are rare: practice helps find them
MINUTES_PER_FIND = 10    # one draw from the table per this many minutes (before the place is picked over)
MAX_DRAWS = 8
MIN_YIELD = 0.2
MOST = 20                # the most of one thing a haul gives


def _clamp(v, lo, hi, default):
    try:
        return max(lo, min(hi, int(v)))
    except (TypeError, ValueError):
        return default


def draw(rng, table, minutes, factor, skill):
    """The haul: [name, kind, qty, description, attrs]. Weighted draws; practice nudges rare finds up; a picked-over place gives less."""
    n = max(0, min(MAX_DRAWS, round(minutes / MINUTES_PER_FIND * factor + rng.uniform(-0.5, 0.5))))
    weights = [w * (1 + 0.15 * skill) if w <= RARE_WEIGHT else w for _, _, w, _, _, _ in table]
    found = {}
    for _ in range(n):
        name, kind, _, span, desc, attrs = rng.choices(table, weights=weights)[0]
        qty = max(1, round(rng.randint(span[0], span[1]) * (0.5 + 0.5 * factor)))
        if name in found:
            found[name][2] += qty
        else:
            found[name] = [name, kind, qty, desc, attrs]
    return list(found.values())


def words(label, minutes, found, depleted):
    if not found:
        return "You spend about " + str(minutes) + " minutes at " + label + " and come away with nothing" + (
            ": it's been picked over." if depleted else ".")
    return ("You spend about " + str(minutes) + " minutes at " + label + " and find " + ", ".join(str(f[2]) + " " + f[0] for f in found)
            + (", though it's getting picked over." if depleted else "."))


def split(found):
    """A haul shared between two, as evenly as it goes: (the one who asked's, the other's); an odd one goes to each in turn."""
    mine, theirs, extra_mine = [], [], True
    for name, kind, qty, desc, attrs in found:
        qty = min(MOST, qty)
        a, b = (qty - qty // 2, qty // 2) if extra_mine else (qty // 2, qty - qty // 2)
        if qty % 2:
            extra_mine = not extra_mine
        if a:
            mine.append([name, kind, a, desc, attrs])
        if b:
            theirs.append([name, kind, b, desc, attrs])
    return mine, theirs


def someone(ctx, who):
    """Another of the world's agents by name or key (not this one), or None."""
    q = str(who).strip().lower()
    return next((a for a in ctx["agents"] if q and q in (a["key"], a["name"].lower()) and a["name"] != ctx["agent"]["name"]), None)


def with_someone(ctx, here, minutes, who):
    """`gather` with someone: go along if they asked this agent (the yes), else ask them."""
    other = someone(ctx, who)
    if not other:
        return {"reply": "error: there's no one called " + repr(str(who)) + " to go with"}
    if other["where"] != ctx["agent"]["where"]:
        return {"reply": "error: " + other["name"] + " isn't here"}
    if here["shop_hours"] and here["trades"]:
        return {"reply": "error: what's here is someone's stock, taken on account: that's for one at a time"}
    what, lo, hi = here["gerund"] + " at " + here["label"], here["session"][0], here["session"][1]
    asked = next((j for j in ctx["joint"] if j["owner"] == other["key"] and j["together"]), None)
    if asked:
        minutes = _clamp(asked["brief"].split(" ")[0], lo, hi, minutes)
        real = max(1, round(minutes / ctx["params"]["speed"]))
        return {"session": {"minutes": real, "label": "out " + what, "working": True, "with": other["key"], "plan": asked["plan"]},
                "doing": {"activity": "gathering", "description": what + " with " + other["name"]},
                "store": {"trip": {"asked": None}}, "publish": {"plans": []},
                "reply": ("you and " + other["name"] + " set about " + what + " for " + str(minutes) + " min. You'll see what you found in about "
                          + str(real) + " min.")}
    return {"publish": {"plans": [{"id": 1, "name": what, "status": "active", "with": [other["key"]], "last_touched": ctx["now"],
                                    "brief": str(minutes) + " min, " + what + ": to go along, gather with " + ctx["agent"]["name"]}]},
            "store": {"trip": {"asked": {"place": here["key"], "minutes": minutes, "name": other["name"]}}},
            "reply": ("you ask " + other["name"] + " to come " + what + " with you (" + str(minutes) + " min). You'll set out together when "
                      + other["name"] + " says so too; gather on your own takes it back.")}


def on_action(ctx):
    here = ctx["here"]
    if not here or not here["finds"]:
        return {"reply": "error: there's nothing to gather here"}
    lo, hi = here["session"]
    minutes = _clamp(ctx["args"].get("minutes"), lo, hi, min(30, hi))
    if ctx["args"].get("with"):
        return with_someone(ctx, here, minutes, ctx["args"]["with"])
    speed = ctx["params"]["speed"]
    real = max(1, round(minutes / speed))
    note = " The ground looks well picked over." if here["stock"] < here["full_at"] else ""
    took_back = {"publish": {"plans": []}} if ctx["store"].get("trip", {}).get("asked") else {}
    return {"session": {"minutes": real, "label": "out " + here["gerund"] + " at " + here["label"], "working": True},
            "doing": {"activity": "gathering", "description": here["gerund"] + " at " + here["label"]},
            **took_back, "store": {"trip": {"now": {"place": here["key"], "minutes": minutes}, "asked": None}},
            "reply": ("you set about " + here["gerund"] + " at " + here["label"] + " for " + str(minutes) + " min." + note
                      + " You'll see what you found in about " + str(real) + " min.")}


def on_time(ctx):
    """The session is over (its time is up, or the agent rested): the haul."""
    s, trip, here = ctx.get("session"), ctx["store"].get("trip", {}).get("now"), ctx["here"]
    if s and s.get("parties"):
        return together(ctx, s, ctx["store"].get("trip", {}).get("asked"), here)
    if not s or not trip:
        return {}
    out = {"store": {"trip": {"now": None}}}
    if not here or here["key"] != trip["place"] or not here["finds"]:
        return out
    minutes = trip["minutes"]
    if s["interrupted"]:
        minutes = min(minutes, s["minutes"] * ctx["params"]["speed"])
    factor = max(MIN_YIELD, min(1.0, here["stock"] / here["full_at"])) if here["full_at"] else 1.0
    practice = ctx["params"]["practice"]
    skill = sum(ctx["abilities"].get(a, 0) for a in practice) / max(1, len(practice))
    found = draw(random.Random(ctx["seed"]), here["finds"], minutes, factor, skill)
    depleted = factor < 0.5
    if minutes > 0:
        out["deplete"] = {"amount": min(240, minutes), "place": here["key"]}
        out["practice"] = {a: minutes / len(practice) for a in practice}
    if found:
        out["give"] = [{"item": f[0], "qty": min(MOST, f[2]), "kind": f[1], "description": f[3], "attrs": f[4], "at": here["key"]} for f in found]
        if here["shop_hours"] and here["trades"] and "owe" in ctx["answers"].get("trade", []):     # on account, kept by trade
            out["request"] = {"module": "trade", "what": "owe", "args": {"place": here["key"], "items": {f[0]: min(MOST, f[2]) for f in found}}}
    if ctx["agent"]["activity"] == "gathering":
        out["doing"] = {"activity": "idle", "description": "just back from " + here["gerund"] + " at " + here["label"]}
    account = (" It's on account at " + here["label"] + ": they're happy for you to settle up later.") if out.get("request") else ""
    text = words(here["label"], round(minutes), found, depleted) + account
    items = [{"name": f[0], "qty": min(MOST, f[2])} for f in found]
    if s["interrupted"]:                                     # cut short: told plainly, at once
        out.update(event=haul(text + " (You cut it short.)", items, tried(here, minutes, items, depleted)), wake=True)
        return out
    got = ", ".join(str(i["qty"]) + " " + i["name"] for i in items) or "nothing"
    out["store"]["trip"]["told"] = {"text": text, "items": items, "account": account, "tried": tried(here, minutes, items, depleted)}
    out["ask"] = {"purpose": "haul", "most": 300, "prompt": (
        ctx["agent"]["name"] + " spent about " + str(round(minutes)) + " minutes " + here["gerund"] + " at " + here["label"]
        + ". What was found (already decided; mention only these, invent no other finds): " + got + "."
        + (" The place is getting picked over, so there was little to find." if depleted else "")
        + " Describe the outing in 1-2 short concrete sentences (under 40 words), second person ('You ...'), in the manner of someone"
        + " poking around in this kind of place. No numbers.")}
    return out


def together(ctx, s, asked, here):
    """An outing with someone is over, heard here (the one who asked): the haul of two pairs of hands, split; this agent's half is
    given, the other's goes to their instance; and who went is written in the ledger."""
    out = {"store": {"trip": {"asked": None}}, "publish": {"plans": []}}
    if not asked or not here or here["key"] != asked["place"] or not here["finds"]:
        return out
    minutes, partner = asked["minutes"], s["parties"][0]
    if s["interrupted"]:
        minutes = min(minutes, s["minutes"] * ctx["params"]["speed"])
    factor = max(MIN_YIELD, min(1.0, here["stock"] / here["full_at"])) if here["full_at"] else 1.0
    practice = ctx["params"]["practice"]
    skill = sum(ctx["abilities"].get(a, 0) for a in practice) / max(1, len(practice))
    mine, theirs = split(draw(random.Random(ctx["seed"]), here["finds"], minutes * 2, factor, skill))
    depleted, what = factor < 0.5, here["gerund"] + " at " + here["label"]
    if minutes > 0:
        out["deplete"] = {"amount": min(240, minutes * 2), "place": here["key"]}
        out["practice"] = {a: minutes / len(practice) for a in practice}
    if mine:
        out["give"] = [{"item": f[0], "qty": f[2], "kind": f[1], "description": f[3], "attrs": f[4], "at": here["key"]} for f in mine]
    if ctx["agent"]["activity"] == "gathering":
        out["doing"] = {"activity": "idle", "description": "just back from " + what}
    me = next((a["key"] for a in ctx["agents"] if a["name"] == ctx["agent"]["name"]), "")
    cut = " (You cut it short.)" if s["interrupted"] else ""
    out["request"] = {"module": "gathering", "what": "share", "to": partner, "plan": s["plan"], "args": {
        "items": [[f[0], f[1], f[2]] for f in theirs], "place": here["key"], "minutes": round(minutes),
        "text": words_together(ctx["agent"]["name"], here["label"], here["gerund"], round(minutes), theirs, depleted) + cut}}
    out["contribution"] = [{"plan": s["plan"], "who": who, "what": "went " + what, "minutes": round(minutes)} for who in (partner, me) if who]
    items = [{"name": f[0], "qty": f[2]} for f in mine]
    text = words_together(asked["name"], here["label"], here["gerund"], round(minutes), mine, depleted) + cut
    out.update(event=haul(text, items, tried(here, minutes, items, depleted)), wake=True)
    return out


def words_together(other, label, gerund, minutes, share, depleted):
    got = ", ".join(str(f[2]) + " " + f[0] for f in share)
    return ("You and " + other + " spend about " + str(minutes) + " minutes " + gerund + " at " + label + " and find "
            + ("enough to share. Your half: " + got if got else "little: nothing comes to you")
            + (", though it's getting picked over." if depleted else "."))


def on_request(ctx):
    """This agent's share of an outing with someone, handed over by their instance when it ended."""
    r = ctx["request"]
    if r["what"] != "share" or not r.get("from_agent"):
        return {"refuse": "a share comes from the one the outing was with"}
    a, here = r["args"], ctx["here"]
    known = {f[0]: f for f in here["finds"]} if here and here["key"] == a["place"] else {}
    items = [{"name": name, "qty": qty} for name, kind, qty in a["items"]]
    out = {"event": haul(a["text"], items, None), "wake": True}
    if items:
        out["give"] = [{"item": name, "qty": qty, "kind": kind, "description": known[name][4] if name in known else "",
                        "attrs": known[name][5] if name in known else {}, "at": a["place"]} for name, kind, qty in a["items"]]
    practice = ctx["params"]["practice"]
    if a["minutes"] > 0:
        out["practice"] = {p: a["minutes"] / len(practice) for p in practice}
    if ctx["agent"]["activity"] == "gathering":
        out["doing"] = {"activity": "idle", "description": "just back from an outing"}
    return out


def tried(here, minutes, items, depleted):
    """The outing as something tried (a precedent: docs/DESIGN-precedents.md): where and in what state, how long was given to it, and
    whether it was worth it. It is about the place."""
    return {"situation": (here["gerund"] + " at " + here["label"])[:170] + (" when it was picked over" if depleted else ""),
            "approach": "spent about " + str(round(minutes)) + " minutes there",
            "outcome": "good" if len(items) > 1 else "mixed" if items else "bad", "subject": here["label"][:40]}


def haul(text, items, precedent):
    """What came of a trip, as the engine reads it: a moment of the day, how the `gather` tool went, a first for each new find, and the
    outing as something tried."""
    read = {"line": text, "moment": text, "public": text, "tally": [{"group": "tool", "name": "gather", "outcome": "good" if items else "bad"}],
            "firsts": [{"key": "found:" + i["name"], "label": "found " + i["name"]} for i in items[:8]],
            **({"precedent": precedent} if precedent else {})}
    return {"kind": "haul", "data": {"items": items}, "read": read}


def on_answer(ctx):
    told = ctx["store"].get("trip", {}).get("told")
    if not told or ctx["answer"]["purpose"] != "haul":
        return {}
    said = " ".join(ctx["answer"]["text"].split())[:300]
    text = (said + told["account"]) if said else told["text"]           # the model's words, or the plain ones if none came
    return {"store": {"trip": {"told": None}}, "event": haul(text, told["items"], told.get("tried")), "wake": True}
