"""A module may give a carried thing a use, and a reading may be predicted (docs/DESIGN-regularities.md): the engine's two hooks,
proved on a small module of the test's own. The shipped `signs` module is in tests/test_signs.py."""
import pytest

from app import modules as M
from app import tools as T
from tests.test_modules import live, modular

SOURCE = '''
def on_action(ctx):
    a = ctx["args"]
    if ctx["action"] != "use":
        return {"reply": "not a use"}
    if a["purpose"] == "break":
        return {"event": {"kind": "gauged", "data": {"n": 1}, "expect": [{"kind": "reading", "subject": "s", "expected": "x", "actual": "y",
                                                                       "error": 1, "surprise": "sideways"}]}}
    out = {"state": {"asked": a}, "reply": "the " + a["item"] + " shows three"}
    if a["expect"]:
        out["event"] = {"kind": "gauged", "data": {"shows": "three"},
                        "expect": [{"kind": "reading", "subject": "the gauge", "expected": a["expect"], "actual": "three", "error": 2,
                                    "surprise": "higher"}]}
    return out
'''
GAUGE = {"name": "gauges", "kind": "rule", "api": 2, "hooks": ["on_action"], "reads": ["time"], "proposes": ["state", "event"],
         "logs": ["gauged"], "uses": ["Rain Gauge", "dip stick "]}


def use(agent, **args):
    return T.REGISTRY["use_item"][1](agent.ctx, args)


def test_uses_names_the_carried_things_a_module_answers_for():
    assert M.check_manifest(GAUGE, "world")["uses"] == ["rain gauge", "dip stick"]
    assert "uses" not in M.check_manifest({k: v for k, v in GAUGE.items() if k != "uses"}, "world")
    for bad in ("rain gauge", [], [""], ["x" * 41], [5], [f"thing {i}" for i in range(9)]):
        with pytest.raises(M.Refused) as e:
            M.check_manifest({**GAUGE, "uses": bad}, "world")
        assert str(e.value) == "`uses` lists up to 8 names of things someone may carry that it answers for when they are used"
    assert M.check_manifest({**GAUGE, "uses": "params", "params": {"uses": ["Tide Staff"]}}, "world")["uses"] == ["tide staff"]   # the world's data names them
    with pytest.raises(M.Refused):
        M.check_manifest({**GAUGE, "uses": "params", "params": {"speed": 1}}, "world")
    with pytest.raises(M.Refused) as e:
        M.check_manifest({**GAUGE, "hooks": ["on_tick"]}, "world")
    assert str(e.value) == "a thing in `uses` is used through on_action: add it to `hooks`"
    with pytest.raises(M.Refused) as e:
        M.check_manifest({**GAUGE, "kind": "thing", "subject": "Bell", "logs": [], "proposes": ["state"]}, "agent")
    assert str(e.value) == "`uses` is for the world's modules, not for a program of the agent's own"


@pytest.mark.asyncio
async def test_using_a_carried_thing_asks_the_module_that_answers_for_it(tmp_path):
    s, st, agent = modular(tmp_path)
    m = live(st, GAUGE, SOURCE)
    st.add_item("rain gauge", 1, "tool")
    st.add_item("hammer", 1, "tool")
    r = await use(agent, item="Rain Gauge", purpose="see how much fell")
    assert r.text == "the rain gauge shows three" and not r.followup
    assert st.module(m["id"])["state"]["asked"] == {"item": "rain gauge", "purpose": "see how much fell", "expect": ""}
    assert st.find_item("rain gauge")[0]["qty"] == 1                         # kept
    assert (await use(agent, item="hammer", purpose="knock")).text == "used your hammer (you keep it)"
    assert st.expectations() == []


@pytest.mark.asyncio
async def test_what_the_agent_expects_is_handed_over_and_what_the_module_settles_is_kept(tmp_path):
    s, st, agent = modular(tmp_path)
    live(st, GAUGE, SOURCE)
    st.add_item("rain gauge", 1, "tool")
    r = await use(agent, item="rain gauge", purpose="read it", expect="  One  " + "x" * 80)
    assert r.text == "the rain gauge shows three"
    (e,) = st.expectations()
    assert (e["kind"], e["subject"], e["actual"], e["error"], e["surprising"], e["direction"]) == ("reading", "the gauge", "three", 2, 1, "higher")
    assert e["expected"] == ("one " + "x" * 80)[:40]                          # lowercase, single spaces, forty characters
    assert "expect" in T.REGISTRY["use_item"][0].parameters["properties"]


@pytest.mark.asyncio
async def test_a_use_that_goes_wrong_says_so_and_a_module_switched_off_answers_for_nothing(tmp_path):
    s, st, agent = modular(tmp_path)
    m = live(st, GAUGE, SOURCE)
    st.add_item("rain gauge", 1, "tool")
    r = await use(agent, item="rain gauge", purpose="break")
    assert r.text.startswith("that didn't work: `event` is {kind, data, read?, expect?}") and r.followup
    M.disable(st, m["id"], "off")
    assert (await use(agent, item="rain gauge", purpose="read it")).text == "used your rain gauge (you keep it)"


@pytest.mark.asyncio
async def test_writing_in_a_thing_is_still_writing_in_it(tmp_path):
    s, st, agent = modular(tmp_path)
    m = live(st, {**GAUGE, "uses": ["tide book"]}, SOURCE)
    st.add_item("tide book", 1, "tool", "", {"writable": True})
    await use(agent, item="tide book", purpose="note it", write="low at dawn")
    assert "asked" not in st.module(m["id"])["state"] and "low at dawn" in str(st.find_item("tide book")[0]["attrs"])
    assert (await use(agent, item="tide book", purpose="read")).text != "the tide book shows three"       # reading its pages comes first
