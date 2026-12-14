"""What makes talk read like talk, shared by every kind of conversation in the world: a check for saying the same thing twice, and the
transcripts the agent is shown of a visit and of a chat with a visitor (see docs/DESIGN-conversation.md)."""
import difflib
import re
import time

from .text import clip

SHINGLE = 6           # runs of this many words said before...
COVERED = 0.4         # ...covering this share of a line make it a repeat (one stock phrase in a new line doesn't: 2026-12-02)
SIMILAR = 0.8         # or a line this alike as a whole
THREAD_LINES = 10     # lines of a chat with a visitor the agent is shown
THREAD_DAYS = 3
VISIT_LINES = 8
OTHER_LINES = 6       # in a talk's timeline: the latest lines with others here...
OTHERS_SECONDS = 3600 # ...no older than this
OTHER_CLIP = 200


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", re.sub(r"\*[^*]*\*", " ", str(text or "").lower()))


def repeated(text: str, earlier) -> str | None:
    """The one of the `earlier` lines that `text` says again, or None: runs of SHINGLE words in common covering COVERED of it, or nearly
    the same line. Stage directions in *asterisks* are left out."""
    words = _words(text)
    plain = " ".join(words)
    for other in earlier:
        theirs = _words(other)
        shared = {tuple(theirs[i:i + SHINGLE]) for i in range(len(theirs) - SHINGLE + 1)}
        covered = {j for i in range(len(words) - SHINGLE + 1) if tuple(words[i:i + SHINGLE]) in shared for j in range(i, i + SHINGLE)}
        if words and len(covered) / len(words) >= COVERED:
            return other
        if len(words) >= 5 and difflib.SequenceMatcher(None, plain, " ".join(theirs)).ratio() >= SIMILAR:     # a short "thank you" may come twice
            return other
    return None


def repeats(text: str, earlier) -> bool:
    """Does `text` say again what one of the `earlier` lines said (`repeated`)?"""
    return repeated(text, earlier) is not None


def _said(e: dict) -> tuple[str, bool, str, bool] | None:
    """A line between the agent and someone in person, or None: (who it was with, whether the agent's, the words or what was handed,
    whether it was a handing over, others.hand)."""
    kind, d = e["kind"], e["data"]
    if kind == "companion" or (kind == "inbox" and d.get("source") == "agent"):
        return d.get("name") if kind == "companion" else d.get("sender"), False, d["text"], False
    if kind == "gift" and d.get("source") == "agent":
        return d.get("sender"), False, d["text"], True
    if kind == "named":                                    # named on a plan before the one named (joint.py)
        return d["to_name"], True, f"(name them on a plan of yours: {d['text']})", False
    if kind == "named_by":
        return d["sender"], False, f"(names you on a plan of theirs: {d['text']})", False
    if kind == "put_down":                                 # a meeting put down, or crossed out, before the one it is with (calendar.py)
        return d["to_name"], True, f"({'cross out of' if d.get('off') else 'put down in'} your calendar, with them: {d['text']})", False
    if kind == "saw_put_down":
        return d["sender"], False, f"({'crosses out of' if d.get('off') else 'puts down in'} their calendar, with you: {d['text']})", False
    if kind in ("say", "gave") and d.get("to_name"):
        return d["to_name"], True, d["text"], kind == "gave"
    return None


def visit_lines(state, name: str, since: float) -> list[str]:
    """This visit, in full: what `name` and the agent have said to each other since the agent arrived (oldest first)."""
    out = []
    for e in reversed(state.events(200)):
        if e["ts"] < since or not (said := _said(e)) or said[0] != name:
            continue
        _, mine, words, handed = said
        if handed:
            words = f"(hand {name} {words})" if mine else f"(hands you {words})"
        out.append(f"{'You' if mine else name}: {words}")
    return out[-VISIT_LINES:]


def timeline(state, partner: str, since: float, now: float) -> list[str]:
    """What the agent has said and heard in person since it arrived, with `partner` and with others, in one timeline (oldest first),
    each line with its time and who said it to whom: a talk that shows only its partner's lines knows nothing of what another one here
    has just said (found 2026-12-13). The partner's lines and the latest of the others' are counted apart, so a busy talk elsewhere
    crowds none of this one's out."""
    with_partner, with_others = [], []
    for e in reversed(state.events_of(("companion", "inbox", "say", "gave", "gift", "put_down", "saw_put_down", "named", "named_by"), limit=400)):
        if e["ts"] < since or not (said := _said(e)):
            continue
        if said[0] == partner:
            with_partner.append((e["ts"], e["id"], said))
        elif now - e["ts"] <= OTHERS_SECONDS:
            with_others.append((e["ts"], e["id"], said))
    today, out = time.localtime(now)[:3], []
    for ts, _, (name, mine, words, handed) in sorted(with_partner[-VISIT_LINES:] + with_others[-OTHER_LINES:]):
        if handed:
            words = f"(hand over {words})" if mine else f"(hands you {words})"
        elif name != partner:
            words = clip(words, OTHER_CLIP)
        at = time.localtime(ts)
        stamp = time.strftime("%-I:%M %p" if at[:3] == today else "%A %-I:%M %p", at).replace("AM", "am").replace("PM", "pm")
        out.append(f"{stamp} {f'You to {name}' if mine else f'{name} to you'}: {words}")
    return out


def thread_lines(state, sender: str, now: float, skip_ids=()) -> list[str]:
    """A chat with a visitor so far (oldest first): what they wrote, what the agent answered, and the postcards the agent sent on the channel they write on.
    Messages in `skip_ids` (shown as the inbox) are left out."""
    events = [e for e in reversed(state.events(400)) if now - e["ts"] <= THREAD_DAYS * 86400]
    theirs = [e["data"] for e in events if e["kind"] == "inbox" and e["data"].get("sender") == sender
              and not e["data"].get("gift") and not e["data"].get("letter")]
    ids = {d.get("id") for d in theirs}
    channels = {d.get("source") or "web" for d in theirs}
    out = []
    for e in events:
        d = e["data"]
        if e["kind"] == "inbox" and d.get("sender") == sender and not d.get("gift") and not d.get("letter"):
            if d.get("id") not in skip_ids:
                out.append(f"{sender}: {d['text']}")
        elif e["kind"] == "say" and not d.get("to_name") and set(d.get("to") or []) & ids:
            out.append(f"You: {d['text']}")
        elif e["kind"] == "outreach" and d.get("what") == "postcard" and d.get("delivered") and d.get("channel") in channels:
            out.append(f"You (a postcard you sent): {d['text']}")
    return out[-THREAD_LINES:]
