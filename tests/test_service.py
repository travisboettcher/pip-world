"""Gate 2 (docs/AUDIT-test-lattice.md): the built image, running as it ships. Every unit test can pass while the container doesn't work:
the public page was broken for twelve days (2026-11-22 to 12-04) while every endpoint answered 200. These run against a live stack, the
engine and its pip-runner sandbox from the image with the fake model (ci/compose.yml; CI's `service` job):

    PIPCI_IMAGE=pip-world:ci docker compose -p pipci -f ci/compose.yml up --wait
    PIPCI_URL=http://127.0.0.1:18765 pytest -q -m service

PIPCI_URL is the engine's address; a request whose Host is PIPCI_PUBLIC_HOST (one of the stack's PUBLIC_HOSTS) is a public visitor's.
Without PIPCI_URL they are skipped, so the default run needs no stack."""
import os
import time

import httpx
import pytest

BASE = os.environ.get("PIPCI_URL", "").rstrip("/")
PUBLIC_HOST = os.environ.get("PIPCI_PUBLIC_HOST", "public.pipci.test")
WAIT = float(os.environ.get("PIPCI_WAIT_SECONDS", "90"))          # the stack ticks every 2 s and steps the world every 2 s

pytestmark = [pytest.mark.service, pytest.mark.skipif(not BASE, reason="no live stack (set PIPCI_URL; see ci/compose.yml)")]


@pytest.fixture(scope="module")
def owner():
    with httpx.Client(base_url=BASE, timeout=10) as c:
        yield c


@pytest.fixture(scope="module")
def public():
    with httpx.Client(base_url=BASE, timeout=10, headers={"Host": PUBLIC_HOST}) as c:
        yield c


def eventually(check, what: str):
    """check()'s first truthy answer within WAIT seconds; fails naming `what` and the last answer otherwise."""
    deadline, got = time.monotonic() + WAIT, None
    while time.monotonic() < deadline:
        got = check()
        if got:
            return got
        time.sleep(0.5)
    pytest.fail(f"{what}: not within {WAIT:.0f} s (last: {got!r})")


def test_the_engine_is_up_and_says_who_it_is(owner):
    r = owner.get("/healthz")
    assert r.status_code == 200 and r.json()["ok"] is True and r.json()["status"] in ("ok", "starting")
    mode = owner.get("/mode").json()
    assert mode["public"] is False and mode["version"]


def test_a_tick_of_the_fake_model_lands(owner):
    """The agent's loop runs in the container: a tick is logged with the fake model's answer, and /healthz reports it."""
    tick = eventually(lambda: next((e for e in owner.get("/events", params={"limit": 50}).json() if e["kind"] == "tick"), None),
                      "a tick in /events")
    assert tick["data"]["text"] == "..."                                    # the fake model's reply
    health = eventually(lambda: (h := owner.get("/healthz").json()).get("last_tick_at") and h, "a last tick in /healthz")
    assert health["status"] == "ok" and health["last_tick_age"] is not None and health["agents"]
    state = owner.get("/state").json()
    assert state["backend"] == "fake" and state["ticks"] >= 1


def test_a_shipped_module_runs_through_the_runner_socket(owner):
    """The stack sets MODULE_RUNNER to pip-runner's socket, so every hook runs in that container (no network, read-only, unprivileged),
    and one it can't reach fails the call. The garden, a module the engine ships, is installed at start: its on_install runs in the
    sandbox and publishes the world's plots, which the page reads from /published."""
    def garden():
        return next((m for m in owner.get("/modules").json() if m["name"] == "garden" and m["status"] == "live"), None)
    m = eventually(garden, "the garden module live")
    calls = eventually(lambda: [c for c in owner.get(f"/modules/{m['id']}").json()["calls"] if c["hook"] == "on_install"],
                       "the garden's on_install call")
    assert all(c["ok"] for c in calls) and all(c["ms"] > 0 for c in calls), calls      # ran (a real process: it took time), and cleanly
    plots = eventually(lambda: owner.get("/published").json().get("garden", {}).get("plots"), "the garden's published plots")
    assert [p["plot"] for p in plots] == list(range(1, len(plots) + 1))                 # its beds, numbered
    errors = [e for e in owner.get("/events", params={"limit": 500}).json() if e["kind"] == "error"]
    assert not [e for e in errors if "runner" in str(e["data"])], errors


def test_the_public_host_serves_what_the_page_needs(public):
    """The page starts from /state (who the agent is, its stats: the twelve-day outage was these missing), and none of the owner's."""
    assert public.get("/mode").json()["public"] is True
    state = public.get("/state")
    assert state.status_code == 200 and state.headers["cache-control"].startswith("public")
    body = state.json()
    assert {"agent", "identity", "stats", "item_kinds", "ticks", "coins"} <= set(body)
    assert body["identity"]["name"] and body["identity"]["key"] and body["stats"] and all("name" in s for s in body["stats"])
    assert not {"backend", "model", "tools", "usage", "pending_inbox", "pacing"} & set(body)
    for path in ("/ui/", "/healthz", "/events", "/world/map", "/modules"):
        assert public.get(path).status_code == 200, path
    assert "agents" not in public.get("/healthz").json()


@pytest.mark.parametrize("method,path,body", [
    ("POST", "/inbox", {"text": "a note from the service test", "sender": "Probe"}),
    ("POST", "/items", {"name": "probe stone", "sender": "Probe"}),
    ("POST", "/tick", None),
    ("POST", "/reflect", None),
    ("POST", "/modules/1/disable", None),
    ("PATCH", "/places/home", {"label": "probed"}),
    ("DELETE", "/places/home", None),
])
def test_the_public_host_refuses_writes(public, owner, method, path, body):
    r = public.request(method, path, json=body)
    assert r.status_code == 404, (method, path, r.status_code)
    shown = str(owner.get("/events", params={"limit": 200}).json()) + str(owner.get("/items").json())
    assert "service test" not in shown and "probe stone" not in shown                     # and nothing happened
    assert owner.get("/modules/1").json()["status"] == "live"


def test_the_owner_host_still_takes_writes(owner):
    """The refusals above are the public view's, not a stack that refuses everything."""
    r = owner.post("/inbox", json={"text": "hello from the stack's owner", "sender": "Owner"})
    assert r.status_code == 200 and r.json()["queued"] is True
