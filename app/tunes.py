"""Tunes (docs/DESIGN-art.md, "Tunes"): a third thing an agent can make, beside a picture and a piece of writing. A tune is a line of
notes in a plain notation the engine checks and tidies: a note is a letter A to G, perhaps # or b, and an octave 2 to 6 ("C4", "F#4",
"Bb3"); ":n" after it is how many beats it lasts (a quarter to 8; one if left out); "-" is a rest; "|" may mark a bar and means
nothing. Whatever plays it (the dashboard) is handed frequencies and beats: the notation is read in one place, here.
"""
import re

LEAST, MOST = 2, 96                       # notes in a tune (rests aside), and notes and rests together
BEATS = (0.25, 8.0)
FORM = "C4 D4:2 E4 - G4:0.5"
NOTE = re.compile(r"^(?:([A-Ga-g])([#b]?)([2-6])|(-))(?::(\d+(?:\.\d+)?))?$")
SEMITONE = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def _beats(raw: str | None) -> float | None:
    b = float(raw) if raw else 1.0
    return b if BEATS[0] <= b <= BEATS[1] else None


def clean(raw) -> tuple[str, str]:
    """A tune as written, tidied into one form ("C4 D4:2 - F#4:0.5"), or ("", why it isn't one)."""
    how = f" (write notes like {FORM}: a letter, an octave 2 to 6, :beats if not one, - for a rest)"
    out, sounded = [], 0
    for tok in str(raw or "").replace("|", " ").split():
        m = NOTE.match(tok)
        beats = _beats(m.group(5)) if m else None
        if beats is None:
            return "", f"{tok!r} isn't a note" + how
        name = "-" if m.group(4) else m.group(1).upper() + m.group(2) + m.group(3)
        sounded += name != "-"
        out.append(name + ("" if beats == 1 else f":{beats:g}"))
    if sounded < LEAST:
        return "", f"a tune is at least {LEAST} notes" + how
    if len(out) > MOST:
        return "", f"a tune is at most {MOST} notes and rests" + how
    return " ".join(out), ""


def notes(tune: str) -> list[dict]:
    """A tidied tune as what to play: [{hz (None for a rest), beats}], A4 at 440."""
    out = []
    for tok in tune.split():
        m = NOTE.match(tok)
        if not m:
            continue
        hz = None
        if not m.group(4):
            semis = SEMITONE[m.group(1).upper()] + {"#": 1, "b": -1, "": 0}[m.group(2)] + 12 * (int(m.group(3)) - 4) - 9
            hz = round(440.0 * 2 ** (semis / 12), 2)
        out.append({"hz": hz, "beats": float(m.group(5) or 1)})
    return out


def beats(tune: str) -> float:
    return sum(n["beats"] for n in notes(tune))
