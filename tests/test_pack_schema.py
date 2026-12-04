"""The world-pack JSON Schemas (app/pack_schema/, checked by scripts/check_world_packs.py) and the engine's own load-time checks
(app/world_pack.py) agree: every shipped world passes both, a broken pack fails both, and the schema names the file and the field."""
import importlib.util
import json
import re
import shutil
from pathlib import Path

import pytest

from app import art, creations, world_pack as W
from app.emotions import NAMES

ROOT = Path(__file__).resolve().parent.parent
WORLDS = sorted(p for p in (ROOT / "worlds").iterdir() if (p / "world.json").is_file())
SCHEMAS = ROOT / "app" / "pack_schema"

spec = importlib.util.spec_from_file_location("check_world_packs", ROOT / "scripts" / "check_world_packs.py")
check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(check)


def schema(name: str) -> dict:
    return json.loads((SCHEMAS / f"{name}.schema.json").read_text())


@pytest.mark.parametrize("pack", WORLDS, ids=lambda p: p.name)
def test_every_shipped_world_matches_the_schemas(pack):
    assert check.problems(pack) == []
    W._load(str(pack), 0.0)                                  # and the engine loads it


def test_every_schema_is_a_valid_schema_and_every_pack_file_has_one():
    from jsonschema import Draft202012Validator
    for name in check.FILES:
        Draft202012Validator.check_schema(schema(name))
    assert sorted(f.name.removesuffix(".schema.json") for f in SCHEMAS.glob("*.schema.json")) == sorted(check.FILES)
    shipped = {f.stem for pack in WORLDS for f in pack.glob("*.json")}
    assert shipped <= set(check.FILES), f"a pack file with no schema: {sorted(shipped - set(check.FILES))}"


def test_the_checker_exits_non_zero_on_a_problem(tmp_path, capsys):
    assert check.main([str(p) for p in WORLDS]) == 0
    assert check.main([str(tmp_path)]) == 1 and "world.json: (file): a pack needs a world.json" in capsys.readouterr().out
    (tmp_path / "world.json").write_text("{")
    assert check.problems(tmp_path)[0].startswith(f"{tmp_path / 'world.json'}: (file): not JSON")


def copy(tmp_path, world: str) -> Path:
    d = tmp_path / world
    shutil.copytree(ROOT / "worlds" / world, d)
    return d


def edit(d: Path, name: str, change) -> None:
    f = d / f"{name}.json"
    data = json.loads(f.read_text())
    change(data)
    f.write_text(json.dumps(data))


def agent(**kv):
    return lambda w: w["agents"][0].update(kv)


# (pack copied, file, change, the field the schema must name)
BROKEN = [
    ("ashfall", "world", lambda w: w.update(api=2), "api"),
    ("ashfall", "world", lambda w: (w.pop("agents"), w.pop("agent", None)), "(top level)"),
    ("ashfall", "world", agent(name="  "), "agents/0/name"),
    ("ashfall", "world", agent(pronoun="xe"), "agents/0/pronoun"),
    ("ashfall", "world", agent(look={"hair": 3}), "agents/0/look/hair"),
    ("ashfall", "world", agent(key="Two Words"), "agents/0/key"),
    ("ashfall", "world", agent(home={"key": "den"}), "agents/0/home"),
    ("ashfall", "world", agent(home={"key": "den", "description": "a den", "size": 3}), "agents/0/home"),
    ("ashfall", "world", agent(temperament={"baseline": {"joy": 101}}), "agents/0/temperament/baseline/joy"),
    ("ashfall", "world", agent(temperament={"baseline": {"glee": 5}}), "agents/0/temperament/baseline"),
    ("ashfall", "world", agent(temperament={"rest": {}}), "agents/0/temperament"),
    ("ashfall", "world", agent(role="Big Role"), "agents/0/role"),
    ("ashfall", "world", agent(knows="ivo"), "agents/0/knows"),
    ("ashfall", "world", agent(was=3), "agents/0/was"),
    ("ashfall", "world", agent(items=[{"name": "a thing", "qty": 0, "kind": "tool"}]), "agents/0/items/0/qty"),
    ("ashfall", "world", agent(items=[{"name": "a thing", "qty": True, "kind": "tool"}]), "agents/0/items/0/qty"),
    ("ashfall", "world", agent(items=[{"qty": 1, "kind": "tool"}]), "agents/0/items/0"),
    ("ashfall", "world", agent(stamina=0), "agents/0/stamina"),
    ("ashfall", "world", agent(stamina=True), "agents/0/stamina"),
    ("ashfall", "world", lambda w: w.update(modules="std:round-tree"), "modules"),
    ("ashfall", "world", lambda w: w.update(modules=["round-tree"]), "modules/0"),
    ("ashfall", "world", lambda w: w.update(modules=[{"module": "std:round-tree", "params": []}]), "modules/0"),
    ("pip", "sprite", lambda s: s.update(frames=s["frames"][:9]), "frames"),
    ("pip", "sprite", lambda s: s["palette"].update(zz="#fff"), "palette"),
    ("pip", "sprite", lambda s: s["palette"].update(a="red"), "palette/a"),
    ("pip", "sprite", lambda s: s["frames"][0].__setitem__(slice(None), s["frames"][0][:3]), "frames/0"),
    ("ashfall", "content", lambda c: c["sensors"].update(Loud={"help": "x", "watches": "low:health"}), "sensors"),
    ("ashfall", "content", lambda c: c["sensors"].update(loud={"watches": "low:health"}), "sensors/loud"),
    ("ashfall", "content", lambda c: c["sensors"].update(loud={"help": "x", "watches": "always"}), "sensors/loud/watches"),
    ("ashfall", "content", lambda c: c["helpers"].update(quick={"help": "x", "does": "affect:health:0.1", "every": 0}), "helpers/quick/every"),
    ("ashfall", "content", lambda c: c["helpers"].update(quick={"help": "x", "does": "explode"}), "helpers/quick/does"),
    ("ashfall", "content", lambda c: c["helpers"].update(quick={"help": "x", "does": "affect:health:1", "when": "now"}), "helpers/quick/when"),
]


@pytest.mark.parametrize("world,name,change,field", BROKEN, ids=[f"{n}:{f}#{i}" for i, (_, n, _, f) in enumerate(BROKEN)])
def test_a_broken_pack_fails_the_schema_naming_file_and_field_and_fails_to_load(tmp_path, world, name, change, field):
    d = copy(tmp_path, world)
    edit(d, name, change)
    found = check.problems(d)
    assert any(p.startswith(f"{d / (name + '.json')}: {field}: ") for p in found), found
    with pytest.raises(W.PackError):
        W._load(str(d), 0.0)


def test_where_the_schema_is_stricter_than_the_engine_it_says_so():
    """An agent's unknown key (a misspelt one, most likely) is refused by the schema, and ignored by the engine."""
    assert "a little stricter" in schema("world")["description"] and schema("world")["$defs"]["agent"]["additionalProperties"] is False


def test_an_unknown_agent_key_is_caught_by_the_schema_alone(tmp_path):
    d = copy(tmp_path, "ashfall")
    edit(d, "world", agent(pronnoun="she"))
    assert any(": agents/0: Additional properties are not allowed ('pronnoun'" in p for p in check.problems(d))
    W._load(str(d), 0.0)


def test_the_schemas_use_the_engines_own_words_and_limits():
    world, agent_ = schema("world"), schema("world")["$defs"]["agent"]["properties"]
    assert agent_["pronoun"]["enum"] == list(W.PRONOUNS)
    assert world["$defs"]["key"]["pattern"] == W.KEY.pattern
    assert world["$defs"]["module_spec"]["pattern"] == "^[^:]+:" + W.MODULE_NAME.pattern.lstrip("^")
    assert world["properties"]["api"]["const"] == W.API
    assert set(agent_["home"]["properties"]) == W.HOME_KEYS
    assert agent_["temperament"]["properties"]["baseline"]["propertyNames"]["enum"] == list(NAMES)
    assert schema("stats")["additionalProperties"]["properties"]["alert_feelings"]["propertyNames"]["enum"] == list(NAMES)
    sprite = schema("sprite")["properties"]
    assert sprite["frames"]["minItems"] == sprite["frames"]["maxItems"] == W.SPRITE_FRAMES
    assert (sprite["frames"]["items"]["minItems"], sprite["frames"]["items"]["maxItems"]) == (art.PIXELS_MIN, art.PIXELS_MAX)
    assert sprite["frames"]["items"]["items"]["maxLength"] == art.PIXELS_MAX and sprite["palette"]["maxProperties"] == art.PALETTE_MAX
    content = schema("content")
    assert content["$defs"]["watch"]["pattern"] == creations.WATCH.pattern and content["$defs"]["name"]["pattern"] == creations.NAME.pattern
    assert content["properties"]["helpers"]["additionalProperties"]["properties"]["does"]["pattern"] == creations.DOES.pattern


def test_the_schemas_name_no_world():
    """Engine artifacts (CLAUDE.md, "Keep the engine generic"): no shipped world's name or agents' names."""
    text = " ".join(f.read_text() for f in SCHEMAS.glob("*.json"))
    names = {W._load(str(p), 0.0).name for p in WORLDS} | {a.name for p in WORLDS for a in W._load(str(p), 0.0).agents}
    assert not [n for n in names if re.search(rf"\b{re.escape(n)}\b", text)]
