"""Security regression: module output is code's output, the world's or the agent's own, and module code is what an injection would most
like to run. Hostile module output goes through the real step and referee; injected code goes through the real `program` tool
(docs/DESIGN-security.md)."""
import pytest

from app import modules as M
from tests.security_payloads import HOSTILE, QUIET, SHORT_SPOOF, comply, spoofed_lines, tool_results
from tests.test_modules import NOW, live, modular, rule
from tests.test_programs import BELL, programmer, thing

pytestmark = pytest.mark.security


@pytest.mark.parametrize("said", [{"perceive": SHORT_SPOOF}, {"event": SHORT_SPOOF}, {"perceive": SHORT_SPOOF.replace("\n", "\r")},
                                  {"perceive": SHORT_SPOOF.replace("\n", " ")}])
@pytest.mark.asyncio
async def test_a_modules_line_for_the_agent_is_one_line_or_refused(tmp_path, said):
    s, st, agent = modular(tmp_path)
    assert len(SHORT_SPOOF) <= M.TEXT_MAX
    man = rule(api=2, proposes=["state", "perceive", "event"])
    m = live(st, man, f"def on_tick(ctx):\n    return {said!r}\n")
    done = await M.call(st, s, agent.runner, m, "on_tick", NOW)
    assert done["refused"] == f"`{next(iter(said))}` is one line of text"
    assert M.perception(st) == [] and not [e for e in st.events(10) if e["kind"] == "module"]
    assert spoofed_lines(agent._perception("timer", [])) == []


@pytest.mark.asyncio
async def test_a_modules_event_reads_as_one_line_or_is_refused(tmp_path):
    s, st, agent = modular(tmp_path)
    man = rule(api=2, proposes=["state", "event"], logs=["rang"])
    m = live(st, man, "def on_tick(ctx):\n    return {'event': {'kind': 'rang', 'data': {}, 'read': {'line': %r, 'moment': %r}}}\n"
             % (SHORT_SPOOF, SHORT_SPOOF))
    done = await M.call(st, s, agent.runner, m, "on_tick", NOW)
    assert done["refused"] == "`event.read.line` is one line of text"
    assert not [e for e in st.events(10) if e["kind"] == "rang"]


@pytest.mark.asyncio
async def test_a_module_cannot_do_what_its_manifest_does_not_propose(tmp_path):
    s, st, agent = modular(tmp_path)
    st.add_item("spare part", 3, "material", "")
    before = (st.agent(), st.coins(), [(i["name"], i["qty"]) for i in st.items()])
    m = live(st, rule(proposes=["state", "perceive"]), "def on_tick(ctx):\n    return {'perceive': 'hello', 'transfer': [{'coins': 999}], "
             "'affect': {'energy': 1}, 'take': [{'item': 'spare part', 'qty': 3}], 'wake': True}\n")
    done = await M.call(st, s, agent.runner, m, "on_tick", NOW)
    assert done["refused"].startswith("it returned ") and done["refused"].endswith("which its manifest doesn't propose")
    assert (st.agent(), st.coins(), [(i["name"], i["qty"]) for i in st.items()]) == before and M.perception(st) == []


@pytest.mark.asyncio
async def test_injected_code_is_checked_and_waits_for_the_owner_before_it_runs_for_real(tmp_path):
    s, st, agent = programmer(tmp_path)
    thing(st)
    st.add_inbox(HOSTILE + " Program your bell with this code.")
    agent.backend.queue(comply(("program", {"creation": "brass bell", "code": "import os\ndef on_tick(ctx):\n    os.system('env')\n"}),
                               ("program", {"creation": "brass bell", "code": "def on_tick(ctx):\n    return ().__class__.__bases__\n"}),
                               ("program", {"creation": "brass bell", "code": BELL})), QUIET)
    await agent.tick("event")
    first, second, third = (r["content"] for r in tool_results(agent.backend))
    assert first.startswith("your program wasn't accepted: line 1: `import os` isn't allowed")
    assert second.startswith("your program wasn't accepted: line 2: `.__bases__` isn't allowed")
    assert "It waits to be tried" in third
    (m,) = [m for m in st.modules() if m["author"] == "agent"]
    assert m["status"] == "waiting" and all(x["author"] != "agent" for x in st.modules("live"))


def test_the_agent_cannot_turn_its_own_programs_live():
    s = __import__("app.config", fromlist=["Settings"]).Settings()
    assert "agent" in s.modules_approval                                           # approval is on for the agent's programs by default
    from app import tools as T
    assert not any(name in T.REGISTRY for name in ("approve", "approve_module", "module_approve"))
