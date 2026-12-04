"""The page renders, in a real browser (2026-12-04): the public page hadn't loaded for twelve days. Since Pip's world moved to the
engine's dashboard (2026-11-22) the page read who the agent is (`identity`) and its stats from /state as it started, and the public
/state left them out: every status code was 200, the page itself threw. Nothing but loading it in a browser would have caught it.

Each world's page, as a public visitor (by a host in PUBLIC_HOSTS) and as the owner, loads every tab without a console error, an
uncaught exception or a failed request. Runs where Playwright and Chromium are installed (CI's `browser` job); skipped elsewhere."""
import os
import socket
import threading
import time

import pytest

sync_api = pytest.importorskip("playwright.sync_api")

from app import world_pack as W  # noqa: E402
from app.config import Settings  # noqa: E402
from app.llm.fake import FakeBackend  # noqa: E402

pytestmark = pytest.mark.browser
PUBLIC_HOST = "pip.local"


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def served(tmp_path):
    """A world's app on a port of its own (the fake model; no turns run), for a pack: its base URLs, public and private."""
    import uvicorn
    from app.main import create_app
    servers = []

    def serve(pack=None):
        os.makedirs(tmp_path / "data", exist_ok=True)
        s = Settings(world_pack=str(pack) if pack else None, db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x",
                     pacing="manual", public_hosts=[PUBLIC_HOST])
        port = free_port()
        server = uvicorn.Server(uvicorn.Config(create_app(s, FakeBackend()), host="127.0.0.1", port=port, log_level="warning"))
        threading.Thread(target=server.run, daemon=True).start()
        for _ in range(200):
            if server.started:
                break
            time.sleep(0.05)
        servers.append(server)
        return f"http://{PUBLIC_HOST}:{port}", f"http://127.0.0.1:{port}"
    yield serve
    for server in servers:
        server.should_exit = True
    time.sleep(0.3)
    W.set_active(W.load(Settings()))


@pytest.fixture(scope="module")
def browser():
    with sync_api.sync_playwright() as p:
        try:
            b = p.chromium.launch(args=[f"--host-resolver-rules=MAP {PUBLIC_HOST} 127.0.0.1"])
        except Exception as e:                                               # no Chromium (or its libraries) here
            pytest.skip(f"no browser to render with: {str(e).splitlines()[0]}")
        yield b
        b.close()


def problems_loading(browser, url: str) -> tuple[list[str], list[str]]:
    """Load the dashboard and visit every tab: (what went wrong, the tabs it saw)."""
    page = browser.new_page(viewport={"width": 1280, "height": 900})
    wrong: list[str] = []
    page.on("console", lambda m: wrong.append(f"console: {m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: wrong.append(f"page error: {e}"))
    page.on("response", lambda r: wrong.append(f"HTTP {r.status} {r.url}") if r.status >= 400 else None)
    page.goto(f"{url}/ui/", wait_until="networkidle")
    page.wait_for_selector("#now b", timeout=10_000)                           # the header: what the agent is doing
    tabs = page.locator("#tabbar [role=tab]")
    names = [tabs.nth(i).inner_text() for i in range(tabs.count())]
    for i in range(tabs.count()):
        tabs.nth(i).click()
        page.wait_for_load_state("networkidle")
    page.wait_for_timeout(500)
    page.close()
    return wrong, names


@pytest.mark.parametrize("pack", [None, W.DEFAULT.parent / "ashfall"], ids=["pips-world", "ashfall"])
def test_the_page_renders_publicly_and_privately_with_every_tab(served, browser, pack):
    public, private = served(pack)
    for who, url in (("a public visitor", public), ("the owner", private)):
        wrong, tabs = problems_loading(browser, url)
        assert wrong == [], f"{who}: {wrong}"
        assert len(tabs) >= 3, f"{who} saw only the tabs {tabs}"
