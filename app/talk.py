"""The conversation scene (docs/DESIGN-conversation.md, part 2).

Between two agents (docs/DESIGN-multi-agent.md, "Talk between agents"), the scene is started by the listener's turn and goes on as a task of
its own: each speaks in turn from the same small prompt, its own (its persona, its notes on the other, the talk so far), each line is
heard at once, and each takes as long as it takes to say, with a pause after it.

When someone the agent is with in person (whoever is where it is: someone at home, a villager at the village) has spoken this visit, the talk runs as its own short scene instead of
through Pip's world turn: The agent's turns get a small prompt (who it is with, why it came, what it has with it, the date, and the talk so far) and only
`say` and `feel`; the other side answers at once; it goes on until either says goodbye, the agent falls silent, or SCENE_TURNS of the agent's lines. Then the agent's
world turn picks up with the whole talk in view.
"""
import asyncio
import json
import re
import time

from . import calendar
from . import conversation as conv
from . import places
from .llm.base import ToolSpec
from .state import State
from .text import clip

SCENE_TURNS = 6
SPOKEN_WORDS_PER_SECOND = 2.5 # a talk between two agents takes time, not a number of lines (the owner, 2026-11-21): each line as long
LINE_PAUSE_SECONDS = 20       # as it takes to say, and a pause after it, so how long they stay together is what limits it
STRETCH_MINUTES = 20          # of talk, then each has a world turn (to act on what was said); words left pick the talk up again
AGENT_QUIET_MINUTES = 30      # after one, their words to each other are heard but don't wake the other (the next turn picks the talk up)
LOCK_WAIT = 30.0              # seconds to wait for the other to finish a turn of its own
TODOS_SHOWN = 3
CARRIED_SHOWN = 8
SCENE_MOST = 5                # agents in one talk: more, and a line waits too long for its turn

SAY = ToolSpec("say", "Say your next line to the one you are with: one to three sentences. Set `goodbye` when this line ends the talk.",
               {"type": "object", "properties": {"text": {"type": "string"},
                                                 "goodbye": {"type": "boolean", "description": "true when this line ends the talk"},
                                                 "then": {"type": "string", "description": "with goodbye: what you are going to do now, in "
                                                          "a few words; leave it out if you just have nothing more to say"}},
                "required": ["text"]})
NEEDNT = "You needn't answer: if there's nothing to add, say nothing and the talk stays over."


def names(of) -> str:
    """Names as a sentence lists them: "Ivo", "Ivo and Wren", "Ivo, Wren and Hester"."""
    of = list(of)
    return " and ".join(([", ".join(of[:-1])] if of[:-1] else []) + of[-1:])


class Scene:
    """A talk going on between agents (DESIGN-multi-agent.md, "A talk of several"): who is in it now and where, everyone who has
    been in it, in what order they last spoke, and who was spoken to from outside a line (theirs is the next line)."""

    def __init__(self, members, place=None):
        self.members, self.ever, self.place, self.asked, self.order = list(members), list(members), place, None, []

    def key(self) -> frozenset:
        return frozenset(a.identity.key for a in self.members)

    def join(self, agent) -> None:
        self.members.append(agent)
        if agent not in self.ever:
            self.ever.append(agent)

    def leave(self, agent) -> None:
        self.members.remove(agent)

    def spoke(self, agent) -> None:
        self.order = [a for a in self.order if a is not agent] + [agent]


def named(text: str, members, speaker):
    """The member a line names first (a whole word, in any case), other than the one saying it; or None."""
    found = [(m.start(), a) for a in members if a is not speaker
             and (m := re.search(rf"\b{re.escape(a.identity.name)}\b", str(text), re.I))]
    return min(found, key=lambda f: f[0])[1] if found else None


def next_up(scene: Scene, speaker, text: str):
    """Whose line comes after `speaker`'s: the one spoken to from outside a line, else the one the line names, else whoever of
    the others has waited longest to speak (one who hasn't yet, first). Between two, that is always the other."""
    rest = [a for a in scene.members if a is not speaker]
    asked, scene.asked = scene.asked, None
    if asked in rest:
        return asked
    if who := named(text, rest, speaker):
        return who
    return min(rest, key=lambda a: scene.order.index(a) if a in scene.order else -1)


def out(state, place, speaking: bool) -> str | None:
    """Why one of several in a talk is out of it, if they are: gone from where it is held, asleep, or (when theirs is the next
    line) exhausted or out of the day's tokens."""
    from . import sleep as sleepmod, stats
    if places.present_at(state) != place:
        return "parted"
    if sleepmod.asleep(state):
        return "asleep"
    if speaking and stats.exhausted(state):
        return "too tired"
    return "budget" if speaking and state.budget_exceeded() else None


async def hold(members) -> list | None:
    """Hold every member's turn lock for a line, always in one order (two talks can't deadlock); None, holding nothing, if one of
    them is busy with a turn of their own for LOCK_WAIT seconds."""
    held = []
    for a in sorted(members, key=lambda a: a.identity.key):
        try:
            await asyncio.wait_for(a.talking.acquire(), LOCK_WAIT)
        except asyncio.TimeoutError:
            release(held)
            return None
        held.append(a)
    return held


def release(held) -> None:
    for a in reversed(held):
        a.talking.release()


def partner(state) -> dict | None:
    """Who the agent is with in person, if anyone: the first of whoever is where it is (company_at)."""
    return next(iter(places.company_at(state, places.present_at(state))), None)


def presence(state) -> str:
    """Who is where the agent is, and what each other agent there is doing: said in every talk, so one who has left (or was never
    here) isn't talked of as if they were at hand."""
    from . import others
    here = places.present_at(state)
    names = []
    for a in others.here(here):
        doing = a.state.agent()["activity"]
        names.append(a.identity.name + (f" ({doing})" if doing not in ("idle", "") else ""))
    names += [c["name"] for c in places.company_at(state, here)]
    return f"Here with you now: {', '.join(names)}. No one else is here." if names else "No one else is here."


def waiting(state) -> dict | None:
    """The one the agent should talk with now, if this visit's talk has not been had yet: the one here it spoke to last this visit, or
    else the first one here who has spoken to it."""
    company = {c["name"]: c for c in places.company_at(state, places.present_at(state))}
    visit = state.meta("arrived_at")
    if not company or not visit or state.meta("talk_done") == visit:
        return None
    since = [e for e in state.events(50) if e["ts"] >= float(visit)]
    addressed = next((e["data"]["to_name"] for e in since if e["kind"] == "say" and e["data"].get("to_name") in company), None)
    spoke = {e["data"].get("name") for e in since if e["kind"] == "companion"}
    return company[addressed] if addressed else next((c for c in company.values() if c["name"] in spoke), None)


def line_seconds(text: str) -> float:
    """How long a line of a talk between agents takes: saying it, and the pause before the next."""
    return len(text.split()) / SPOKEN_WORDS_PER_SECOND + LINE_PAUSE_SECONDS


async def wait(seconds: float) -> None:
    """The pause between two lines of a talk, while the agents are free for anything else."""
    await asyncio.sleep(seconds)


def cut_short(speaker_state, listener_state) -> str | None:
    """Why a talk between two agents can't go on to the next line, if it can't: one has left or fallen asleep, or the one to speak
    is exhausted or has spent the day's tokens."""
    from . import sleep as sleepmod, stats
    if places.present_at(speaker_state) != places.present_at(listener_state):
        return "parted"
    if sleepmod.asleep(speaker_state) or sleepmod.asleep(listener_state):
        return "asleep"
    if stats.exhausted(speaker_state):                                    # spent: the talk has worn them out (DESIGN-stamina.md)
        return "too tired"
    return "budget" if speaker_state.budget_exceeded() else None


def lately(state, other, now: float | None = None) -> bool:
    """Whether the agent acting now and another agent talked lately (as a scene): for a while, their words don't wake each other."""
    return (now or time.time()) - float(state.meta(f"talked:{other.identity.key}") or 0) < AGENT_QUIET_MINUTES * 60


def agent_waiting(state, inbox: list[dict]):
    """The agent to talk with now, as a scene: one who spoke to the agent acting now (its inbox) and is here; or None. Lately or not:
    words left after a talk pick it up again, rather than going on a line per world turn."""
    from . import others
    here = {a.identity.name: a for a in others.here(places.present_at(state))}
    return next((here[m["sender"]] for m in inbox if m.get("source") == "agent" and m.get("sender") in here), None)


def after_talk(ended: str, going: str | None) -> set[str] | None:
    """Who has a world turn after a talk between agents: None for both (it was cut off: its stretch spent, one leaving, falling asleep
    or running out); after a goodbye only the one who said it and has something to do (`going`, their name); after a silence no one."""
    if ended in ("a while", "parted", "asleep", "too tired", "budget", "busy"):
        return None
    return {going} if going == ended else set()


def then_of(say_args: dict) -> str:
    """What a `say` that ends the talk says the speaker goes off to do ("" for none, or when it is no goodbye)."""
    return str(say_args.get("then") or "").strip() if say_args.get("goodbye") is True else ""


def go_on_to(state, then: str) -> None:
    """What the agent said it goes off to do, at a goodbye, becomes what it is doing (left alone while it is working at something)."""
    if then and not state.session():
        state.update_agent(activity=clip(then, 40).lower(), description=clip(then, 200))


def part(state, other_key: str, by: str, then: str, now: float) -> None:
    """Remember a talk with another agent ending on a goodbye: when, who said it, and what they went to do."""
    state.set_meta(**{f"parted:{other_key}": json.dumps({"at": now, "by": by, "then": then})})


def parting(state, other_key: str, now: float) -> dict | None:
    """The last goodbye with another agent, while it is recent (AGENT_QUIET_MINUTES)."""
    p = json.loads(state.meta(f"parted:{other_key}") or "null")
    return p if p and now - p["at"] < AGENT_QUIET_MINUTES * 60 else None


def parting_lines(state, ch: dict, now: float) -> list[str]:
    """A talk picked up again soon after a goodbye: who said it, how long ago and why, and that there's no need to answer."""
    p = ch.get("key") and parting(state, ch["key"], now)
    if not p:
        return []
    mins = int(now - p["at"]) // 60
    ago = "just now" if mins < 1 else f"{mins} minute ago" if mins == 1 else f"{mins} minutes ago"
    who = f"{ch['name']} said goodbye to you" if p["by"] == ch["name"] else f"You said goodbye to {ch['name']}"
    why = f"with something else to do: {p['then']}" if p["then"] else "with nothing more to say"
    return [f"{who} {ago}, {why}.", NEEDNT]


def specs(tools) -> list[ToolSpec]:
    return [SAY] + [tools[n][0] for n in ("feel", "give") if n in tools]       # give: a deal struck can be kept on the spot


def system(persona: str, ch: dict, among=()) -> str:
    return (f"{persona}\n\nRight now you are face to face with {names([ch['name'], *among])}, in the middle of a conversation. Talk as yourself. "
            "Answer only by calling a tool.")


def prompt(state, ch: dict, clock: str, now: float, on_mind: list[str] = (), among=()) -> str:
    """The agent's turn in a talk: who it is with, why it came, what it has with it, and everything said this visit."""
    people = {p["name"]: p["notes"] for p in state.people()}
    about = people.get(ch["name"]) or ch.get("about") or ""
    todos = [m["text"] for m in reversed(state.memories("todo", status="open", limit=40)) if m["person"] == ch["name"] or State.related(ch["name"], m["text"])][:TODOS_SHOWN]
    carried = [f"{i['name']} x{i['qty']}" for i in state.items()][:CARRIED_SHOWN]
    said = conv.timeline(state, ch["name"], float(state.meta("arrived_at") or 0), now)
    a, parted = state.agent(), parting_lines(state, ch, now)
    return "\n".join(
        [clock, f"You are at {places.label(state.agent()['location'])}, talking with {names([ch['name'], *among])}.",
         *( [f"What you think of {ch['name']}: {about}"] if about else []),
         *( [kept] if (kept := calendar.record(state, ch["name"])) else []),
         *( ["What you meant to do about them:"] + [f"- {clip(t, 160)}" for t in todos] if todos else []),
         f"You were {a['activity']}" + (f" ({a['description']})" if a["description"] else "") + f", feeling {a['mood']}.",
         f"You have with you: {', '.join(carried) if carried else 'nothing much'}; {state.coins()} coins.", *on_mind,
         presence(state), "What you've said and heard here (oldest first):", *[f"  {l}" for l in said], *parted,
         ("Your turn: if you answer, use say." if parted else "Your turn: answer what was just said, with say.") + " Don't open with thanks or say back what you were told; ask something, or tell "
         "something of your own. When the talk has run its course, say goodbye (say with goodbye true). You may also feel something."
         + (" With several talking, name the one you mean a line for, and say nothing if a line isn't yours to answer." if among else "")])
