"""Gate 3's end-to-end critical paths (docs/AUDIT-test-lattice.md): what a person does with the running stack, in a real browser, against
both worlds as the built image runs them (tests/gate3.py says how to point them at it). Low localisation by design: a failure says a
path is broken, and the Gate 0-2 tests below it say where. So they are few, and they wait for what the page shows rather than for time.

- the owner chats with an agent and the reply appears;
- a tick of the fake model shows up live on the page;
- every tab of both worlds renders, for the owner and the public, with no console error or failed request;
- the public page shows the agent and its world, and none of the owner's controls; its writes are refused (and counted);
- /healthz reports ok."""
import uuid

import httpx
import pytest

from tests.gate3 import (WORLDS, browser, dashboard, eventually, metric, needs_stack, record_refusals,  # noqa: F401 (fixtures)
                         show_tab, tab_keys)

pytest.importorskip("playwright.sync_api")

pytestmark = [pytest.mark.e2e, needs_stack]
EACH_WORLD = pytest.mark.parametrize("world", list(WORLDS))
OWNER_CONTROLS = ("#wake", "#usage-pill", "#chat-toggle", "#chat-panel", ".owner-only")


@EACH_WORLD
def test_healthz_reports_ok_for_every_agent(world):
    owner, _ = WORLDS[world]
    health = eventually(lambda: (h := httpx.get(f"{owner}/healthz").json())["status"] == "ok" and h, f"{world}'s /healthz ok")
    assert health["ok"] is True and health["agents"] and {a["status"] for a in health["agents"]} == {"ok"}


@EACH_WORLD
def test_the_owner_chats_with_an_agent_and_the_reply_appears(dashboard, world):
    owner, _ = WORLDS[world]
    page, wrong = dashboard(owner)
    page.click("#chat-toggle")
    text = f"Hello from the end-to-end test in {world} ({uuid.uuid4().hex[:8]})."
    page.fill("#chat-input", text)
    page.press("#chat-input", "Enter")
    page.locator("#chat .msg.you", has_text=text).wait_for()
    reply = page.locator(f'#chat .msg.you:has-text("{text}") ~ .msg.agent:not(.typing)').first
    reply.wait_for(timeout=30_000)                                          # the agent's next tick reads it and answers
    assert reply.inner_text().startswith("...")                             # the fake model's words
    assert page.locator("#chat .typing").count() == 0
    sent = next(e for e in httpx.get(f"{owner}/events", params={"limit": 200}).json()
                if e["kind"] == "inbox" and e["data"].get("text") == text)
    assert any(sent["data"]["id"] in e["data"].get("to", []) for e in httpx.get(f"{owner}/events", params={"limit": 200}).json()
               if e["kind"] == "say")
    page.close()
    assert wrong == []


@EACH_WORLD
def test_a_tick_of_the_fake_model_shows_up_live_in_the_feed(dashboard, world):
    owner, _ = WORLDS[world]
    page, wrong = dashboard(owner)
    show_tab(page, "now")
    system = page.locator("#tab-now .filters .chip", has_text="System")
    if system.get_attribute("aria-pressed") != "true":
        system.click()
    ticks = page.locator("#tab-now ol.feed li:visible", has_text="tick (")
    before = ticks.count()
    eventually(lambda: ticks.count() > before, "a new tick in the feed", wait=30)
    assert ": ..." in ticks.first.inner_text()                              # the newest, with the fake model's answer
    page.close()
    assert wrong == []


@EACH_WORLD
@pytest.mark.parametrize("who", ["owner", "public"])
def test_every_tab_renders_without_an_error(dashboard, world, who):
    owner, public = WORLDS[world]
    page, wrong = dashboard(owner if who == "owner" else public)
    keys = tab_keys(page)
    assert len(keys) >= 3, keys
    for key in keys:
        show_tab(page, key)
        assert page.locator(f"#tab-{key} .card:visible").count() >= 1, key
    page.wait_for_timeout(500)
    page.close()
    assert wrong == [], f"{world}, {who}: {wrong}"


@EACH_WORLD
def test_the_public_page_shows_the_agent_and_its_world_and_no_owner_controls(dashboard, world):
    owner, public = WORLDS[world]
    name = httpx.get(f"{owner}/state").json()["identity"]["name"]
    page, wrong = dashboard(public)
    assert page.locator("#name").inner_text() == name
    assert tab_keys(page)[0] == "world"                                     # a visitor lands on the world
    page.locator("#tab-world").get_by_role("button", name="Map", exact=True).click()
    page.wait_for_selector("#tab-world .map canvas[role=img][aria-label]", timeout=15_000)                  # the world's map, drawn
    for control in OWNER_CONTROLS:
        assert page.locator(control).evaluate_all("(els) => els.filter((e) => e.checkVisibility()).length") == 0, control
    page.close()
    assert wrong == []


@EACH_WORLD
def test_the_public_host_refuses_writes_and_counts_each_refusal(world):
    owner, public = WORLDS[world]
    writes = [("POST", "/inbox", {"text": "from a visitor", "sender": "Visitor"}), ("POST", "/tick", None),
              ("DELETE", "/places/home", None), ("GET", "/metrics", None)]
    before = metric(httpx.get(f"{owner}/metrics").text, "world_public_refusals_total", reason="not_allowed")
    for method, path, body in writes:
        assert httpx.request(method, f"{public}{path}", json=body).status_code == 404, (method, path)
    record_refusals(world, len(writes))
    after = metric(httpx.get(f"{owner}/metrics").text, "world_public_refusals_total", reason="not_allowed")
    assert after - before == len(writes)
