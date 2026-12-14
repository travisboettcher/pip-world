"""Slash commands: information straight from the engine, not a reply from the agent.

A message to the agent over a channel that starts with `/word` is answered here from state: no LLM call, nothing in the agent's
inbox, no wake. They mirror `pipchat` (status, items, notes...). Everything is read-only. A live module that shows a standing (the
garden's plots, crafting's projects) is a command too, by its name: `/garden` shows what it shows the agent.
"""
import re
from datetime import datetime
import time

from . import emotions as emo
from . import sleep as sleepmod
from . import stakes
from .state import SECTIONS
from . import world_pack
from . import stats as stats_mod

COMMAND = re.compile(r"^/([a-z][a-z0-9-]*)(?:\s+(.*))?$", re.I | re.S)
OPEN_SECTIONS = ("todo", "wishlist", "ambitions")
NAMES = ("help", "status", "items", "creations", "notes", "emotions", "usage")
HELP = {"help": "this list", "status": "what {name} is doing and how {they} {are}", "items": "what {name} owns",
        "creations": "what {name} has made",
        "notes": "open to-dos, wishes and ambitions (or /notes diary|learned|todo|wishlist|ambitions)",
        "emotions": "{possessive} emotion state", "usage": "today's token use against the budget"}


def answer(state, settings, text: str, now: float | None = None) -> str | None:
    """The reply to a slash command, or None when `text` isn't one."""
    m = COMMAND.match(str(text or "").strip())
    if not m:
        return None
    name, arg = m.group(1).lower(), (m.group(2) or "").strip()
    handler = _HANDLERS.get(name)
    if handler:
        return handler(state, settings, arg, now or time.time())
    shown = next((s for s in _standing(state, now) if s["module"] == name), None)
    if shown:
        return f"{shown['title']}\n" + ("\n".join(shown["lines"]) or "Nothing to show right now.")
    return f"I don't know /{name}. Try /help."


def _standing(state, now: float | None = None) -> list[dict]:
    """What live modules show the agent, each a command by its module's name (never one of the engine's own)."""
    from . import modules
    return [s for s in modules.standing(state, now) if s["module"] not in _HANDLERS]


def _help(state, settings, arg, now):
    a = world_pack.active().agent
    words = {"name": a.name, "possessive": a.possessive, "they": a.they, "are": "are" if a.pronoun == "they" else "is"}
    return (f"Commands (answered by the engine, not by {a.name}):\n" + "\n".join(f"/{n}: {HELP[n].format(**words)}" for n in NAMES)
            + "".join(f"\n/{s['module']}: {s['title'].lower()}" for s in _standing(state)))


def _status(state, settings, arg, now):
    a = state.agent()
    doing = a["activity"] + (f": {a['description']}" if a["description"] else "")
    lines = [f"{world_pack.active().agent.name} is {doing}",
             f"Mood {a['mood']}; " + ", ".join(f"{d.get('label', n)} {round(a[n] * 100)}%" for n, d in stats_mod.declared(settings).items() if n in a)
             + f"; at the {a['location']}."]
    c = stakes.condition(state)
    if c:
        lines.append(f"Knocked out ({c['label']} ran out) until {datetime.fromtimestamp(c['until']).strftime('%-I:%M %p')}."
                     if c["outcome"] == "knocked_out" else f"Too weak to do much ({c['label']} ran out) until it recovers.")
    lines.append(f"Day {sleepmod.day_number(state, now)}" + (f", {sleepmod.period(settings, now)}" if settings.sleep else "") + ".")
    from . import modules
    lines += modules.status_lines(state)                      # what live modules show the agent (its garden, say)
    return "Status\n" + "\n".join(lines)


def _items(state, settings, arg, now):
    items = state.items()
    if not items:
        return f"Items\n{world_pack.active().agent.name} has nothing."
    return "Items\n" + "\n".join(f"{i['name']} x{i['qty']} ({i['kind']})" for i in items)


def _creations(state, settings, arg, now):
    made = state.creations()
    if not made:
        return "Creations\nNothing made yet."
    return "Creations\n" + "\n".join(f"{c['name']} ({c['quality']}): {c['description']}" for c in made)


def _notes(state, settings, arg, now):
    wanted = arg.lower()
    if wanted and wanted not in SECTIONS:
        return f"No section {wanted!r}. Options: {', '.join(SECTIONS)}."
    out = []
    for sec in ([wanted] if wanted else OPEN_SECTIONS):
        rows = state.memories(sec, status="open", limit=10)
        out.append(f"{sec.capitalize()}:\n" + ("\n".join(f"#{r['id']} {r['text']}" for r in rows) if rows else "(none)"))
    return "Notes\n" + "\n".join(out)


def _emotions(state, settings, arg, now):
    snap = emo.snapshot(state, now)
    tail = f"; it feels like {snap['blend']}" if snap["blend"] else ""
    return ("Emotions\n" + ", ".join(f"{e['name']} {e['value']}" for e in snap["emotions"])
            + f"\nOverall: {snap['valence_word']}, {snap['arousal_word']}{tail}.")


def _usage(state, settings, arg, now):
    u = state.usage_today()
    large, n = u["large"], u["large"]["calls"]
    calls = f"{n} call{'s' if n != 1 else ''}"
    if u["budget_usd"] is not None:                       # a budget in money (docs/DESIGN-model-tiers.md)
        pct = round(100 * u["cost_usd"] / u["budget_usd"])
        out = f"Usage\n${u['cost_usd']:.2f} of ${u['budget_usd']:.2f} today ({pct}%). {u['total_tokens']:,} tokens, calls: {u['calls']}."
        return out + (f"\nOf those, {large['total_tokens']:,} were the larger model's ({calls}): ${large['cost_usd']:.2f}." if n else "")
    pct = round(100 * u["spent"] / u["budget"]) if u["budget"] else 0
    out = f"Usage\n{u['total_tokens']:,} of {u['budget']:,} tokens today ({pct}%). Calls: {u['calls']}."
    return out + (f"\nOf those, {large['total_tokens']:,} were the larger model's ({calls}); each counts {settings.llm_large_weight:g} "
                  "against the budget." if n else "")


_HANDLERS = {"help": _help, "status": _status, "items": _items,
             "creations": _creations, "notes": _notes, "emotions": _emotions, "usage": _usage}
