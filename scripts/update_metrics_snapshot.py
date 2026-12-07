"""Regenerate tests/fixtures/metrics.json: every /metrics family's name, type, labels and the series it is exposed as.

    .venv/bin/python scripts/update_metrics_snapshot.py

Its consumers are outside this repo (the homelab's Prometheus alert rules and Grafana dashboard): when you change a name or a label, change
them too. tests/test_metrics_snapshot.py fails until the snapshot and the engine agree.
"""
import json
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
SNAPSHOT = ROOT / "tests" / "fixtures" / "metrics.json"
SUFFIXES = {"counter": ["_total"], "histogram": ["_bucket", "_count", "_sum"], "gauge": [""]}


def live() -> dict:
    from prometheus_client.metrics import MetricWrapperBase
    from app import metrics
    found = [(m._name, m._type, list(m._labelnames)) for m in vars(metrics).values() if isinstance(m, MetricWrapperBase)]
    found += [(f.name, f.type, list(f._labelnames)) for f in metrics._Agents(SimpleNamespace(agents=[]), 0, 0).collect()]
    return {name: {"type": kind, "labels": labels, "exposed_as": [name + s for s in SUFFIXES[kind]]}
            for name, kind, labels in sorted(found)}


if __name__ == "__main__":
    SNAPSHOT.write_text(json.dumps(live(), indent=1) + "\n")
    print(f"wrote {SNAPSHOT.relative_to(ROOT)}")
