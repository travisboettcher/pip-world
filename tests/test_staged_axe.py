"""Gate 3's staged accessibility audit (docs/AUDIT-test-lattice.md): axe-core on every tab of both worlds, for the owner and the public,
against the running stack (tests/gate3.py), with the world view's two faces audited as they are: the drawn map and the agent's place,
in 3D once a module has laid it out (until then, its written placeholder).
Serious and critical violations fail, as at Gate 2 (tests/test_public_render.py), and so do the moderate rules the page has been fixed
for. The stack's worlds have run for a while, so the panels hold real content (a feed, a scene, modules' cards), which the Gate 2 test's
fresh, tickless worlds don't.

A canvas is a picture to a screen reader, and axe has no rule for one, so the audit also holds each canvas the page draws (the map and
the scene) to a text alternative: role=img and a label that says what it shows, or aria-hidden for one that only decorates another
(the layer the map draws the agent on, over the map's own picture)."""
import httpx
import pytest

from tests.gate3 import WORLDS, browser, dashboard, needs_stack, show_tab, tab_keys  # noqa: F401 (fixtures)

pytest.importorskip("playwright.sync_api")

pytestmark = [pytest.mark.e2e, needs_stack]
SERIOUS = ("serious", "critical")
HELD = ("region", "page-has-heading-one")                                      # moderate, once broken, now held (test_public_render.py)
EXCLUDED: dict[str, str] = {}                                                  # axe rule id -> why it is not a finding here


def axe_problems(page, where: str) -> list[str]:
    from axe_playwright_python.sync_playwright import Axe
    found = Axe().run(page).response["violations"]
    return [f"{where}: {v['id']} ({v['impact']}): {v['help']} at {[n['target'] for n in v['nodes'][:3]]}"
            for v in found if (v["impact"] in SERIOUS or v["id"] in HELD) and v["id"] not in EXCLUDED]


def canvases_without_a_text_alternative(page, where: str) -> list[str]:
    bare = page.locator("canvas:visible").evaluate_all(
        "(cs) => cs.filter((c) => c.getAttribute('aria-hidden') !== 'true')"
        "  .filter((c) => c.getAttribute('role') !== 'img' || !(c.getAttribute('aria-label') || '').trim()).map((c) => c.className)")
    return [f"{where}: a canvas ({cls or 'no class'}) with no role=img and label" for cls in bare]


@pytest.mark.parametrize("world", list(WORLDS))
@pytest.mark.parametrize("who", ["owner", "public"])
def test_every_tab_and_both_world_views_pass_axe(dashboard, world, who):
    owner, public = WORLDS[world]
    page, _ = dashboard(owner if who == "owner" else public)
    found: list[str] = []
    for key in tab_keys(page):
        show_tab(page, key)
        found += axe_problems(page, f"the {key!r} tab")
    show_tab(page, "world")
    card = page.locator("#tab-world .card.wide").filter(has=page.locator(".scene"))
    card.get_by_role("button", name="Map", exact=True).click()
    page.wait_for_selector("#tab-world .map canvas[aria-label]", timeout=15_000)
    found += axe_problems(page, "the world map") + canvases_without_a_text_alternative(page, "the world map")
    laid_out = bool(httpx.get(f"{owner}/world/scene").json().get("layout"))    # a module has built the agent's place: it is drawn in 3D
    card.locator(".wm-tools button[aria-pressed]").first.click()                # where the agent is
    page.wait_for_selector("#tab-world .scene:not([hidden]) " + ("canvas" if laid_out else ".scene-note"), timeout=15_000)
    page.wait_for_timeout(1000)                                                 # the scene's first frames
    found += axe_problems(page, "the 3D scene") + canvases_without_a_text_alternative(page, "the 3D scene")
    page.close()
    assert found == [], f"{world}, {who}:\n" + "\n".join(found)
