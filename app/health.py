"""What /healthz reports (README "Health"): that the process is up (`ok`, always true when it answers) and whether the world is still
thinking: each agent's last tick, when its next one is due by its pacing and whatever holds its heartbeat back (asleep, resting, busy,
waiting, in a talk), and `status`, "overdue" once a tick is later than that by more than the grace (TICK_OVERDUE_SECONDS). A late tick
never makes the endpoint fail: a restart would not make the agent think, so the container's healthcheck stays green and a monitor that
reads the body is the one to tell."""
import logging
from datetime import datetime, timezone

log = logging.getLogger(__name__)


def _iso(ts: float | None) -> str | None:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat(timespec="seconds") if ts else None


def agent_report(agent, now: float, grace: float) -> dict:
    due, why = agent.next_due()
    late = due is not None and now > due + grace
    return {"key": agent.identity.key, "status": "overdue" if late else "ok", "last_tick_at": _iso(agent.last_tick_done),
            "next_tick_due": _iso(due), "waiting_for": why}


def report(world, now: float, grace: float) -> dict:
    agents = [agent_report(a, now, grace) for a in world.agents]
    last = max(a.last_tick_done for a in world.agents)
    return {"ok": True, "status": "overdue" if any(a["status"] == "overdue" for a in agents) else "ok",
            "last_tick_at": _iso(last), "last_tick_age": round(now - last) if last else None, "agents": agents}


def safe_report(world, now: float, grace: float) -> dict:
    """The report; "starting" while the world is still being built (expected, so not logged); or, if it can't be made (its file
    unreadable), "unknown". Still up, still a 200 either way."""
    if world is None:
        return {"ok": True, "status": "starting"}
    try:
        return report(world, now, grace)
    except Exception:
        log.exception("health report failed")
        return {"ok": True, "status": "unknown"}


def public(r: dict) -> dict:
    """The public view's: the world's status and last tick, not each agent's."""
    return {k: v for k, v in r.items() if k != "agents"}
