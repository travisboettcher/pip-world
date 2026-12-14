"""Doing things together (docs/DESIGN-together.md, "Joint plans"): a plan a module publishes may have *parties*, and the engine carries
work between them. The engine knows the roles (plan, party, owner) and no feature: what a joint plan is, what a contribution does to it
and whether two must be side by side are the module's.

- A published plan may name parties (`with`: agent keys the owner has met, PARTIES_MAX at most), be `open` (anyone the owner has
  met) and carry a `brief` (what a party may know: the module chooses what leaves the owner's side).
- The `joint` read: in a party's call, the plans of the same module that others published naming this agent. Only the published line
  and the ledger cross; no one's store, notes or calendar does.
- A `request` with `to` reaches the same module's instance of another agent, between the parties of a plan.
- A `session` with someone: a party joins the owner of a plan they are both at. Both are busy; it ends for both when either stops; its
  end is heard once, in the owner's instance.
- The ledger: who contributed what to whose plan (`plan_contributions`, the world's).
"""
import time

from . import others
from . import places
from . import world_pack

PARTIES_MAX, BRIEF_MAX = 4, 400
JOINT_REQUESTS_PER_DAY = 24          # what one agent's instance may ask of another's, a pair a day
DONE_SHOWN = 10                      # the ledger's latest lines a party is shown
WHAT_MAX, MINUTES_MAX = 80, 1440


def parties(raw, known) -> list[str]:
    """The parties a plan may name: keys among `known` (the agents its owner has met), once each, PARTIES_MAX at most."""
    out = []
    for key in raw if isinstance(raw, list) else []:
        if isinstance(key, str) and key in known and key not in out:
            out.append(key)
    return out[:PARTIES_MAX]


def met_keys(state) -> set[str]:
    """The agents the owner of `state` has met, by key."""
    return {a.identity.key for a in others.everyone() if others.met(state, a)}


def agent(key):
    """Another agent of this world by its key, or None (never the one acting)."""
    return next((a for a in others.others() if a.identity.key == key), None)


def name_of(key: str) -> str:
    return next((a.identity.name for a in others.everyone() if a.identity.key == key), key)


def plan_of(owner_state, module: str, plan_id) -> dict | None:
    """A plan the owner of `owner_state` publishes from `module`, by its id."""
    from . import modules
    return next((p for p in modules.plans(owner_state) if p["module"] == module and p["id"] == plan_id), None)


def party(owner_state, plan: dict, key: str) -> bool:
    """Is the agent `key` a party to this plan of the owner's: named on it, or met by the owner if it is open?"""
    return key in plan["with"] or (plan["open"] and key in met_keys(owner_state))


def shared(state, other, module: str, plan_id) -> bool:
    """Are the agent acting and `other` together on a plan of `module`: the other's that takes this agent, or this agent's that takes
    the other?"""
    me = world_pack.active().agent.key
    theirs, mine = plan_of(other.state, module, plan_id), plan_of(state, module, plan_id)
    return bool(theirs and party(other.state, theirs, me)) or bool(mine and party(state, mine, other.identity.key))


def together(state, other) -> bool:
    here = places.present_at(state)
    return bool(here) and places.present_at(other.state) == here


def read(state, module: str) -> list[dict]:
    """The `joint` read: the plans of `module` that other agents publish and that take the agent acting, each as its published line,
    whether the two are at the same place now, and what the ledger says was done."""
    from . import modules
    me, out = world_pack.active().agent.key, []
    for a in others.others():
        for p in modules.plans(a.state):
            if p["module"] != module or not party(a.state, p, me):
                continue
            out.append({"owner": a.identity.key, "owner_name": a.identity.name, "plan": p["id"], "name": p["name"], "status": p["status"],
                        "progress": p["progress"], "about": p["about"], "brief": p["brief"], "together": together(state, a),
                        "done": [{k: r[k] for k in ("who", "what", "minutes", "ts")}
                                 for r in ledger(state, a.identity.key, module, p["id"])[-DONE_SHOWN:]]})
    return out


def ledger(state, owner: str, module: str, plan_id) -> list[dict]:
    """What was contributed to a plan, oldest first."""
    return state.contributions(owner, module, str(plan_id))


def lines(state, now: float | None = None) -> list[str]:
    """What the agent is shown of the plans of others it is part of (every live module's that reads them): whose, what a party may
    know, whether the owner is here, and the latest of who did what."""
    from . import memory, modules
    now, me, out = now or time.time(), world_pack.active().agent.key, []
    for m in state.modules("live"):
        if "joint" not in m["manifest"]["reads"]:
            continue
        for j in read(state, m["name"]):
            done = ", ".join(f"{'you' if d['who'] == me else name_of(d['who'])} {d['what']} ({memory.ago(d['ts'], now)})" for d in j["done"][-3:])
            out.append(f"- {j['owner_name']}'s {j['name']}" + (f" ({j['progress']}% done)" if j["progress"] is not None else "")
                       + (f": {j['brief']}" if j["brief"] else "") + (f"; {j['owner_name']} is here" if j["together"] else "")
                       + (f"; so far: {done}" if done else ""))
    return ["Plans of others you're part of:"] + out if out else []


# --- named on a plan: heard as words, when together -----------------------------------------------------------------------------
def _named(facts) -> dict:
    """{plan id: (name, the keys it names)} of what a module publishes (unchecked: only for telling what is new)."""
    plans = facts.get("plans") if isinstance(facts, dict) else None
    return {p.get("id"): (str(p.get("name") or ""), [k for k in p.get("with") or [] if isinstance(k, str)] if isinstance(p.get("with"), list) else [])
            for p in plans if isinstance(p, dict) and isinstance(p.get("id"), (str, int))} if isinstance(plans, list) else {}


def tell_named(state, old_facts, new_facts) -> int:
    """A module's plans just published: anyone newly named on one, who the owner has met and is with now, hears it as words (as a
    hand-over is seen in a talk). No one's calendar or notes is written. How many were told."""
    before, me, known, told = _named(old_facts), world_pack.active().agent.name, None, 0
    for pid, (name, keys) in _named(new_facts).items():
        for key in keys:
            if key in before.get(pid, ("", []))[1]:
                continue
            known = met_keys(state) if known is None else known
            other = agent(key)
            if other is None or key not in known or not together(state, other):
                continue
            state.log("named", to_name=other.identity.name, text=name)
            with other.acting():
                other.state.log("named_by", sender=me, text=name)
            told += 1
    return told


def made_together(state, name: str, keys: list[str]) -> None:
    """A thing was made with these parties: the maker and each of them remember it (a first, the first time)."""
    if not keys:
        return
    me = world_pack.active().agent.name
    state.log("made_together", name=name, **{"with": [name_of(k) for k in keys]}, maker="")
    for k in keys:
        if other := agent(k):
            with other.acting():
                other.state.log("made_together", name=name, **{"with": [me]}, maker=me)


# --- requests between instances -------------------------------------------------------------------------------------------------
def _day(now: float) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(now))


def asked(state, key: str, now: float) -> int:
    """How many times this agent's modules have asked `key`'s today."""
    day, _, n = (state.meta(f"joint_asked:{key}") or "").partition(":")
    return int(n) if day == _day(now) else 0


def ask(state, other, module: str, what: str, args: dict, plan_id, now: float) -> None:
    """Hand a request to the same module's instance of `other` (heard on its next step as `on_request`, with `from_agent`)."""
    from . import modules
    me = world_pack.active().agent.key
    state.set_meta(**{f"joint_asked:{other.identity.key}": f"{_day(now)}:{asked(state, other.identity.key, now) + 1}"})
    with other.acting():
        target = modules.live_named(other.state, module)
        if target:
            other.state.update_module(target["id"], requests=(target.get("requests") or [])[-9:] + [
                {"what": what, "args": args, "from": module, "from_agent": me, "plan": plan_id, "ts": now}])


# --- a session with someone ---------------------------------------------------------------------------------------------------------
def why_not(state, module: str, key, plan_id) -> tuple[object, str]:
    """(the owner, "") if the agent acting may start a session with `key` on that plan of theirs now, else (None, why not)."""
    from . import sleep
    me, other = world_pack.active().agent, agent(key)
    if other is None:
        return None, f"there is no one called {key!r} here"
    plan, name = plan_of(other.state, module, plan_id), other.identity.name
    if not plan or not party(other.state, plan, me.key):
        return None, f"{me.name} isn't part of plan {plan_id} of {name}'s"
    if not together(state, other):
        return None, f"{name} isn't here"
    if sleep.asleep(other.state):
        return None, f"{name} is asleep"
    if other.state.session():
        return None, f"{name} is busy with something else"
    return other, ""


def start(state, module: str, val: dict, now: float) -> None:
    """Both are busy: the owner with the module's session (its end is heard in the owner's instance), the one who joined with its
    mirror."""
    me, owner = world_pack.active().agent.key, agent(val["with"])
    ends = now + val["minutes"] * 60
    owner.state.start_session(0, int(val["working"]), val["minutes"], ends, kind="module", target=module, expect=val["label"],
                              about=val["about"], party=me, plan=str(val["plan"]))
    state.start_session(0, int(val["working"]), val["minutes"], ends, kind="joint", target=owner.identity.key, expect=val["label"],
                        about=val["about"])


def finished(state, sess: dict) -> None:
    """The mirror of a session with someone is over, for the one who joined: said, and the agent is woken to it."""
    state.end_session()
    state.log("joint_ended", **{"with": name_of(sess["target"])}, text=sess["expect"])
    me = world_pack.active().agent.key
    for a in others.everyone():
        if a.identity.key == me:
            a.request_wake()


async def step(state, settings, runner, now: float | None = None) -> bool:
    """Keep a session with someone the same for both: if the other is no longer at it (they rested, set off, were called away), it is
    over for this agent too. The owner's module hears it (cut short); the one who joined is simply free. True if it ended here."""
    from . import modules
    now, sess, me = now or time.time(), state.session(), world_pack.active().agent.key
    if not sess:
        return False
    if sess["kind"] == "module" and sess["party"]:
        other = agent(sess["party"])
        theirs = other.state.session() if other else None
        if theirs and theirs["kind"] == "joint" and theirs["target"] == me:
            return False
        if sess["ends_at"] <= now:                            # its time is up anyway: it ends as any session does
            return False
        await modules.end_session(state, settings, runner, interrupted=True, now=now)
        return True
    if sess["kind"] == "joint":
        owner = agent(sess["target"])
        theirs = owner.state.session() if owner else None
        if theirs and theirs["kind"] == "module" and theirs["party"] == me:
            return False
        finished(state, sess)
        return True
    return False
