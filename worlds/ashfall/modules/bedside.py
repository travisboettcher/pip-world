# Being looked over (docs/DESIGN-modules.md, `hears`): what Halde finds is how the patient truly is, from the world's own stats, and she
# knows it when they talk (`notes`). What is said to her is read once, by the model, for a complaint and for someone she is asked to go
# to. A complaint always ends: one that comes of a stat on its bad side is over when the stat is off it, and any other is something small
# that has passed a day later; the patient is told so. Sela, a healer with a mind of her own, sees the same of whoever is with her
# at her stillroom. She looks every few minutes (`look_minutes`), not every beat: each look is a run of the sandbox for each agent.
DAYS = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
ILLS = {"radiation": "the radiation", "health": "hurts that haven't healed", "hunger": "hunger", "energy": "plain tiredness"}
ORDERS_KEPT, SMALL = 3, {"with", "your", "that", "have", "from", "left", "right", "keeps", "feel", "feels", "feeling", "still"}


def _cure(ill, at_home, pills):
    bed = "stay in and keep to bed until it falls" if at_home else "go home, it only falls there, and to bed until it does"
    return {"radiation": ("a rad pill now, " if pills else "a rad pill if there is one to be had, ") + bed,
            "health": "rest at home until they close", "hunger": "a proper meal, and it is over today", "energy": "a long sleep, and it is over by morning"}[ill]


def _me(ctx):
    return next((a for a in ctx["agents"] if a["name"] == ctx["agent"]["name"]), None)


def _ills(person):
    return [n for n in ILLS if n in person["low"]]


def _causes(ills):
    return " and ".join(ILLS[n] for n in ills)


def _advice(ctx, ills):
    pills = any("rad pill" in i["name"].lower() for i in ctx["items"])
    return "; ".join(_cure(n, ctx["agent"]["at_home"], pills) for n in ills)


def _when(ctx):
    """When a small thing said now will have passed, in words ("Monday evening")."""
    hours = ctx["time"]["hour"] + ctx["params"]["passes_hours"]
    hour, day = hours % 24, DAYS[(DAYS.index(ctx["time"]["weekday"]) + hours // 24) % 7]
    return day + (" night" if hour < 5 or hour >= 22 else " morning" if hour < 12 else " afternoon" if hour < 18 else " evening")


def _notes(ctx, st, person):
    """What the healer knows on looking the agent over, for when they talk."""
    name, ills = ctx["agent"]["name"], _ills(person)
    if ills:
        found = (f"has looked {name} over: it is {_causes(ills)} and nothing else. What to do: {_advice(ctx, ills)}. "
                 f"Any complaint is that, says {ctx['params']['healer']} by name, and goes as soon as it does.")
    else:
        found = (f"has looked {name} over: nothing is seriously wrong. Any complaint is something small, a strain or a chill: salve, "
                 "keep it warm, and it will be gone in a day.")
    said = [f"The {o['what']} will be gone by {o['when']}, as already said." for o in st["orders"] if o.get("until") and o.get("what")]
    return " ".join([found] + said[:1])[:300]


def _order_line(ctx, o):
    healer = ctx["params"]["healer"]
    if o.get("ills"):
        on = f"on the {o['what']}" if o.get("what") else "looked you over"
        return f"{healer} {on}: it is {_causes(o['ills'])}, nothing else. {_advice(ctx, o['ills']).capitalize()}."
    return f"{healer} on the {o['what']}: nothing serious. Salve, and keep it warm; it will be gone by {o['when']}."


def _seen_here(ctx, person):
    """What the one who keeps the remedies sees of whoever is with them at their own home."""
    if person["key"] != ctx["params"]["remedies"] or not ctx["agent"]["at_home"]:
        return []
    out = []
    for a in ctx["agents"]:
        if a["key"] == person["key"] or a["away"] or a["where"] != person["where"]:
            continue
        ills = _ills(a)
        out.append(f"Looking {a['name']} over: " + (f"it is {_causes(ills)} and nothing else" + (", and it has left them weak" if a["weak"] else "")
                   + f". What helps: {'; '.join(_cure(n, False, True) for n in ills)}." if ills else
                   "nothing is seriously wrong. Any complaint is something small that rest and salve see off in a day."))
    return out


def _look(ctx):
    person = _me(ctx)
    if not person:
        return {}
    healer, now = ctx["params"]["healer"], ctx["now"]
    st = {"orders": [], "notes": "", "status": [], **ctx["state"]}
    over, kept = [], []
    for o in st["orders"]:
        done = not set(o["ills"]) & set(_ills(person)) if o.get("ills") else now >= o["until"]
        (over if done else kept).append(o)
    out = {}
    if over:
        lines = []
        for o in over:
            if o.get("ills"):
                lines.append(f"{_causes(o['ills'])} has let go of you" + (f", and the {o['what']} has gone with it" if o.get("what") else ""))
            else:
                lines.append(f"the {o['what']} has gone: nothing is left of it")
        text = "; ".join(lines)
        out["perceive"] = (text[0].upper() + text[1:])[:170] + f", as {healer} said."
        st["orders"] = kept
    notes = _notes(ctx, st, person) if healer in {p["name"] for p in ctx["people"]} else ""
    if notes != st["notes"]:
        st["notes"], out["notes"] = notes, {healer: notes} if notes else {}
    lines = [_order_line(ctx, o)[:400] for o in st["orders"]] + _seen_here(ctx, person)[:6]
    if lines != st["status"]:
        st["status"], out["status"] = lines, {"title": "Aches and ailments", "lines": lines} if lines else {}
    if st != {"orders": [], "notes": "", "status": [], **ctx["state"]}:
        out["state"] = st
    return out


def on_time(ctx):
    return {**_look(ctx), "schedule": ctx["now"] + ctx["params"]["look_minutes"] * 60}


def on_install(ctx):
    return on_time(ctx)


def on_message(ctx):
    return {**_heard(ctx), "schedule": ctx["now"]}               # what she makes of it shows at the next beat


def _heard(ctx):
    person, me, text = _me(ctx), ctx["agent"], ctx["message"]["text"]
    if not person:
        return {}
    st, out = {"orders": [], "notes": "", "status": [], **ctx["state"]}, {}
    ills = _ills(person)
    if ills and not any(o.get("ills") for o in st["orders"]):                  # looked over: what is truly wrong is said once
        st["orders"] = st["orders"][-(ORDERS_KEPT - 1):] + [{"ills": ills}]
        out["state"] = st
    if ctx["asking"] < 3:
        name, others = me["name"], ", ".join(a["name"] for a in ctx["agents"] if a["key"] != person["key"])
        out["ask"] = {"purpose": "complaint", "most": 60, "prompt": (
            f"{name} said this, face to face, to {ctx['params']['healer']}, a healer: \"{text[:900]}\"\n"
            f"Report `complaint`: what {name} says is wrong with {name}'s own body right now, the one that matters most, in two to four plain words without \"my\" or \"a\" "
            f"(\"numb hand\"). Leave it out if {name} names nothing wrong with themself: thanks, a question, someone else's illness, or news that it "
            f"is better are no complaint.\nReport `come_to`: the name of the one {name} asks {ctx['params']['healer']} to go to, because they are ill or "
            f"can't come themselves: one of {others}. Leave it out unless {name} asks for that."),
            "schema": {"properties": {"complaint": {"type": "string"}, "come_to": {"type": "string"}}}}
    return out


def _plain(what):
    words = " ".join(str(what or "").lower().split(",")[0].split()).strip(" .!\"'").split()
    while words and words[0] in ("a", "an", "the", "my", "her", "his", "their", "some"):
        words = words[1:]
    return " ".join(words[:6])[:50]


def _same(a, b):
    big = lambda s: {w for w in s.split() if len(w) > 3} - SMALL  # noqa: E731
    return a == b or bool(big(a) & big(b))


def on_answer(ctx):
    return {**_told(ctx), "schedule": ctx["now"]}


def _told(ctx):
    data, person, out = ctx["answer"].get("data") or {}, _me(ctx), {}
    if not person:
        return {}
    st = {"orders": [], "notes": "", "status": [], **ctx["state"]}
    what, ills = _plain(data.get("complaint")), _ills(person)
    if what and what not in ("none", "nothing", "no", "n/a", "null") and not any(_same(what, o.get("what", "")) for o in st["orders"]):
        orders = list(st["orders"])
        bare = next((i for i, o in enumerate(orders) if o.get("ills") and not o.get("what")), None)
        if ills and bare is not None:
            orders[bare] = {"ills": orders[bare]["ills"], "what": what}
        elif ills:
            orders.append({"ills": ills, "what": what})
        else:
            orders.append({"what": what, "until": ctx["now"] + ctx["params"]["passes_hours"] * 3600, "when": _when(ctx)})
        st["orders"] = orders[-ORDERS_KEPT:]
        out["state"] = st
    whom = str(data.get("come_to") or "").strip().lower()
    patient = next((a for a in ctx["agents"] if a["name"].lower() == whom and a["key"] != person["key"]), None)
    if patient and not (patient["where"] == person["where"] and not patient["away"]):        # not one who is standing there too
        out["request"] = {"module": "healer", "what": "visit", "args": {"who": patient["name"]}}
        out["perceive"] = f"{ctx['params']['healer']} is packing the bag to go to {patient['name']}."
    return out
