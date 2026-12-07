"""The running Gate 3 stack (docs/AUDIT-test-lattice.md), as its tests reach it: both worlds from the built image (ci/compose.yml with
ci/compose.gate3.yml), each by its owner's address and by a host in its PUBLIC_HOSTS. ci/gate3-tests.sh runs them in the Playwright
image on the stack's network, where these are:

    GATE3_PIP_OWNER=http://engine:8000                     GATE3_PIP_PUBLIC=http://public.pipci.test:8000
    GATE3_ASHFALL_OWNER=http://ashfall-engine:8000         GATE3_ASHFALL_PUBLIC=http://public-ashfall.pipci.test:8000

Without all four the Gate 3 tests are skipped, so the default run needs no stack. GATE3_OUT is where they leave what a later cell reads
(the refusals they made, for the log and metrics check)."""
import json
import os
import re
import time
from pathlib import Path

import pytest

WORLDS = {name: (os.environ.get(f"GATE3_{key}_OWNER", "").rstrip("/"), os.environ.get(f"GATE3_{key}_PUBLIC", "").rstrip("/"))
          for name, key in (("pips-world", "PIP"), ("ashfall", "ASHFALL"))}
LIVE = all(owner and public for owner, public in WORLDS.values())
WAIT = float(os.environ.get("GATE3_WAIT_SECONDS", "60"))
OUT = Path(os.environ.get("GATE3_OUT", "gate3-reports"))
REFUSALS = "refusals.json"
needs_stack = pytest.mark.skipif(not LIVE, reason="no Gate 3 stack (set GATE3_PIP_OWNER and the rest; see ci/gate3-tests.sh)")


def eventually(check, what: str, wait: float = WAIT):
    """check()'s first truthy answer within `wait` seconds; fails naming `what` and the last answer otherwise."""
    deadline, got = time.monotonic() + wait, None
    while time.monotonic() < deadline:
        got = check()
        if got:
            return got
        time.sleep(0.5)
    pytest.fail(f"{what}: not within {wait:.0f} s (last: {got!r})")


def metric(text: str, name: str, **labels) -> float:
    """The sum of a Prometheus text exposition's samples of `name` whose labels include `labels`."""
    total = 0.0
    for line in text.splitlines():
        if not line.startswith(name) or line.startswith("#"):
            continue
        head, _, value = line.rpartition(" ")
        sample, _, rest = head.partition("{")
        if sample != name:
            continue
        have = dict(p.split("=", 1) for p in rest.rstrip("}").split(",") if "=" in p)
        if all(have.get(k) == f'"{v}"' for k, v in labels.items()):
            total += float(value)
    return total


def record_refusals(world: str, count: int) -> None:
    """Add `count` to the refusals the tests made on `world`'s public host (GATE3_OUT/refusals.json), for the metrics check."""
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / REFUSALS
    made = json.loads(path.read_text()) if path.exists() else {}
    made[world] = made.get(world, 0) + count
    path.write_text(json.dumps(made))


def refusals_made() -> dict[str, int]:
    path = OUT / REFUSALS
    return json.loads(path.read_text()) if path.exists() else {}


def watch(page) -> list[str]:
    """What goes wrong on the page from now on: console errors, uncaught exceptions, error responses and requests that fail outright
    (a request the page itself abandons, as it does an open stream when it navigates or closes, is not a failure)."""
    wrong: list[str] = []
    page.on("console", lambda m: wrong.append(f"console: {m.text}") if m.type == "error" else None)
    page.on("pageerror", lambda e: wrong.append(f"page error: {e}"))
    page.on("response", lambda r: wrong.append(f"HTTP {r.status} {r.url}") if r.status >= 400 else None)
    page.on("requestfailed", lambda r: None if r.failure in ("net::ERR_ABORTED",) else wrong.append(f"failed: {r.url} ({r.failure})"))
    return wrong


@pytest.fixture(scope="module")
def browser():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def dashboard(browser, request):
    """Opens the dashboard at a URL in a new page, loaded and live (its event stream connected): (the page, what goes wrong on it).
    Each page is traced, and a failing test's traces are kept in GATE3_OUT/traces (`playwright show-trace <zip>`)."""
    contexts = []
    failed_before = request.session.testsfailed

    def open_dashboard(url: str):
        context = browser.new_context(viewport={"width": 1280, "height": 900})
        context.tracing.start(screenshots=True, snapshots=True)
        contexts.append(context)
        page = context.new_page()
        wrong = watch(page)
        page.goto(f"{url}/ui/", wait_until="domcontentloaded")
        page.wait_for_selector("#now b", timeout=15_000)                       # the header: what the agent is doing
        page.wait_for_selector("#conn.on", timeout=15_000)                     # the live stream
        return page, wrong
    yield open_dashboard
    failed = request.session.testsfailed > failed_before                        # the call's report is in before teardown
    for i, context in enumerate(contexts):
        name = re.sub(r"[^\w.-]+", "_", request.node.nodeid.split("::")[-1])
        context.tracing.stop(path=OUT / "traces" / f"{name}-{i}.zip" if failed else None)
        context.close()


def tab_keys(page) -> list[str]:
    return page.locator("#tabbar [role=tab]").evaluate_all("(tabs) => tabs.map((t) => t.dataset.tab)")


def show_tab(page, key: str) -> None:
    page.click(f"#tab-btn-{key}")
    page.wait_for_selector(f"#tab-{key}:not([hidden])")
    page.wait_for_load_state("networkidle")
