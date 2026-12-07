"""/metrics's names and labels are a reviewed file (tests/fixtures/metrics.json), like the API's schema: its consumers are outside this
repo (the homelab's Prometheus alert rules and Grafana dashboard, ~/docker/observability), and a renamed metric or label would silently
switch an alert off. This test keeps the snapshot honest; regenerate it on purpose with scripts/update_metrics_snapshot.py."""
import importlib.util
import json
import os
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
REGENERATE = ".venv/bin/python scripts/update_metrics_snapshot.py"


def _script():
    spec = importlib.util.spec_from_file_location("update_metrics_snapshot", ROOT / "scripts" / "update_metrics_snapshot.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_metrics_match_the_snapshot():
    script = _script()
    live, kept = script.live(), json.loads(script.SNAPSHOT.read_text())
    assert live == kept, (f"/metrics's names or labels changed. Its consumers (alert rules, dashboards) must change with it: if you "
                          f"meant it, regenerate with `{REGENERATE}` and update them. Live: {json.dumps(live, indent=1)}")


def test_every_family_in_the_snapshot_is_what_a_scrape_serves(tmp_path):
    from fastapi.testclient import TestClient
    from app.config import Settings
    from app.llm.fake import FakeBackend
    from app.main import create_app
    with TestClient(create_app(Settings(db_path=str(tmp_path / "t.db"), persona_path="/x", pacing="manual"), FakeBackend())) as c:
        text = c.get("/metrics").text
    kept = json.loads(_script().SNAPSHOT.read_text())
    served = {name: kind for name, kind in re.findall(r"^# TYPE (world_\w+) (\w+)$", text, re.M)
              if not (name.endswith("_created") and name.removesuffix("_created") in kept)}     # the client's own per-series start times
    assert served == {name + ("_total" if f["type"] == "counter" else ""): f["type"] for name, f in kept.items()}   # a counter's is _total


def test_each_family_says_how_it_is_exposed():
    kept = json.loads(_script().SNAPSHOT.read_text())
    assert kept["world_ticks"]["exposed_as"] == ["world_ticks_total"]
    assert kept["world_tick_duration_seconds"]["exposed_as"] == [f"world_tick_duration_seconds_{s}" for s in ("bucket", "count", "sum")]
    assert kept["world_tick_overdue"] == {"type": "gauge", "labels": ["agent"], "exposed_as": ["world_tick_overdue"]}


OBSERVABILITY = Path(os.environ.get("OBSERVABILITY_DIR", Path.home() / "docker" / "observability"))


@pytest.mark.skipif(not OBSERVABILITY.is_dir(), reason="the homelab's observability stack is not on this machine (CI)")
def test_every_world_metric_the_homelab_reads_is_one_the_engine_serves():
    """Where the stack's files are at hand (the homelab), its alert rules and dashboards may only name series the snapshot has."""
    exposed = {s for f in json.loads(_script().SNAPSHOT.read_text()).values() for s in f["exposed_as"]}
    files = [*OBSERVABILITY.glob("prometheus/rules/*.yml"), *OBSERVABILITY.glob("grafana/dashboards/*.json")]
    assert files
    used = {m for f in files for m in re.findall(r"\bworld_[a-z_]+", f.read_text())}
    assert used and used <= exposed, f"named by the stack but not served: {sorted(used - exposed)}"
