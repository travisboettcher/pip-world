"""scripts/mutation_scope.py: which modules the nightly mutation run (.github/workflows/mutation.yml) mutates. The changed engine
modules, as mutmut name patterns, leaving out what setup.cfg says not to mutate and anything that isn't app code."""
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("mutation_scope", ROOT / "scripts" / "mutation_scope.py")
scope = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scope)


def patterns(paths, exists=lambda p: True):
    return scope.patterns(paths, ["app/llm/anthropic_backend.py", "app/module_library/*.py"], exists=exists)


def test_a_changed_module_becomes_its_mutant_pattern():
    assert patterns(["app/loop.py", "app/llm/fake.py"]) == ["app.llm.fake.*", "app.loop.*"]


def test_only_app_python_counts():
    assert patterns(["tests/test_loop.py", "README.md", "app/pack_schema/world.schema.json", "scripts/x.py", "web/a.js"]) == []


def test_what_setup_cfg_excludes_is_left_out():
    assert patterns(["app/llm/anthropic_backend.py", "app/module_library/garden.py", "app/garden_like.py"]) == ["app.garden_like.*"]


def test_a_package_init_is_left_out_and_repeats_and_deleted_files_drop():
    gone = {"app/removed.py"}
    assert patterns(["app/__init__.py", "app/llm/__init__.py", "app/loop.py", "app/loop.py", "app/removed.py"],
                    exists=lambda p: p not in gone) == ["app.loop.*"]


def test_the_exclusions_come_from_setup_cfg():
    assert "app/llm/openai_compat.py" in scope.excluded(ROOT / "setup.cfg")
