"""Precedents: "you've been here before" (docs/DESIGN-precedents.md).

A memory is a line; a belief is general. A precedent is the record between them: a situation, what the agent tried, and how it went. It
is always the trace of something that happened: a module's event says so (`read.precedent`), in the module's and the agent's own words,
and the engine keeps it with where the agent was and with whom. It comes back when a module publishes what the agent is `facing` and
the two situations are alike, by an absolute bar (a wrong "you've been here before" is worse than none). Acting on one is a use and
keeps it easy to bring back; one never used fades from coming to mind, though `recall` still finds it. No model calls.
"""
import json
from datetime import date

from . import modules
from . import places
from .memory import ago
from .reminders import TAKEN_UP_WORDS, YOUNG_HOURS, activation, fade_line, words
from .text import clip

OUTCOMES = ("good", "mixed", "bad")
WENT = {"good": "well", "mixed": "partly well", "bad": "badly"}
TEXT_MAX, SUBJECT_MAX = 200, 40
LIKE_WORDS = 3              # content words two situations share when they are fully alike
SUBJECT_BONUS = 0.5         # about the same thing (a craft, a place, a person)
CONTEXT_BONUS = 0.5         # at the same place (away from home) or with someone who was there
SHOW_MIN = 1.0              # the least likeness worth saying "you've been here before"
FADE_IMPORTANCE = 10        # a precedent never used fades after about four weeks (reminders.fade_line)
CANDIDATES = 500            # the newest precedents looked through
FACING_MOST = 4             # things faced that are looked up in one turn
NOVEL_KEPT = 50
RECALL_WORDS, RECALL_MOST = 2, 3
TOLD = "told:"              # the source of a precedent read from someone's page: "told:<their name>" (know-how that travels)
TOLD_WEIGHT = 0.8           # what was read counts a little under what was lived
TOLD_MOST = 3               # precedents one reading of a thing takes in
WRITTEN_WORDS = 2           # content words a page shares with something learned, for the page to carry it


def _text(v, name: str, what: str, needed: bool) -> str:
    if v is None and not needed:
        return ""
    if not isinstance(v, str) or len(v) > TEXT_MAX or (needed and not v.strip()):
        raise ValueError(f"`precedent.{name}` is {what}, in words (at most {TEXT_MAX} characters)")
    return " ".join(v.split())


def check(v) -> dict:
    """A precedent as a module gives it, checked: {situation, approach, outcome, lesson, subject}. ValueError says what's wrong."""
    if not isinstance(v, dict) or set(v) - {"situation", "approach", "outcome", "lesson", "subject"}:
        raise ValueError("`precedent` is {situation, approach, outcome, lesson?, subject?}")
    situation = _text(v.get("situation"), "situation", "what was faced", True)
    approach = _text(v.get("approach"), "approach", "what was tried", True)
    if v.get("outcome") not in OUTCOMES:
        raise ValueError(f"`precedent.outcome` is one of: {', '.join(OUTCOMES)}")
    lesson = _text(v.get("lesson"), "lesson", "what was learned", False)
    subject = v.get("subject")
    if subject is not None and (not isinstance(subject, str) or len(subject) > SUBJECT_MAX):
        raise ValueError(f"`precedent.subject` is a word or two for what it is about (at most {SUBJECT_MAX} characters)")
    return {"situation": situation, "approach": approach, "outcome": v["outcome"], "lesson": lesson,
            "subject": " ".join((subject or "").lower().split())}


def record(state, source: str, p: dict, event: int | None = None, now: float | None = None) -> int | None:
    """Keep a (checked) precedent, with where the agent is and who is there. None if precedents are off, the event already made one, or
    the day has had its share (PRECEDENTS_PER_DAY)."""
    import time
    now = now or time.time()
    if state.s.precedents == "off":
        return None
    have = state.precedents(CANDIDATES)
    if event is not None and any(x["event"] == event for x in have):
        return None
    day = date.fromtimestamp(now)
    if sum(1 for x in have if date.fromtimestamp(x["ts"]) == day) >= state.s.precedents_per_day:
        return None
    ctx = state._context_now("precedent", {})
    return state.add_precedent(ts=now, source=source, situation=p["situation"], approach=p["approach"], outcome=p["outcome"],
                               lesson=p.get("lesson", ""), subject=p.get("subject", ""), event=event, place=ctx["place"] or "",
                               people=ctx["people"], plan=ctx["project"] or "")


def told_by(p: dict) -> str:
    """Whose it was, for a precedent read from their page; "" for one the agent lived."""
    return p["source"][len(TOLD):] if p["source"].startswith(TOLD) else ""


def written(state, text: str) -> dict | None:
    """What a page being written carries: the agent's own precedent (one it lived, not one it read) most like the words, the newer
    of equals; None if nothing it learned is what the page is about."""
    if state.s.precedents == "off":
        return None
    asked, best, most = set(words(text)), None, WRITTEN_WORDS - 1
    for p in state.precedents(CANDIDATES):
        shared = len(asked & set(words(" ".join((p["situation"], p["approach"], p["lesson"])))))
        if shared > most and not told_by(p):
            best, most = p, shared
    return {k: best[k] for k in ("situation", "approach", "outcome", "lesson", "subject")} if best else None


def carried(knows: dict) -> str:
    return f"{knows['situation']}: \"{knows['approach']}\" went {WENT[knows['outcome']]}"


def learn(state, pages: list[dict], me: str, now: float) -> list[tuple[str, dict]]:
    """Reading pages: what others' pages carry that the reader doesn't hold yet becomes precedents of the reader's own, as told
    (TOLD_MOST a reading, the newest pages first). [(whose, what)] of what was taken in."""
    if state.s.precedents == "off":
        return []
    held = {(p["situation"], p["approach"]) for p in state.precedents(CANDIDATES)}
    out = []
    for page in reversed(pages):
        knows = page.get("knows")
        who = knows.get("from") if isinstance(knows, dict) else None
        if not isinstance(who, str) or not who.strip() or who == me or len(out) >= TOLD_MOST:
            continue
        try:
            p = check({k: v for k, v in knows.items() if k != "from"})
        except ValueError:
            continue
        if (p["situation"], p["approach"]) in held:
            continue
        if record(state, TOLD + who.strip()[:SUBJECT_MAX], p, None, now) is None:
            break                                           # the day has had its share
        held.add((p["situation"], p["approach"]))
        out.append((who.strip(), p))
    return out


def faced(state) -> list[dict]:
    """What the agent is up against now: what live modules publish as `facing`, and the place it is at when away from home (the
    engine's own: anything tried there before is about that place)."""
    here = places.present_at(state)
    out = modules.facing(state)
    if here and here != places.home_key():
        label = places.label(here)
        out.append({"module": "", "situation": f"at {label}", "subject": label.lower(), "hard": False})
    return out


def _alike(state, f: dict, p: dict) -> tuple[float, int]:
    """(how alike a thing faced and a precedent are, the content words their situations share)."""
    shared = len(set(words(f["situation"])) & set(words(p["situation"])))
    here = places.present_at(state)
    ctx = state._context_now("precedent", {})
    same_place = bool(here and here != places.home_key() and p["place"] == here)
    score = min(1.0, shared / LIKE_WORDS) + SUBJECT_BONUS * bool(f.get("subject") and f["subject"].lower() == p["subject"]) \
        + CONTEXT_BONUS * bool(same_place or set(ctx["people"]) & set(p["people"]))
    return score, shared


def choose(state, settings, f: dict, now: float) -> list[dict]:
    """The precedents a thing faced brings back (at most PRECEDENTS_SHOWN), each with its `score`: the most alike, then the most alike
    that went otherwise (one that went well and one that went badly before two of a kind), then the rest in order."""
    scored = []
    for p in state.precedents(CANDIDATES):
        if p["ts"] > now - YOUNG_HOURS * 3600 or activation(p["uses"], now) < fade_line(FADE_IMPORTANCE):
            continue
        score, shared = _alike(state, f, p)
        score *= TOLD_WEIGHT if told_by(p) else 1
        if shared and score >= SHOW_MIN:
            scored.append({**p, "score": round(score, 3)})
    scored.sort(key=lambda p: (-p["score"], -p["ts"]))
    if not scored:
        return []
    won = [scored[0]]
    other = next((p for p in scored if p["outcome"] != won[0]["outcome"]), None)
    if other:
        won.append(other)
    won += [p for p in scored if p not in won]
    return won[:max(0, settings.precedents_shown)]


def line(p: dict, now: float) -> str:
    about = f" ({p['subject']})" if p["subject"] else ""
    who = told_by(p)
    tried, learned = (f"{who} wrote that they tried", "They learned") if who else ("you tried", "You learned")
    return (f"- {ago(p['ts'], now)}{about}, {p['situation']}: {tried} \"{p['approach']}\", and it went {WENT[p['outcome']]}."
            + (f" {learned}: {p['lesson']}" if p["lesson"] else ""))


def _spot(situation: str) -> str:
    return " ".join(sorted(set(words(situation))))


def taken_up(state, now: float) -> list[int]:
    """Precedents the agent acted on since they were shown: what it did shares TAKEN_UP_WORDS content words with what was tried then."""
    last = state.meta("precedents_event")
    if not last or state.meta("precedents_checked") == last:
        return []
    did = [e for e in state.events(200, after_id=int(last)) if e["kind"] == "tool"]
    if not did:
        return []
    state.set_meta(precedents_checked=last)
    said = set(words(" ".join(str(e["data"].get("args", "")) for e in did)))
    shown = next((e["data"] for e in state.events(1, before_id=int(last) + 1) if e["kind"] == "precedents_shown"), {})
    ids = [x["id"] for x in shown.get("shown", [])
           if (p := state.precedent(x["id"])) and len(set(words(p["approach"])) & said) >= TAKEN_UP_WORDS]
    state.use_precedents(ids, now)
    return ids


def step(state, settings, now: float) -> list[str]:
    """One turn: count what was taken up, look up what live modules say the agent is facing, log what came back (once, while it stays
    the same), and the lines to show. A hard spot with nothing like it is said so, once."""
    if settings.precedents == "off":
        return []
    taken_up(state, now)
    won, novel, about = [], [], []
    for f in faced(state)[:FACING_MOST]:
        found = choose(state, settings, f, now)
        if found:
            about.append(f["situation"])
            won += [p for p in found if p["id"] not in [w["id"] for w in won]]
        elif f["hard"]:
            novel.append(f["situation"])
    won = won[:max(0, settings.precedents_shown)]
    if won:
        key = json.dumps([w["id"] for w in won])
        if state.meta("precedents_last") != key:
            eid = state.log("precedents_shown", shown=[{"id": w["id"], "score": w["score"]} for w in won], facing=about)
            state.set_meta(precedents_last=key, precedents_event=str(eid))
            state.mark_precedents_shown([w["id"] for w in won], now)
    if settings.precedents != "on":
        return []
    out = ["You've been here before:"] + [line(w, now) for w in won] if won else []
    if not won:
        try:
            seen = list(json.loads(state.meta("precedents_novel") or "[]"))
        except ValueError:
            seen = []
        for s in novel:
            if _spot(s) and _spot(s) not in seen:
                seen.append(_spot(s))
                out.append(f"Nothing you've done before is like this: {clip(s, TEXT_MAX)}")
        if out:
            state.set_meta(precedents_novel=json.dumps(seen[-NOVEL_KEPT:]))
    return out


def recall(state, query: str, now: float) -> list[str]:
    """What `recall` adds: precedents whose subject the query names, or that share RECALL_WORDS content words with it (in what was
    faced, tried or learned). Finding them is a use."""
    asked = set(words(query))
    hits = [p for p in state.precedents(CANDIDATES)
            if (p["subject"] and set(words(p["subject"])) <= asked and words(p["subject"]))
            or len(asked & set(words(" ".join((p["situation"], p["approach"], p["lesson"]))))) >= RECALL_WORDS][:RECALL_MOST]
    if not hits:
        return []
    state.use_precedents([p["id"] for p in hits], now)
    return ["What you tried before:"] + [line(p, now) for p in hits]


GROUP_MIN, GROUPS_MOST = 3, 3


def groups(state, since: float) -> list[dict]:
    """Things tried more than once that went the same way, for the night's reflection to draw a rule of thumb from (the agent's to write;
    the engine only puts the evidence together): precedents about the same subject, with the same plain outcome (good or bad), whose
    approaches share a content word, GROUP_MIN or more of them and at least one new since `since`. [{subject, outcome, like, events, n}],
    the largest first, GROUPS_MOST at most. Each is evidence by the event it came from."""
    by = {}
    for p in state.precedents(CANDIDATES):
        if p["subject"] and p["event"] is not None and p["outcome"] in ("good", "bad"):
            by.setdefault((p["subject"], p["outcome"]), []).append(p)
    out = []
    for (subject, outcome), ps in by.items():
        counts = {}
        for p in ps:
            for w in set(words(p["approach"])):
                counts[w] = counts.get(w, 0) + 1
        common = sorted((w for w, n in counts.items() if n >= GROUP_MIN), key=lambda w: (-counts[w], w))
        if not common:
            continue
        members = sorted((p for p in ps if common[0] in words(p["approach"])), key=lambda p: p["ts"])
        if not any(p["ts"] > since for p in members):
            continue
        shared = set.intersection(*(set(words(p["approach"])) for p in members))
        like = " ".join(w for w in dict.fromkeys(words(members[-1]["approach"])) if w in shared)
        out.append({"subject": subject, "outcome": outcome, "like": like, "events": [p["event"] for p in members], "n": len(members)})
    return sorted(out, key=lambda g: (-g["n"], g["subject"]))[:GROUPS_MOST]


def group_lines(found: list[dict]) -> list[str]:
    return [f"- [{', '.join(f'e{e}' for e in g['events'])}] {g['subject']}: {g['n']} times you tried something like \"{g['like']}\", "
            f"and each time it went {WENT[g['outcome']]}" for g in found]
