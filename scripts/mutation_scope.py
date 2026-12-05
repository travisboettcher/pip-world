"""Which modules a scoped mutation run mutates: the engine modules among the given changed paths, as mutmut name patterns.

  git log --since="25 hours ago" --name-only --format= | python scripts/mutation_scope.py     # -> app.loop.* app.llm.fake.* ...

Only app/**.py counts; package __init__ files, files since deleted, and what setup.cfg's [mutmut] do_not_mutate lists are left
out. Used by the nightly run (.github/workflows/mutation.yml); prints nothing when no engine module changed.
"""
import configparser
import fnmatch
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def excluded(cfg: Path) -> list[str]:
    p = configparser.ConfigParser()
    p.read(cfg)
    return [ln.strip() for ln in p.get("mutmut", "do_not_mutate", fallback="").splitlines() if ln.strip()]


def patterns(paths, exclude, exists=lambda p: (ROOT / p).is_file()) -> list[str]:
    out = set()
    for path in paths:
        path = path.strip()
        if not (path.startswith("app/") and path.endswith(".py")) or path.endswith("/__init__.py"):
            continue
        if any(fnmatch.fnmatch(path, pat) for pat in exclude) or not exists(path):
            continue
        out.add(path[:-3].replace("/", ".") + ".*")
    return sorted(out)


if __name__ == "__main__":
    print(" ".join(patterns(sys.stdin.read().split(), excluded(ROOT / "setup.cfg"))))
