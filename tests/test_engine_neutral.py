"""The engine names no world (docs/DESIGN-world-packs.md, phase 1; CLAUDE.md, "Keep the engine generic"): no string the engine sends to
the model or shows the agent says "Pip". The files still being moved over are listed; the list may only shrink."""
import ast
import re
from pathlib import Path

import pytest

APP = Path(__file__).resolve().parent.parent / "app"
WORLD_WORDS = re.compile(r"\bPip\b")
NOT_YET: set = set()   # files whose strings still name Pip: none (phase 1b done, 0.32.0); keep it empty


def strings(path: Path) -> list[tuple[int, str]]:
    """Every string literal in a module that isn't a docstring (f-strings' literal parts included)."""
    tree = ast.parse(path.read_text())
    docs = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
            and n.body and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    return [(n.lineno, n.value) for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs]


def engine_files():
    for p in sorted(APP.rglob("*.py")):
        if "module_library" not in p.parts and "__pycache__" not in p.parts:
            yield p
    yield APP / "builder" / "api.md"


def offenders(p: Path) -> list[str]:
    if p.suffix == ".md":
        return [f"{i}: {line.strip()[:80]}" for i, line in enumerate(p.read_text().splitlines(), 1) if WORLD_WORDS.search(line)]
    return [f"{n}: {s.strip()[:80]}" for n, s in strings(p) if WORLD_WORDS.search(s)]


@pytest.mark.parametrize("path", list(engine_files()), ids=lambda p: str(p.relative_to(APP)))
def test_the_engine_names_no_world(path):
    rel = str(path.relative_to(APP))
    found = offenders(path)
    if rel in NOT_YET:
        assert found, f"{rel} names no world any more: take it off NOT_YET"
    else:
        assert not found, f"{rel} names Pip (use the pack's agent: world_pack.Agent):\n" + "\n".join(found)


def test_the_narrator_speaks_of_whoever_the_agent_is():
    import asyncio
    from app.gm import GameMaster
    from app.world_pack import Agent
    from tests.test_gm_prompts import report
    from app.llm.fake import FakeBackend

    class Rec(FakeBackend):
        def __init__(self):
            super().__init__([report(title="T", text="t")] * 10)
            self.tasks = []

        async def complete(self, system, messages, tools, max_tokens):
            self.tasks.append(messages[0]["content"])
            return await super().complete(system, messages, tools, max_tokens)

    b = Rec()
    gm = GameMaster(b, None, agent=Agent("Wren", "she", "a survivor"))
    gm.state = type("S", (), {"budget_exceeded": lambda self: False, "add_usage": lambda self, i, o, tier="small": None, "log": lambda self, *a, **k: None})()
    asyncio.run(gm.use("- a lamp", "light it", "Wren is idle.", [{"name": "tend", "help": "trim it"}]))
    asyncio.run(gm.write_happening("found", "good", "minor", "joy", "", {"period": "evening", "names": []}, []))
    text = "\n".join(b.tasks)
    assert "Wren spends time with one of the things she made" in text and "Pip" not in text


def test_the_engine_speaks_of_the_active_worlds_agent(tmp_path):
    from app import builder as B, commands, happenings as H, world_pack as W
    from app.config import Settings
    from app.state import State
    from tests.test_world_pack import pack_dir
    st = State(Settings(db_path=str(tmp_path / "t.db")))
    try:
        W.set_active(W.load(Settings(world_pack=str(pack_dir(tmp_path)))))
        help_text = commands.answer(st, Settings(), "/help")
        assert "not by Wren" in help_text and "what Wren is doing and how she is" in help_text and "Wren's emotion state" in help_text
        api = B.api()
        assert "Wren said something to one of your voices" in api and "Wren's newest pixel drawings" in api and "Pip" not in api
        assert "AGENT" not in api and "HOME_KEY" not in api
        with pytest.raises(ValueError) as e:
            H._intent({"diary_count": 0, "old_notes": []}, "neutral", "minor", {"kind": "memory"}, None)
        assert str(e.value) == "Wren has no old thought to come back to her"
    finally:
        W.set_active(W.load(Settings()))
    assert "what Pip is doing and how it is" in commands.answer(st, Settings(), "/help")


# --- no `pip` anywhere in the engine (DESIGN-engine-audit.md, A4: renamed completely, no aliases) -----------------------------------
ANY_PIP = re.compile(r"(?i)\bpip\b(?!-world|-runner|'s world)")
ROOT = APP.parent
THE_OLD_NAME = {"state.py": "_name_the_agent", "config.py": "_approval"}   # where the old name must be named: the migration and the refusal


def engine_text():
    """Every file of the engine: its code (comments and docstrings too), the shipped modules, the builder's page, the renderer and the
    dashboard (a pack's own additions are the pack's: worlds/<pack>/web/)."""
    yield from (p for p in sorted(APP.rglob("*")) if p.suffix in (".py", ".json", ".md") and "__pycache__" not in p.parts)
    yield from sorted(p for p in (ROOT / "web").rglob("*") if p.suffix in (".js", ".html", ".css") and "vendor" not in p.parts)


def test_the_engines_renderer_and_dashboard_name_no_world():
    """The dashboard every world gets, and the renderer it shares: no garden, workshop or crop of anyone's world (letters and people
    are the engine's own machinery, DESIGN-engine-audit.md B4-B5)."""
    words = re.compile(r"(?i)garden|\bcrops?\b|\bplots?\b|workshop|tomato|neighbou?r|hunger")
    found = [f"{p.relative_to(ROOT)}:{i}: {line.strip()[:90]}" for p in sorted((ROOT / "web" / "dashboard").iterdir())
             + [ROOT / "web" / "world" / f for f in ("layout.js", "scene.js", "art.js", "kit.js")]
             for i, line in enumerate(p.read_text().splitlines(), 1) if words.search(line)]
    assert not found, "\n".join(found)


def spans_of(path: Path, name: str) -> set:
    """The lines of the function `name` (and, under mutation testing, of its mutated copies, whose names contain it)."""
    lines = {i for n in ast.walk(ast.parse(path.read_text())) if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and name in n.name
             for i in range(n.lineno, n.end_lineno + 1)}
    assert lines, f"{path.name} has no {name}"
    return lines


@pytest.mark.parametrize("path", list(engine_text()), ids=lambda p: str(p.relative_to(ROOT)))
def test_the_agent_is_called_the_agent_everywhere_in_the_engine(path):
    allowed = spans_of(path, THE_OLD_NAME[path.name]) if path.parent == APP and path.name in THE_OLD_NAME else set()
    found = [f"{i}: {line.strip()[:100]}" for i, line in enumerate(path.read_text().splitlines(), 1)
             if ANY_PIP.search(line.replace("worlds/pip", "").replace('"worlds" / "pip"', "")) and i not in allowed]
    assert not found, f"{path.relative_to(ROOT)} still says pip (say the agent; DESIGN-engine-audit.md A4):\n" + "\n".join(found)
