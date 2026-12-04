"""Regenerate the API's OpenAPI snapshot (tests/fixtures/openapi.json) after a deliberate change to the API:

    .venv/bin/python scripts/update_openapi_snapshot.py

tests/test_openapi_snapshot.py fails while the live schema and the snapshot differ, so an API change is a reviewed diff of this file (CI
lints it with Spectral and checks it with `oasdiff breaking` against the base branch).
"""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SNAPSHOT = ROOT / "tests" / "fixtures" / "openapi.json"


def live() -> str:
    """The schema the app serves at /openapi.json, as the snapshot stores it."""
    sys.path.insert(0, str(ROOT))
    from app.config import Settings
    from app.main import create_app
    return json.dumps(create_app(Settings()).openapi(), indent=2, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    SNAPSHOT.write_text(live())
    print(f"wrote {SNAPSHOT.relative_to(ROOT)}")
