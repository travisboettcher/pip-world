"""The API's schema is a reviewed file (tests/fixtures/openapi.json): the dashboard's JS and `pipchat` are its consumers, and CI lints the
snapshot (Spectral) and checks it for breaking changes against the base branch (oasdiff). This test keeps the snapshot honest."""
import difflib
import importlib.util
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REGENERATE = ".venv/bin/python scripts/update_openapi_snapshot.py"


def _script():
    spec = importlib.util.spec_from_file_location("update_openapi_snapshot", ROOT / "scripts" / "update_openapi_snapshot.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_live_openapi_schema_matches_the_snapshot():
    script = _script()
    live, kept = script.live(), script.SNAPSHOT.read_text()
    if live != kept:
        diff = "".join(list(difflib.unified_diff(kept.splitlines(True), live.splitlines(True), "snapshot", "live"))[:80])
        raise AssertionError(f"the API's schema changed. If you meant it, regenerate the snapshot with `{REGENERATE}` and commit "
                             f"tests/fixtures/openapi.json (CI then checks the change for breaking ones):\n{diff}")


def test_the_snapshot_is_what_the_app_serves():
    from fastapi.testclient import TestClient
    from app.config import Settings
    from app.main import create_app
    served = TestClient(create_app(Settings())).get("/openapi.json")       # no lifespan: the schema needs no world
    assert served.status_code == 200 and served.json() == json.loads(_script().SNAPSHOT.read_text())
