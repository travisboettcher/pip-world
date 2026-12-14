"""Word given (docs/DESIGN-together.md, "Word given"): a to-do owed to someone. An agent that means a promise writes it down with who
it is for, as it writes a calendar entry. The engine reads no promises out of speech and tells the other nothing; it shows the to-do
with the person, and when it is crossed off it says what it saw pass between the two since it was written (something handed over, a
meeting met, a letter sent, or nothing). It counts word given and word kept, and judges no one: whether someone is reliable is for each
agent's own reflection to conclude.
"""
from . import conversation as conv
from . import memory
from . import calendar

GIVEN, KEPT, DROPPED = "given", "kept", "dropped"
EVENTS = 2000                   # how many events since the to-do was written are looked through


def given(state, m: dict) -> None:
    """An owed to-do was written."""
    state.log("word", what=GIVEN, id=m["id"], text=m["text"], **{"for": m["person"]})


def passed(state, person: str, since: float) -> tuple[list[str], bool]:
    """What the engine saw pass from the agent to `person` since then (oldest first, each once), and whether the two have spoken or
    handed each other anything at all."""
    out, seen = [], False
    for e in state.events_since(since, limit=EVENTS):
        k, d = e["kind"], e["data"]
        line = ""
        if (said := conv._said(e)) and said[0] == person:
            seen = True
            if k == "gave":
                line = f"you gave {person} {d['text']}"
        elif k == "calendar" and d.get("with") == person and d.get("outcome") == "met":
            seen, line = True, f"you and {person} met as you'd put down"
        elif k == "letter_sent" and d.get("to") == person:
            line = f"you wrote to {person}"
        if line and line not in out:
            out.append(line)
    return out, seen


def settle(state, m: dict, outcome: str = "") -> str:
    """Cross off an owed to-do, with what was seen: the rest of the tool's answer."""
    person = m["person"]
    evidence, seen = passed(state, person, m["ts"])
    if evidence:
        note, said = f"({'; '.join(evidence)})", f"; since you wrote it, {'; '.join(evidence)}"
    elif seen:
        note, said = "", f"; you've talked with {person} since you wrote it, and nothing else passed between you"
    else:
        note, said = "(not seen since)", f"; you haven't seen {person} since you wrote it"
    state.resolve_memory(m["id"], " ".join(x for x in (outcome, note) if x))
    state.log("word", what=KEPT if evidence else DROPPED, id=m["id"], text=m["text"], evidence=evidence, **{"for": person})
    return said


def label(state, m: dict, now: float) -> str:
    """" (for Hester, written 2 days ago; Hester is here)", or nothing for a to-do owed to no one."""
    if not m["person"]:
        return ""
    here = f"; {m['person']} is here" if calendar.together(state, m["person"]) else ""
    return f" (for {m['person']}, written {memory.ago(m['ts'], now)}{here})"
