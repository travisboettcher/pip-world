"""Check world packs' JSON files against the engine's schemas (app/pack_schema/), before running them:

    .venv/bin/python scripts/check_world_packs.py                 # every pack under worlds/
    .venv/bin/python scripts/check_world_packs.py path/to/pack    # one pack (or several)

Each problem is printed as `<file>: <field>: <what is wrong>`, and the exit status is 1 if there was any. The engine checks the same when a
pack loads (app/world_pack.py), and more; this is a pack author's earlier, faster look. Needs `jsonschema` (requirements-dev.txt).
"""
import json
import sys
from pathlib import Path

from jsonschema import Draft202012Validator
from referencing import Registry, Resource

ROOT = Path(__file__).resolve().parent.parent
SCHEMAS = ROOT / "app" / "pack_schema"
FILES = ("world", "sprite", "content", "stats", "tone", "items", "places", "scene")      # <name>.json in a pack, by <name>.schema.json


def _retrieve(uri: str) -> Resource:
    return Resource.from_contents(json.loads((SCHEMAS / uri).read_text()))


def validator(name: str) -> Draft202012Validator:
    return Draft202012Validator(json.loads((SCHEMAS / f"{name}.schema.json").read_text()), registry=Registry(retrieve=_retrieve))


def problems(pack: Path) -> list[str]:
    """Every problem in one pack's JSON files, as `<file>: <field>: <message>`."""
    out = []
    for name in FILES:
        f = pack / f"{name}.json"
        if not f.is_file():
            if name == "world":
                out.append(f"{f}: (file): a pack needs a world.json")
            continue
        try:
            data = json.loads(f.read_text())
        except ValueError as e:
            out.append(f"{f}: (file): not JSON: {e}")
            continue
        for err in sorted(validator(name).iter_errors(data), key=lambda e: list(map(str, e.absolute_path))):
            field = "/".join(map(str, err.absolute_path)) or "(top level)"
            out.append(f"{f}: {field}: {err.message}")
    return out


def main(args: list[str]) -> int:
    packs = [Path(a) for a in args] or sorted(p for p in (ROOT / "worlds").iterdir() if (p / "world.json").is_file())
    found = [p for pack in packs for p in problems(pack)]
    print("\n".join(found) if found else f"{len(packs)} world pack(s): every file matches its schema")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
