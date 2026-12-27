# Halde, the healer: she lives in a house of her own, where anyone can walk to her, and goes to someone who can't come when she's asked
# (`visit`, asked by `bedside`, which hears what is said to her). She packs her bag first, stays a while where the patient is (longer if
# they are asleep, until they have woken), then goes on to the next who asked, or home.
HALDE = {
    "name": "Halde", "kind": "healer", "about": "the village's healer, behind the green door by the mill; goes to those too ill to walk",
    "persona": "Halde is the village's healer, twenty years after the ash. Before that she kept the book at the gate, and she still writes "
               "everything down. Dry, quick and unhurried; she looks before she talks, says plainly what is wrong and what isn't, what to do about "
               "it and when it will be over, and she doesn't frighten people or guess at worse. What she has found on looking someone over is so: "
               "she never invents an illness, and never takes back what she has said. Most aches are small and she says so. If someone "
               "is too ill to come to her and she is asked to go to them, she says yes, packs her bag and goes at once.",
}
CHECK = 30 * 60                                              # how often she looks at how a visit stands


def on_install(ctx):
    if HALDE["name"] in {p["name"] for p in ctx["people"]} | {a["name"] for a in ctx["agents"]}:
        return {}
    return {"character": dict(HALDE), "state": {"calls": [], "visit": None}}


def _home(ctx):
    return next((p["home"] for p in ctx["people"] if p["name"] == HALDE["name"]), None)


def on_request(ctx):
    who, st = str(ctx["request"]["args"].get("who") or "").strip().lower(), dict(ctx["state"])
    patient = next((a for a in ctx["agents"] if a["name"].lower() == who), None)
    calls, visit = list(st.get("calls") or []), st.get("visit")
    if not patient or not _home(ctx):
        return {"refuse": "she knows of no one by that name to go to"}
    if patient["key"] in [c["who"] for c in calls] + ([visit["who"]] if visit else []):
        return {"refuse": f"she is seeing to {patient['name']} already"}
    calls.append({"who": patient["key"], "at": ctx["now"] + ctx["params"]["pack_minutes"] * 60})
    st["calls"] = calls
    return {"state": st, "schedule": visit["look"] if visit else calls[0]["at"], "reply": f"she packs her bag to go to {patient['name']}"}


def _over(ctx, visit, patient):
    """Whether a visit is done: the patient has gone, or she has been there long enough and they weren't asleep all along."""
    now, p = ctx["now"], ctx["params"]
    if not patient or patient["away"] or patient["where"] != visit["place"]:
        return True
    if patient["asleep"] and not visit["seen"]:
        return now >= visit["since"] + p["wait_hours"] * 3600
    return visit["seen"] and now >= visit["seen"] + p["stay_minutes"] * 60


def on_time(ctx):
    now, st = ctx["now"], dict(ctx["state"])
    by_key, calls, visit = {a["key"]: a for a in ctx["agents"]}, list(st.get("calls") or []), st.get("visit")
    if visit:
        patient = by_key.get(visit["who"])
        if patient and not patient["asleep"] and not visit["seen"]:
            visit = dict(visit, seen=now)
        visit = None if _over(ctx, visit, patient) else dict(visit, look=now + CHECK)
    later = []
    while calls and not visit and calls[0]["at"] <= now:
        call = calls.pop(0)
        patient = by_key.get(call["who"])
        if not patient or patient["where"] == _home(ctx) and not patient["away"]:
            continue                                             # they came to her after all
        if patient["away"]:
            later.append(dict(call, at=now + 600))               # on their way somewhere: she'll go where they end up
            continue
        visit = {"who": call["who"], "place": patient["where"], "since": now, "seen": None if patient["asleep"] else now, "look": now + CHECK}
    calls = calls + later
    st.update(calls=calls, visit=visit)
    out = {"state": st, "whereabouts": {HALDE["name"]: {"at": visit["place"], "doing": f"there on a house call, sent for because {by_key[visit['who']]['name']} is too ill to come to her"}} if visit else {}}
    if visit or calls:
        out["schedule"] = visit["look"] if visit else max(now + 60, min(c["at"] for c in calls))
    return out
