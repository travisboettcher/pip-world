import asyncio
import time

import pytest

from app.config import Settings
from app.llm.base import LLMResponse, ToolCall, Usage
from app.llm.fake import FakeBackend
from app.loop import Agent
from app.pacing import FixedTick, HeartbeatEvents, Manual, get_policy
from app.state import State


def make(tmp_path, script=None, **kw):
    kw.setdefault("reflect_hour", 99)  # no nightly reflection unless a test asks for one
    kw.setdefault("neighbor", False)    # no neighbor unless a test asks for one
    s = Settings(db_path=str(tmp_path / "t.db"), persona_path="/nonexistent",
                 tools=["set_activity", "eat", "rest", "note_to_self", "resolve_note"], min_tick_interval=0, **kw)
    st = State(s)
    backend = FakeBackend(script)
    return s, st, backend, Agent(s, st, backend, get_policy(s))


def test_decay_and_alert(tmp_path):
    s, st, *_ = make(tmp_path)
    a = st.agent()
    new = st.apply_decay(a["updated_at"] + 12 * 3600)  # 12h
    assert "hunger" in new  # 0.2 + 0.96 clamps to 1.0
    assert st.agent()["hunger"] == 1.0
    assert st.apply_decay(a["updated_at"] + 13 * 3600) == []  # edge-triggered


def test_resting_recovers_energy(tmp_path):
    s, st, *_ = make(tmp_path)
    st.update_agent(energy=0.1, activity="resting")
    t = st.agent()["updated_at"]
    st.apply_decay(t + 3600)
    assert st.agent()["energy"] == pytest.approx(0.4)


@pytest.mark.asyncio
async def test_tick_runs_tools_and_logs(tmp_path):
    script = [LLMResponse("Hungry!", [ToolCall("1", "eat", {}), ToolCall("2", "note_to_self", {"section": "diary", "text": "ate"})], Usage(100, 20))]
    s, st, backend, agent = make(tmp_path, script)
    st.update_agent(hunger=0.9)
    st.add_inbox("hello pip")
    await agent.tick("test")
    assert st.agent()["hunger"] < 0.6
    assert [m["text"] for m in st.memories("diary")] == ["ate"]
    assert st.pending_inbox() == []
    assert st.usage_today()["total_tokens"] == 120
    kinds = [e["kind"] for e in st.events(20)]
    assert "say" in kinds and "tool" in kinds
    assert "hello pip" in backend.calls[0]["messages"][0]["content"]


@pytest.mark.asyncio
async def test_unknown_tool_is_logged_not_fatal(tmp_path):
    s, st, _, agent = make(tmp_path, [LLMResponse("", [ToolCall("1", "launch_missiles", {})], Usage(1, 1))])
    await agent.tick("test")
    assert any(e["kind"] == "tool_error" for e in st.events(10))


@pytest.mark.asyncio
async def test_budget_blocks_llm_calls(tmp_path):
    s, st, backend, agent = make(tmp_path, daily_token_budget=10)
    st.add_usage(8, 8)
    await agent.tick("test")
    await agent.tick("test")
    assert backend.calls == []
    assert sum(e["kind"] == "budget_exceeded" for e in st.events(10)) == 1


def test_pacing_policies(tmp_path):
    s = Settings(heartbeat_seconds=100, tick_seconds=50)
    assert HeartbeatEvents(s).next_delay(1000, 950) == 50
    assert HeartbeatEvents(s).next_delay(1000, 0) == 0
    assert FixedTick(s).next_delay(1000, 980) == 30
    assert FixedTick(s).next_delay(1000, 0) == 0                 # overdue: at once, never in the past
    assert Manual(s).next_delay(1000, 0) is None
    assert HeartbeatEvents(s).wakes_on_events and not FixedTick(s).wakes_on_events
    with pytest.raises(ValueError, match=r"unknown PACING 'nope'; options: \['fixed_tick', "):
        get_policy(Settings(pacing="nope"))


@pytest.mark.asyncio
async def test_manual_only_wakes_when_forced(tmp_path):
    s, st, _, agent = make(tmp_path, pacing="manual")
    t = asyncio.create_task(agent._sleep())
    await asyncio.sleep(0.05)
    agent.request_wake()  # event: ignored by manual policy
    await asyncio.sleep(0.05)
    assert not t.done()
    agent.request_wake(force=True)
    assert await asyncio.wait_for(t, 1) == "forced"


@pytest.mark.asyncio
async def test_heartbeat_wakes_on_event(tmp_path):
    s, st, _, agent = make(tmp_path, heartbeat_seconds=3600)
    agent.last_tick = time.time()
    t = asyncio.create_task(agent._sleep())
    await asyncio.sleep(0.05)
    agent.request_wake()
    assert await asyncio.wait_for(t, 1) == "event"


# --- multi-call ticks ---------------------------------------------------
from app import tools as tools_mod  # noqa: E402
from app import modules as M  # noqa: E402
from app.tools import ToolResult  # noqa: E402


@tools_mod.tool("fake_search", "test", {"type": "object", "properties": {}, "required": []})
async def _fake_search(ctx, args):
    return ToolResult("found: cats are great", followup=True)


@pytest.mark.asyncio
async def test_followup_lets_model_use_tool_result(tmp_path):
    script = [
        LLMResponse("searching", [ToolCall("c1", "fake_search", {})], Usage(10, 5), raw="RAW1"),
        LLMResponse("", [ToolCall("c2", "note_to_self", {"section": "diary", "text": "cats rule"})], Usage(20, 5)),
    ]
    s, st, backend, agent = make(tmp_path, script)
    agent.tools = tools_mod.enabled_tools(Settings(tools=["fake_search", "note_to_self"]))
    await agent.tick("test")
    assert len(backend.calls) == 2
    second = backend.calls[1]["messages"]
    assert [m["role"] for m in second] == ["user", "assistant", "tool"]
    assert second[1]["raw"] == "RAW1"
    assert second[2]["results"][0]["id"] == "c1" and "cats are great" in second[2]["results"][0]["content"]
    assert [m["text"] for m in st.memories("diary")] == ["cats rule"]
    assert st.usage_today()["calls"] == 2 and agent.ticks == 1


@pytest.mark.asyncio
async def test_no_followup_means_single_call(tmp_path):
    s, st, backend, agent = make(tmp_path, [LLMResponse("", [ToolCall("1", "rest", {})], Usage(1, 1))])
    await agent.tick("test")
    assert len(backend.calls) == 1


@pytest.mark.asyncio
async def test_call_cap_defers_to_next_tick(tmp_path):
    loop_forever = [LLMResponse("", [ToolCall(f"c{i}", "fake_search", {})], Usage(1, 1)) for i in range(10)]
    s, st, backend, agent = make(tmp_path, loop_forever, max_calls_per_tick=2)
    agent.tools = tools_mod.enabled_tools(Settings(tools=["fake_search"]))
    await agent.tick("test")
    assert len(backend.calls) == 2
    assert agent._wake.is_set()  # asked for an early tick to digest the last result


@pytest.mark.asyncio
async def test_budget_stops_midtick(tmp_path):
    script = [LLMResponse("", [ToolCall("c1", "fake_search", {})], Usage(40, 40)),
              LLMResponse("", [], Usage(1, 1))]
    s, st, backend, agent = make(tmp_path, script, daily_token_budget=50)
    agent.tools = tools_mod.enabled_tools(Settings(tools=["fake_search"]))
    await agent.tick("test")
    assert len(backend.calls) == 1
    assert any(e["kind"] == "budget_exceeded" for e in st.events(10))


@pytest.mark.asyncio
async def test_tool_error_is_returned_to_model(tmp_path):
    script = [LLMResponse("", [ToolCall("c1", "nope", {})], Usage(1, 1)), LLMResponse("ok", [], Usage(1, 1))]
    s, st, backend, agent = make(tmp_path, script)
    await agent.tick("test")
    res = backend.calls[1]["messages"][2]["results"][0]
    assert res["is_error"] and "unknown" in res["content"]


def test_message_translation():
    from app.llm.anthropic_backend import _to_api as a_api
    from app.llm.openai_compat import _to_api as o_api
    asst = {"role": "assistant", "content": "hm", "tool_calls": [ToolCall("c1", "eat", {"x": 1})], "raw": None}
    tool = {"role": "tool", "results": [{"id": "c1", "name": "eat", "content": "ok", "is_error": True}]}
    assert a_api(asst)["content"][1] == {"type": "tool_use", "id": "c1", "name": "eat", "input": {"x": 1}}
    assert a_api({**asst, "raw": ["BLOCKS"]})["content"] == ["BLOCKS"]
    assert a_api(tool) == {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "c1", "content": "ok", "is_error": True}]}
    assert o_api(asst)[0]["tool_calls"][0]["function"] == {"name": "eat", "arguments": '{"x": 1}'}
    assert o_api(tool) == [{"role": "tool", "tool_call_id": "c1", "content": "ok"}]


def test_old_db_gets_description_column(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    db = sqlite3.connect(path)
    db.executescript("""CREATE TABLE agent (id INTEGER PRIMARY KEY, hunger REAL, energy REAL, mood TEXT,
      location TEXT, activity TEXT, hunger_alerted INTEGER, energy_alerted INTEGER, updated_at REAL);
      INSERT INTO agent VALUES (1, .2, .9, 'curious', 'workshop', 'idle', 0, 0, 0);""")
    db.commit(); db.close()
    st = State(Settings(), path)
    assert st.agent()["description"] == ""


@pytest.mark.asyncio
async def test_say_tool_replies_to_visitor(tmp_path):
    s, st, backend, agent = make(tmp_path, [LLMResponse("", [ToolCall("1", "say", {"text": "Hello!"})], Usage(1, 1))])
    agent.tools = tools_mod.enabled_tools(Settings(tools=["say"]))
    mid = st.add_inbox("hi")
    await agent.tick("test")
    evs = st.events(20)
    assert {"kind": "say", "to": [mid], "text": "Hello!"} in [{"kind": e["kind"], **e["data"]} for e in evs]
    assert any(e["kind"] == "inbox_read" and e["data"]["ids"] == [mid] for e in evs)


@pytest.mark.asyncio
async def test_words_alongside_a_say_are_the_agents_own_not_a_second_reply(tmp_path):
    """Found on Ashfall (2026-11-18): an agent answering with `say` and closing its turn in its own words ("I've answered Wren...")
    had those words logged as a second reply, so the feed showed it speaking twice. Plain text is a reply only without a `say`."""
    said = LLMResponse("I've answered them and I'm getting on.", [ToolCall("1", "say", {"text": "Hello!"})], Usage(1, 1))
    plain = LLMResponse("Hi there.", [], Usage(1, 1))
    s, st, backend, agent = make(tmp_path, [said, plain])
    agent.tools = tools_mod.enabled_tools(Settings(tools=["say"]))
    st.add_inbox("hi")
    await agent.tick("test")
    assert [e["data"]["text"] for e in st.events(20) if e["kind"] == "say"] == ["Hello!"]
    mid = st.add_inbox("still there?")
    await agent.tick("test")
    assert [(e["data"]["text"], e["data"]["to"]) for e in st.events(20) if e["kind"] == "say"][0] == ("Hi there.", [mid])   # no say: the words are the reply



# --- an agent's closing words beside another agent's message are narration, not a reply (issue #3) -----------
def _record_replies(agent):
    sent = []

    async def route_reply(text, inbox_ids):
        sent.append((text, list(inbox_ids)))
        return 0
    agent.outreach.route_reply = route_reply
    return sent


def _says(st):
    return [(e["data"]["text"], e["data"]["to"]) for e in st.events(50) if e["kind"] == "say"]


def _tick_texts(st):
    return [e["data"].get("text") for e in st.events(50) if e["kind"] == "tick"]


@pytest.mark.asyncio
async def test_closing_words_beside_an_agents_spoken_message_are_narration_not_a_say(tmp_path):
    """C1: plain text, no `say`, and only another agent's in-person message waiting: no say logged, nothing routed."""
    s, st, backend, agent = make(tmp_path, [LLMResponse("I nod and get back to sorting the shelf.", [], Usage(1, 1))])
    agent.tools["say"] = tools_mod.REGISTRY["say"]
    sent = _record_replies(agent)
    agent.receive("Morning. Busy day?", "Wren", source="agent", wake=False)
    await agent.tick("test")
    assert _says(st) == []
    assert sent == []                                                                    # route_reply not called at all
    assert "I nod and get back to sorting the shelf." in _tick_texts(st)


@pytest.mark.asyncio
async def test_closing_words_beside_an_agents_letter_are_narration_not_a_say(tmp_path):
    """C2: the same for a letter from another agent (source "letter")."""
    s, st, backend, agent = make(tmp_path, [LLMResponse("I fold the letter and set it aside for later.", [], Usage(1, 1))])
    agent.tools["say"] = tools_mod.REGISTRY["say"]
    sent = _record_replies(agent)
    agent.receive("Dear friend, I hope this finds you well.", "Ivo", source="letter", wake=False)
    await agent.tick("test")
    assert _says(st) == []
    assert sent == []                                                                    # route_reply not called at all
    assert "I fold the letter and set it aside for later." in _tick_texts(st)


@pytest.mark.asyncio
@pytest.mark.parametrize("visitor_source", ["web", "matrix"])
async def test_plain_text_with_a_mixed_inbox_answers_only_the_visitors(tmp_path, visitor_source):
    """C3: a visitor's message beside an agent's: the plain text is one say to the visitor only, routed to the visitor only."""
    s, st, backend, agent = make(tmp_path, [LLMResponse("Hello, good to hear from you.", [], Usage(1, 1))])
    agent.tools["say"] = tools_mod.REGISTRY["say"]
    sent = _record_replies(agent)
    vid = agent.receive("hi, are you around?", "Morgan", source=visitor_source, wake=False)
    agent.receive("Morning. Busy day?", "Wren", source="agent", wake=False)
    agent.receive("Dear friend, a short note.", "Ivo", source="letter", wake=False)
    await agent.tick("test")
    assert _says(st) == [("Hello, good to hear from you.", [vid])]
    assert sent == [("Hello, good to hear from you.", [vid])]


@pytest.mark.asyncio
async def test_narration_beside_an_agents_message_does_not_count_toward_the_repeat_check(tmp_path):
    """C4: after narration beside an agent's message, a later `say` of the same words is logged, not refused."""
    words = "Let me think about that for a while."
    s, st, backend, agent = make(tmp_path, [LLMResponse(words, [], Usage(1, 1)),
                                            LLMResponse("", [ToolCall("1", "say", {"text": words})], Usage(1, 1))])
    agent.tools["say"] = tools_mod.REGISTRY["say"]
    _record_replies(agent)
    agent.receive("Morning. Busy day?", "Wren", source="agent", wake=False)
    await agent.tick("test")
    before = [t for t, _ in _says(st)].count(words)
    await agent.tick("test")
    assert not any("you said that a moment ago" in str(e["data"]) for e in st.events(50))
    assert [t for t, _ in _says(st)].count(words) == before + 1                          # the later say is logged


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["agent", "letter"])
async def test_an_agents_message_that_got_only_narration_gets_a_second_chance(tmp_path, source):
    """C5: narration is not an answer, so the agent's message is put back once (offers == 1), as any unanswered message."""
    s, st, backend, agent = make(tmp_path, [LLMResponse("I hum to myself and keep working.", [], Usage(1, 1))])
    agent.tools["say"] = tools_mod.REGISTRY["say"]
    _record_replies(agent)
    mid = agent.receive("Are you coming by later?", "Wren", source=source, wake=False)
    await agent.tick("test")
    pending = st.pending_inbox()
    assert [m["id"] for m in pending] == [mid]
    assert pending[0]["offers"] == 1


# --- C8: another agent's put-back message is not shown as a visitor's, nor told to use `say` (issue #3) --------
_VISITOR_HEADER = "A visitor wrote earlier and you haven't answered"
_HOW_TO_ANSWER = {"agent": 'answer with say(to="Wren")', "letter": "write_letter to answer"}


def _block_of(prompt, text):
    """The header a message line sits under (the nearest line above it that is not a listed item) and the lines of its entry
    (the message line and any indented continuation up to the next item or header)."""
    lines = prompt.splitlines()
    (i,) = [n for n, line in enumerate(lines) if text in line]
    h = i - 1
    while h >= 0 and (lines[h].lstrip().startswith("-") or lines[h].startswith(" ")):
        h -= 1
    j = i + 1
    while j < len(lines) and lines[j].startswith(" ") and not lines[j].lstrip().startswith("-"):
        j += 1
    return (lines[h] if h >= 0 else ""), "\n".join(lines[i:j])


async def _put_back_then_shown(tmp_path, *messages):
    """A turn that answers nobody (a tool, no words, so no visitor gets a plain-text reply either) puts each message back once
    (offers == 1); returns the next turn's prompt."""
    s, st, backend, agent = make(tmp_path, [_calls(("rest", {})), _calls(("rest", {}))])
    agent.tools["say"] = tools_mod.REGISTRY["say"]
    _record_replies(agent)
    for text, sender, source in messages:
        agent.receive(text, sender, source=source, wake=False)
    await agent.tick("test")
    assert sorted(m["offers"] for m in st.pending_inbox()) == [1] * len(messages)       # all put back once
    await agent.tick("test")
    return backend.calls[-1]["messages"][0]["content"]


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["agent", "letter"], ids=["said-in-person", "letter"])
async def test_an_agents_put_back_message_is_not_shown_under_the_visitor_header(tmp_path, source):
    """C8: another agent's message put back by the second chance is shown on the next turn under a header that neither tells the
    agent to use `say` nor calls it a visitor, and its own line still says how to answer."""
    p = await _put_back_then_shown(tmp_path, ("Are you coming by later?", "Wren", source))
    header, entry = _block_of(p, "Are you coming by later?")
    assert _VISITOR_HEADER not in p, p                                                   # only an agent's message is back
    assert header.strip(), p                                                             # it sits under a header of its own
    assert "use `say`" not in header and "visitor" not in header.lower(), header
    assert _HOW_TO_ANSWER[source] in entry, entry                                        # and still says how to answer


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["agent", "letter"], ids=["said-in-person", "letter"])
async def test_put_back_visitor_and_agent_messages_each_sit_under_their_own_header(tmp_path, source):
    """C8 mixed: a visitor's put-back message keeps the visitor header; another agent's put-back message is under a different
    header that neither tells the agent to use `say` nor calls it a visitor."""
    p = await _put_back_then_shown(tmp_path, ("hi, are you around?", "Morgan", "matrix"),
                                   ("Are you coming by later?", "Wren", source))
    v_header, _ = _block_of(p, "hi, are you around?")
    a_header, entry = _block_of(p, "Are you coming by later?")
    assert _VISITOR_HEADER in v_header, p                                                # the visitor keeps its header
    assert a_header != v_header and a_header.strip(), p                                  # the agent's message has another
    assert "use `say`" not in a_header and "visitor" not in a_header.lower(), a_header
    assert _HOW_TO_ANSWER[source] in entry, entry


# --- C7: an agent's message answered with say(to=them) or write_letter to them is answered, not put back (issue #3) --------
@pytest.fixture
def met_agents(tmp_path):
    """The two-agent test world plus a third agent (Tam), all at the same place and met; talk scenes off, so the plain path runs."""
    import json
    import os
    from app import loop, others, world_pack as W
    from tests.test_agents import two
    os.makedirs(tmp_path / "data")
    d = two(tmp_path)
    spec = json.loads((d / "world.json").read_text())
    spec["agents"].append({"key": "tam", "name": "Tam", "pronoun": "they", "kind": "a trader"})
    (d / "world.json").write_text(json.dumps(spec))
    s = Settings(world_pack=str(d), db_path=str(tmp_path / "data" / "agent.db"), persona_path="/x", pacing="manual",
                 tools=["say", "write_letter", "go_to"], talk_scenes="off", reflect_hour=99, min_tick_interval=0)
    w = loop.build(s, FakeBackend())
    for a in w.agents:
        a.state.update_agent(location="ruins")
    for a in w.agents:
        with a.acting():
            others.seen(a.state)                                            # they have all met
    yield w
    W.set_active(W.load(Settings()))


def _message_from(sender, receiver, source, text):
    """Another agent's message, the way it really arrives: said in person (source "agent") or a letter by the world's post."""
    from app import others
    with sender.acting():
        if source == "agent":
            others.say(sender.state, receiver, text)
        else:
            others.post(sender.state, receiver, text, None)
    if source == "letter":
        others.deliver(time.time() + 99 * 3600)
    (msg,) = [m for m in receiver.state.pending_inbox() if m["text"] == text]
    assert (msg["sender"], msg["source"]) == (sender.identity.name, source)
    return msg["id"]


def _answer(source, to, text, narration=""):
    """A turn answering `to` the way the source calls for: say(to=...) in person, write_letter for a letter."""
    call = ToolCall("1", "say", {"text": text, "to": to}) if source == "agent" else ToolCall("1", "write_letter", {"to": to, "text": text})
    return LLMResponse(narration, [call], Usage(1, 1))


def _answered(agent, source, to):
    """The answer the tool logged: a say with to_name, or a letter_sent with to."""
    if source == "agent":
        return [e["data"]["text"] for e in agent.state.events(50) if e["kind"] == "say" and e["data"].get("to_name") == to]
    return [e["data"]["text"] for e in agent.state.events(50) if e["kind"] == "letter_sent" and e["data"].get("to") == to]


@pytest.mark.asyncio
@pytest.mark.parametrize("narration", ["", "I set the matter aside and get on with the day."], ids=["no-narration", "with-narration"])
@pytest.mark.parametrize("source", ["agent", "letter"], ids=["said-in-person", "letter"])
async def test_an_agents_message_answered_with_the_tool_for_it_is_not_put_back(met_agents, source, narration):
    """C7: a letter from another agent answered with write_letter to them, or words said in person answered with say(to=them), is
    answered: not put back (not pending, no offer counted) and no wake asked for it, whether or not the turn also ends in narration."""
    wren, ivo, _ = met_agents.agents
    mid = _message_from(ivo, wren, source, "Are you coming by later?")
    wren.backend.script = [_answer(source, "Ivo", "Yes, before dark.", narration)]
    wren._wake.clear()
    with wren.acting():
        await wren.tick("event")
    assert _answered(wren, source, "Ivo") == ["Yes, before dark."]                     # the tool really answered Ivo
    assert mid not in [m["id"] for m in wren.state.pending_inbox()]                    # answered: not put back
    assert not wren._wake.is_set()                                                     # and no second chance asked for


@pytest.mark.asyncio
@pytest.mark.parametrize("source", ["agent", "letter"], ids=["said-in-person", "letter"])
async def test_answering_a_different_agent_does_not_answer_an_agents_message(met_agents, source):
    """C7 bound: Ivo's message is still put back once when the turn only answered Tam (answering Tam is not answering Ivo)."""
    wren, ivo, tam = met_agents.agents
    mid = _message_from(ivo, wren, source, "Are you coming by later?")
    wren.backend.script = [_answer(source, "Tam", "Yes, before dark.")]
    wren._wake.clear()
    with wren.acting():
        await wren.tick("event")
    assert _answered(wren, source, "Tam") == ["Yes, before dark."]                     # the tool really answered Tam
    pending = wren.state.pending_inbox()
    assert [m["id"] for m in pending] == [mid] and pending[0]["offers"] == 1           # Ivo's message is back, once
    assert wren._wake.is_set()


# --- journal ---------------------------------------------------------------
@pytest.mark.asyncio
async def test_sections_shown_in_perception_and_resolvable(tmp_path):
    script = [
        LLMResponse("", [ToolCall("1", "note_to_self", {"section": "wishlist", "text": "a brass key"}),
                         ToolCall("2", "note_to_self", {"section": "ambitions", "text": "build a clock"}),
                         ToolCall("3", "note_to_self", {"section": "diary", "text": "good day"})], Usage(1, 1)),
        LLMResponse("", [ToolCall("4", "resolve_note", {"id": 1, "outcome": "found one!"})], Usage(1, 1)),
        LLMResponse("", [], Usage(1, 1)),
    ]
    s, st, backend, agent = make(tmp_path, script)
    await agent.tick("one")
    await agent.tick("two")
    await agent.tick("three")
    p2 = backend.calls[1]["messages"][0]["content"]
    assert "#1 a brass key" in p2 and "#2 build a clock" in p2 and "#3 good day" in p2
    p3 = backend.calls[2]["messages"][0]["content"]
    wishlist_block = p3.split("Your wishlist (open):")[1].split("Your ambitions")[0]
    assert "a brass key" not in wishlist_block and "what do you want" in wishlist_block  # crossed off
    assert st.memories("wishlist")[0]["status"] == "done"


@pytest.mark.asyncio
async def test_bad_section_and_resolve_errors_are_reported(tmp_path):
    s, st, _, agent = make(tmp_path)
    r = await tools_mod.REGISTRY["note_to_self"][1](agent.ctx, {"section": "gossip", "text": "x"})
    assert r.text.startswith("error") and r.followup
    st.add_memory("dear diary", "diary")
    r = await tools_mod.REGISTRY["resolve_note"][1](agent.ctx, {"id": 1})
    assert "only todo/wishlist/ambitions" in r.text
    r = await tools_mod.REGISTRY["resolve_note"][1](agent.ctx, {"id": 99})
    assert "no note #99" in r.text


def test_old_memories_table_migrates(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    db = sqlite3.connect(path)
    db.executescript("CREATE TABLE memories (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, text TEXT NOT NULL);"
                     "INSERT INTO memories (ts, text) VALUES (1, 'old note');")
    db.commit(); db.close()
    st = State(Settings(), path)
    m = st.memories()[0]
    assert (m["text"], m["section"], m["status"]) == ("old note", "diary", "open")


@pytest.mark.asyncio
async def test_todo_section(tmp_path):
    script = [LLMResponse("", [ToolCall("1", "note_to_self", {"section": "todo", "text": "oil the hinges"})], Usage(1, 1)),
              LLMResponse("", [ToolCall("2", "resolve_note", {"id": 1, "outcome": "squeak gone"})], Usage(1, 1)),
              LLMResponse("", [], Usage(1, 1))]
    s, st, backend, agent = make(tmp_path, script)
    for r in "abc":
        await agent.tick(r)
    assert "To-do list (open):\n- #1 oil the hinges" in backend.calls[1]["messages"][0]["content"].replace("Your to-do list", "To-do list")
    todo_block = backend.calls[2]["messages"][0]["content"].split("Your to-do list (open):")[1].split("Your wishlist")[0]
    assert "oil the hinges" not in todo_block
    assert st.memories("todo")[0]["outcome"] == "squeak gone"


# --- note guards -----------------------------------------------------------
async def _note(agent, section, text):
    return (await tools_mod.REGISTRY["note_to_self"][1](agent.ctx, {"section": section, "text": text})).text


@pytest.mark.asyncio
async def test_note_guards(tmp_path):
    s, st, _, agent = make(tmp_path)
    assert "numbers" in await _note(agent, "diary", "Woke to the timer, hunger 0.22, energy 0.89. Still working.")
    assert await _note(agent, "diary", "Found out how escapements work and it changed my plan.") == "wrote in diary"
    # no rate limit: a second, genuinely different entry right away is fine
    assert await _note(agent, "diary", "Morgan stopped by and we talked about birds.") == "wrote in diary"
    assert "too close" in await _note(agent, "diary", "Morgan stopped by and we talked about birds!")
    await _note(agent, "todo", "Oil the clock hinges tomorrow")
    assert "too close" in await _note(agent, "todo", "Oil the clock hinges tomorrow!")


@pytest.mark.asyncio
async def test_reworded_todos_are_steered_to_edit_note(tmp_path):
    s, st, _, agent = make(tmp_path)
    # real examples: the same task restated in new words, which edit distance alone let through
    first = "Plots 1-3 are still empty; ask Morgan for tomato seeds on his next visit, and keep the gear train tick check for after rest."
    assert await _note(agent, "todo", first) == "wrote in todo"
    r = await _note(agent, "todo", "Ask Morgan for tomato seeds on his next visit so plots 1-3 can be replanted.")
    assert "about the same thing as your open todo #1" in r and "edit_note #1" in r
    # a genuinely different task sharing a word or two is fine
    assert await _note(agent, "todo", "Oil the gear clock hinges before the frame goes in.") == "wrote in todo"
    assert await _note(agent, "todo", "Write Morgan a letter about the pendulum.") == "wrote in todo"
    # once resolved it no longer blocks a fresh one; the diary is exempt (entries naturally share words)
    st.resolve_memory(1, "done")
    assert await _note(agent, "todo", "Ask Morgan for tomato seeds so plots can be replanted again.") == "wrote in todo"
    assert await _note(agent, "diary", "Morgan brought tomato seeds and the plots are planted again.") == "wrote in diary"
    assert await _note(agent, "diary", "I spent the whole afternoon pressing seeds into the plots, thinking about tomato vines and Morgan.") == "wrote in diary"


@pytest.mark.asyncio
async def test_set_activity_restating_the_same_thing_is_a_no_op(tmp_path):
    s, st, _, agent = make(tmp_path)
    act = lambda **a: tools_mod.REGISTRY["set_activity"][1](agent.ctx, a)  # noqa: E731
    r = await act(activity="tinkering", description="Filing the pallets of the escape wheel.")
    assert r.text == "now tinkering" and not r.noop
    r = await act(activity="tinkering", description="Filing the pallets of the escape wheel.")
    assert r.noop and "no change" in r.text
    assert (await act(activity="Tinkering")).noop                        # same label, nothing added
    assert (await act(activity="tinkering", description="Filing the pallets of the escape wheel!")).noop
    r = await act(activity="tinkering", description="Easing a burr off the train pivot.")
    assert not r.noop and st.agent()["description"] == "Easing a burr off the train pivot."
    r = await act(activity="tinkering", description="Easing a burr off the train pivot.", mood="hopeful")
    assert not r.noop and st.agent()["mood"] == "hopeful"                # a new mood is a change


@pytest.mark.asyncio
async def test_noop_tool_calls_stay_out_of_the_feed_and_perception(tmp_path):
    s, st, backend, agent = make(tmp_path, [LLMResponse("", [ToolCall("1", "set_activity", {"activity": "tinkering", "description": "Filing."})], Usage(1, 1)),
                                            LLMResponse("", [ToolCall("2", "set_activity", {"activity": "tinkering", "description": "Filing."})], Usage(1, 1))])
    await agent.tick("test")
    await agent.tick("test")
    tool_events = [e["data"] for e in st.events(20) if e["kind"] == "tool"]
    assert [bool(d.get("noop")) for d in reversed(tool_events)] == [False, True]
    assert "-> no change" not in agent._perception("test", [])


def test_archived_hidden_unless_asked(tmp_path):
    s, st, *_ = make(tmp_path)
    a = st.add_memory("keep me"); b = st.add_memory("hide me")
    st.db.execute("UPDATE memories SET status = 'archived' WHERE id = ?", (b,)); st.db.commit()
    assert [m["id"] for m in st.memories("diary")] == [a]
    assert [m["id"] for m in st.memories("diary", status="archived")] == [b]


# --- belongings & garden ----------------------------------------------------
def reg(name):
    return tools_mod.REGISTRY[name][1]


@pytest.mark.asyncio
async def test_starter_seeds_once_only(tmp_path):
    s, st, *_ = make(tmp_path)
    assert {i["name"] for i in st.items()} == {"tomato seeds", "carrot seeds"}
    st.take_item(st.find_item("tomato")[0]["id"], 3)  # used them all up
    st2 = State(s)  # "restart"
    assert [i["name"] for i in st2.items()] == ["carrot seeds"]


def test_items_stack_and_fuzzy_find(tmp_path):
    s, st, *_ = make(tmp_path)
    st.add_item("Tiny Needle File", 1, "tool")
    again = st.add_item("tiny needle file", 1, "tool")
    assert again["qty"] == 2 and len([i for i in st.items() if "file" in i["name"].lower()]) == 1
    assert st.find_item("needle file")[0]["name"] == "Tiny Needle File"
    assert st.find_item("seeds")[0] is None  # ambiguous: tomato + carrot
    assert "you don't have" in st.find_item("anvil")[1]
    with pytest.raises(ValueError):
        st.add_item("x", 1, "weapon")


@pytest.mark.asyncio
async def test_use_item_consumes_materials_not_tools(tmp_path):
    s, st, _, agent = make(tmp_path)
    st.add_item("brass", 3, "material"); st.add_item("needle file", 1, "tool")
    assert "2 left" in (await reg("use_item")(agent.ctx, {"item": "brass", "purpose": "anchor"})).text
    assert "keep it" in (await reg("use_item")(agent.ctx, {"item": "file", "purpose": "filing"})).text
    assert st.find_item("file")[0]["qty"] == 1
    assert "only have 2" in (await reg("use_item")(agent.ctx, {"item": "brass", "purpose": "x", "quantity": 5})).text
    assert (await reg("use_item")(agent.ctx, {"item": "carrot seeds", "purpose": "x"})).text == \
        "error: carrot seeds aren't used with use_item; look for the tool that takes them"


@pytest.mark.asyncio
async def test_use_item_on_a_tomato_for_its_seeds_gives_seed_packets(tmp_path):
    s, st, _, agent = make(tmp_path)
    st.add_item("tomatoes", 2, "food")
    r = await reg("use_item")(agent.ctx, {"item": "tomatoes", "purpose": "scoop out a few seeds to save"})
    assert "tomato seeds" in r.text and not r.text.startswith("error") and st.find_item("tomatoes")[0]["qty"] == 1
    seeds = st.find_item("tomato seeds")[0]
    assert seeds["qty"] == 5 and seeds["kind"] == "seed" and seeds["attrs"]["crop"] == "tomatoes"  # 3 starter + 2
    assert "eat tool" in (await reg("use_item")(agent.ctx, {"item": "tomatoes", "purpose": "snack"})).text
    assert st.find_item("tomatoes")[0]["qty"] == 1
    st.add_item("bread", 1, "food")
    assert "eat tool" in (await reg("use_item")(agent.ctx, {"item": "bread", "purpose": "get its seeds"})).text
    st.add_item("carrots", 1, "food")
    await reg("use_item")(agent.ctx, {"item": "carrot", "purpose": "Save the SEEDS"})
    assert st.find_item("carrot seeds")[0]["qty"] == 5 and st.find_item("carrots")[0] is None


@pytest.mark.asyncio
async def test_seeds_can_be_saved_from_a_crop_the_world_did_not_start_with(tmp_path):
    """Found in Pip's world: Pip grew peas from pea seeds it got later, and scooping seeds out of the peas was refused ("food is eaten
    with the eat tool"), though planting's own error suggests doing exactly that. The seed comes from the agent's own seed of that crop."""
    s, st, _, agent = make(tmp_path)
    st.add_item("pea seeds", 1, "seed", "a twist of paper holding pea seeds", {"crop": "peas", "grow_minutes": 900})
    st.add_item("peas", 3, "food")
    r = await reg("use_item")(agent.ctx, {"item": "peas", "purpose": "scoop out seeds to plant again"})
    assert r.text == "scooped 2 pea seeds out of one of your peas and set them aside"
    seeds = st.find_item("pea seeds")[0]
    assert seeds["qty"] == 3 and seeds["attrs"]["crop"] == "peas" and seeds["attrs"]["grow_minutes"] == 900
    assert st.find_item("peas")[0]["qty"] == 2


@pytest.mark.asyncio
async def test_seeds_can_be_saved_from_a_crop_whose_seed_the_world_has_to_find(tmp_path):
    """With none of that seed left (all planted), the seed is the one the world's finds know by that crop."""
    s, st, _, agent = make(tmp_path)
    st.add_item("sunflowers", 1, "food")
    r = await reg("use_item")(agent.ctx, {"item": "sunflowers", "purpose": "save the seeds"})
    assert r.text == "scooped 2 sunflower seeds out of one of your sunflowers and set them aside"
    assert st.find_item("sunflower seeds")[0]["attrs"]["grow_minutes"] == 2160 and st.find_item("sunflowers")[0] is None


@pytest.mark.asyncio
async def test_perception_shows_belongings_and_what_modules_show(tmp_path):
    from tests.test_garden import garden
    s, st, backend, agent = make(tmp_path)
    agent.tools = tools_mod.enabled_tools(Settings(tools=["use_item", "eat"]))
    garden(st)
    st.update_module(M.live_named(st, "garden")["id"], standing={"title": "Your garden", "lines": ["plot 1: tomatoes are RIPE - harvest them"],
                                                                "ready": True})
    await agent.tick("event")
    p = backend.calls[0]["messages"][0]["content"]
    assert "Your belongings:" in p and "carrot seeds x3 (seed)" in p
    assert "Your garden:\n- plot 1: tomatoes are RIPE - harvest them" in p


# --- diary moments -----------------------------------------------------------
def prompt_of(backend, i=-1):
    return backend.calls[i]["messages"][0]["content"]


@pytest.mark.asyncio
async def test_moments_offered_then_cleared_by_a_diary_entry(tmp_path):
    s, st, backend, agent = make(tmp_path)
    await agent.tick("quiet")
    assert "this happened:" not in prompt_of(backend)  # ordinary tick: nothing notable
    st.log("inbox", id=1, text="Did you find the file?")
    st.log("gift", sender="Morgan", item="tiny needle file", qty=1, item_kind="tool")
    st.log("module", name="garden", text="Your carrots in plot 2 ripened", moment="ripe")
    await agent.tick("event")
    full = prompt_of(backend)
    p = full.split("this happened:")[1]
    assert full.rstrip().endswith("skip it.")  # the ask is the last thing in the prompt
    assert "Morgan gave you 1 x tiny needle file" in p and "Your carrots in plot 2 ripened" in p
    assert "A visitor came by and talked with you (1 message;" in p
    assert "Did you find the file" not in p  # visitor text must not be quoted back at Pip
    st.add_memory("Morgan brought me a file. It meant a lot.", "diary")
    await agent.tick("later")
    assert "this happened:" not in prompt_of(backend)  # writing a diary entry clears them


@pytest.mark.asyncio
async def test_moments_expire_after_a_few_showings(tmp_path):
    s, st, backend, agent = make(tmp_path, moment_showings=2)
    st.log("inbox", id=1, text="hello there")
    for _ in range(3):
        await agent.tick("t")
    shown = ["this happened:" in backend.calls[i]["messages"][0]["content"] for i in range(3)]
    assert shown == [True, True, False]


@pytest.mark.asyncio
async def test_the_diary_is_written_at_home_and_its_moments_wait_for_it(tmp_path):
    """The owner (2026-11-18): away from home most diary entries were running commentary on what the agent was doing. The diary is
    written at home; to-dos, wishes and the rest can be jotted anywhere; what happened while out is offered for the diary once home."""
    from app import places, tools as T
    s, st, backend, agent = make(tmp_path)
    ctx = agent.ctx
    st.update_agent(location="ruins")
    r = await T.REGISTRY["note_to_self"][1](ctx, {"section": "diary", "text": "Out in the ruins and it is grey."})
    assert r.text == ("not written: you write your diary at home. Jot a to-do or something learned now if it can't wait, and write "
                      "the day up when you're back") and r.followup and st.memories("diary") == []
    for section in ("todo", "learned", "wishlist", "ambitions"):
        assert (await T.REGISTRY["note_to_self"][1](ctx, {"section": section, "text": f"a {section} jotted in the ruins"})).text == f"wrote in {section}"
    st.start_session(0, 0, 10, time.time() + 600, kind="walk", target=places.home_key())                 # on the road: not home yet
    st.update_agent(location=places.home_key())
    assert (await T.REGISTRY["note_to_self"][1](ctx, {"section": "diary", "text": "x"})).text.startswith("not written: you write your diary at home")
    st.end_session()
    st.log("gift", sender="Morgan", item="tiny needle file", qty=1, item_kind="tool")
    st.update_agent(location="ruins")
    await agent.tick("out")
    assert "this happened:" not in prompt_of(backend)                                                  # nothing offered while out
    st.update_agent(location=places.home_key())
    await agent.tick("home")
    assert "Morgan gave you 1 x tiny needle file" in prompt_of(backend)
    assert (await T.REGISTRY["note_to_self"][1](ctx, {"section": "diary", "text": "Home at last, with a file."})).text == "wrote in diary"


@pytest.mark.asyncio
async def test_a_trips_moments_are_offered_in_the_hour_after_getting_home(tmp_path):
    from app import places
    s, st, backend, agent = make(tmp_path, moment_window_minutes=60)
    st.update_agent(location=places.home_key())
    places.start_walk(st, s, "ruins")                                                                   # leaving home: the trip starts
    left = float(st.meta("left_home_at"))
    assert time.time() - 5 < left <= time.time()
    st.end_session()
    st.update_agent(location="ruins")
    places.start_walk(st, s, "flats")                                                                   # a second leg: not leaving home
    assert float(st.meta("left_home_at")) == left
    st.end_session()
    st.log("gift", sender="Morgan", item="old map", qty=1, item_kind="tool")
    st.db.execute("UPDATE events SET ts = ? WHERE kind = 'gift'", (time.time() - 3 * 3600,))                     # three hours ago, out
    st.set_meta(left_home_at=str(time.time() - 4 * 3600))
    st.update_agent(location=places.home_key())
    st.set_meta(arrived_at=str(time.time() - 120))                                                       # got home two minutes ago
    await agent.tick("home")
    assert "Morgan gave you 1 x old map" in prompt_of(backend)
    st.set_meta(arrived_at=str(time.time() - 2 * 3600))                                                  # home for two hours: the trip is old
    agent._moment_shown.clear()
    await agent.tick("later")
    assert "Morgan gave you 1 x old map" not in prompt_of(backend, -1)


@pytest.mark.asyncio
async def test_moments_cover_planting_harvest_and_finishing(tmp_path):
    s, st, backend, agent = make(tmp_path)
    st.log("tool", tool="plant", args={"seed": "tomato"}, result="planted tomato seeds in plot 1; tomatoes will be ready in about 60 min",
           first="planted something")                                    # a module's tool with a first: each use is a moment
    st.log("tool", tool="harvest", args={}, result="harvested 3 tomatoes from plot 1", first="harvested something")
    st.log("tool", tool="harvest", args={}, result="error: nothing", first="harvested something")
    st.log("tool", tool="resolve_note", args={"id": 4, "outcome": "it works"}, result="crossed off #4")
    st.log("tool", tool="set_activity", args={"activity": "filing"}, result="now filing")  # ordinary
    await agent.tick("t")
    p = prompt_of(backend).split("this happened:")[1]
    assert "Planted tomato seeds" in p and "Harvested 3 tomatoes" in p and "crossed off #4: it works" in p
    assert "now filing" not in p


# --- editing notes ----------------------------------------------------------
@pytest.mark.asyncio
async def test_edit_note_rules(tmp_path):
    s, st, _, agent = make(tmp_path)
    wish = st.add_memory("A small brass set of fine gears and a tiny file", "wishlist")
    diary = st.add_memory("Dear diary", "diary")
    edit = reg("edit_note")
    r = await edit(agent.ctx, {"id": wish, "text": "Some fine brass gears"})
    assert r.text.startswith(f"edited #{wish}") and "tiny file" in r.text  # old wording is reported
    m = st.memories("wishlist")[0]
    assert m["text"] == "Some fine brass gears" and m["edited_at"]
    assert "can't be changed" in (await edit(agent.ctx, {"id": diary, "text": "x"})).text
    assert "no note #99" in (await edit(agent.ctx, {"id": 99, "text": "x"})).text
    assert "stats' numbers" in (await edit(agent.ctx, {"id": wish, "text": "Gears, hunger 0.5"})).text
    st.resolve_memory(wish, "got them")
    assert "already done" in (await edit(agent.ctx, {"id": wish, "text": "again"})).text


def test_matching_wishes(tmp_path):
    s, st, *_ = make(tmp_path)
    w = st.add_memory("A small brass set of fine gears and a tiny file", "wishlist")
    st.add_memory("A telescope", "wishlist")
    assert [m["id"] for m in st.matching_wishes("tiny needle file")] == [w]
    assert [m["id"] for m in st.matching_wishes("spare brass")] == [w]
    assert st.matching_wishes("watering can") == []


def test_old_memories_table_gains_edited_at(tmp_path):
    import sqlite3
    path = str(tmp_path / "old.db")
    db = sqlite3.connect(path)
    db.executescript("CREATE TABLE memories (id INTEGER PRIMARY KEY AUTOINCREMENT, ts REAL NOT NULL, text TEXT NOT NULL);"
                     "INSERT INTO memories (ts, text) VALUES (1, 'old note');")
    db.commit(); db.close()
    assert State(Settings(), path).memories()[0]["edited_at"] is None


@pytest.mark.asyncio
async def test_wishlist_flags_received_items_until_edited(tmp_path):
    s, st, backend, agent = make(tmp_path)
    wish = st.add_memory("A small brass set of fine gears and a tiny file", "wishlist")
    await agent.tick("a")
    assert "since received" not in prompt_of(backend)  # nothing related owned yet
    time.sleep(0.01)
    st.add_item("tiny needle file", 1, "tool")
    st.add_item("watering can", 1, "tool")
    await agent.tick("b")
    p = prompt_of(backend)
    assert "you've since received: tiny needle file" in p and "watering" not in p.split("since received")[1].split("]")[0]
    st.edit_memory(wish, "Some fine brass gears")
    await agent.tick("c")
    assert "since received" not in prompt_of(backend)  # editing the wish acknowledges the gift


@pytest.mark.asyncio
async def test_timed_rest_sleeps_through_the_heartbeat(tmp_path):
    import time
    s, st, backend, agent = make(tmp_path, [LLMResponse("", [ToolCall("1", "rest", {"minutes": 90})], Usage(1, 1))])
    await agent.tick("test")
    assert st.agent()["activity"] == "resting"
    assert float(st.meta("rest_until")) - time.time() == pytest.approx(90 * 60, abs=5)
    agent.pacing.next_delay = lambda now, last: 1.0
    with pytest.raises(asyncio.TimeoutError):  # the 1 s heartbeat is stretched to the rest's end
        await asyncio.wait_for(agent._sleep(), timeout=0.3)
    st.update_agent(activity="tinkering")
    assert await asyncio.wait_for(agent._sleep(), timeout=3) == "timer"  # not resting any more


@pytest.mark.asyncio
async def test_rest_default_is_until_recovered_and_capped(tmp_path):
    import time
    s, st, backend, agent = make(tmp_path, [LLMResponse("", [ToolCall("1", "rest", {})], Usage(1, 1))])
    st.update_agent(energy=0.15)                                                             # tired, not exhausted (that dozes off: DESIGN-stamina.md)
    await agent.tick("test")
    mins = (float(st.meta("rest_until")) - time.time()) / 60
    assert mins == pytest.approx(min(240, 0.85 / 0.30 * 60), abs=1)                         # Pip's world rests at 0.30 an hour


# --- a message Pip read but didn't answer gets one more look ----------------------------------------------
def _calls(*names):
    return LLMResponse("", [ToolCall(str(i), n, a) for i, (n, a) in enumerate(names)], Usage(1, 1))


@pytest.mark.asyncio
async def test_an_unanswered_visitor_message_is_put_back_once_and_marked(tmp_path):
    s, st, backend, agent = make(tmp_path, [
        _calls(("note_to_self", {"section": "diary", "text": "Morgan wrote to me; I want to answer kindly soon."})),
        _calls(("say", {"text": "Hello Morgan! It works."})),
    ])
    agent.tools["say"] = tools_mod.REGISTRY["say"]
    i = agent.receive("Hey Pip, a new way to reach me!", "Morgan", source="matrix", conversation="$t")
    await agent.tick("event")
    assert st.pending_inbox()[0]["id"] == i and st.pending_inbox()[0]["offers"] == 1 and agent._wake.is_set()   # back, marked, and a wake asked for
    await agent.tick("event")
    p = backend.calls[-1]["messages"][0]["content"]
    assert "A visitor wrote earlier and you haven't answered" in p and "- Morgan (via matrix): Hey Pip, a new way to reach me!" in p
    assert "Inbox (visitors) - they only hear you" not in p
    assert st.pending_inbox() == []                                                       # answered: gone for good


@pytest.mark.asyncio
async def test_a_second_silence_is_respected_and_answered_and_gift_messages_are_not_retried(tmp_path):
    s, st, backend, agent = make(tmp_path, [_calls(("rest", {})), _calls(("rest", {})), _calls(("rest", {}))])
    agent.receive("anyone home?", "Jade")
    gift = st.add_inbox("Jade gave you 2 x string.", "Jade", gift=True)
    await agent.tick("event")                                                             # silence, once
    assert [m["id"] for m in st.pending_inbox()] != [gift] and gift not in [m["id"] for m in st.pending_inbox()]
    await agent.tick("event")                                                             # silence again
    assert st.pending_inbox() == []                                                       # respected: not offered a third time
    p = backend.calls[0]["messages"][0]["content"]
    assert "Inbox (visitors) - they only hear you if you use `say`:" in p and "- Jade: anyone home?" in p


@pytest.mark.asyncio
async def test_the_diary_moment_no_longer_claims_a_reply_that_never_happened(tmp_path):
    s, st, backend, agent = make(tmp_path, [_calls(("rest", {}))])
    agent.receive("hello there", "Morgan")
    await agent.tick("event")
    p = agent._perception("timer", [])
    assert "you haven't said anything back to them yet" in p and "you already replied" not in p
    st.log("say", text="hi!", to=[1])
    assert "you already replied, don't answer again" in agent._perception("timer", [])


# --- edges pinned by mutation testing ------------------------------------------------------------------------
def test_a_web_visitor_message_has_no_conversation(tmp_path):
    from tests.test_projects import make
    s, st, gm, agent = make(tmp_path)
    agent.receive("hello Pip", "Morgan")
    assert [r["conversation"] for r in st.db.execute("SELECT conversation FROM inbox")] == [""]


async def test_finish_work_waits_for_the_time_and_arrives_with_the_agents_rng(tmp_path):
    import random

    from app import invented_places as IP
    from tests.test_projects import make, report
    s, st, gm, agent = make(tmp_path)
    assert await agent.finish_work() is False                                     # nothing to finish
    st.start_session(0, 0, 10, time.time() + 60, kind="walk", target="woods")
    assert await agent.finish_work() is False and st.session()                    # not yet
    IP.accept(st, "Briar", "Go to Skerry.", {"place": "Skerry", "there": "a beach", "distance": "near"})
    gm.queue(report(kind="wild", description="A beach.",
                    loot=[{"name": f"thing {c}", "kind": "material", "tier": "common"} for c in "abc"]))
    agent.rng = random.Random(5)
    st.start_session(0, 0, 10, time.time() - 1, kind="walk", target="Skerry")
    assert await agent.finish_work() is True
    r = random.Random(5)
    assert [e[2] for e in st.place_row("Skerry")["loot"]] == [r.randint(15, 30) for _ in range(3)]


def test_the_seed_packet_for_a_crop_is_the_agents_own_seed_first():
    from app.world import seed_packet_for
    heirloom = {"name": "heirloom tomato seeds", "kind": "seed", "description": "saved from last year", "attrs": {"crop": "tomatoes"}}
    seedling = {"name": "tomato seedling", "kind": "plant", "description": "", "attrs": {"crop": "tomatoes"}}   # not a seed
    assert seed_packet_for("tomatoes", [seedling, heirloom]) == heirloom
    assert seed_packet_for("tomatoes", [seedling])["name"] == "tomato seeds"                     # else the world's starting seed
    nameless = {"name": "mystery seeds", "kind": "seed", "description": "", "attrs": {}}
    assert seed_packet_for("None", [nameless]) is None                                         # a seed naming no crop is no food's


# --- when the next tick is due (what /healthz judges "overdue" by) ---------------------------------------------------------
def test_pacing_says_when_its_next_wake_is_due(tmp_path):
    s = Settings(heartbeat_seconds=100, tick_seconds=50)
    assert HeartbeatEvents(s).due(950) == 1050 and FixedTick(s).due(980) == 1030
    assert Manual(s).due(950) is None


def test_the_next_tick_is_due_a_heartbeat_after_the_last(tmp_path):
    s, st, _, agent = make(tmp_path, heartbeat_seconds=300)
    agent.last_tick = agent.started + 10
    assert agent.next_due() == (agent.started + 310, "timer")


def test_before_its_first_tick_one_is_due_at_once(tmp_path):
    s, st, _, agent = make(tmp_path, heartbeat_seconds=300)
    assert agent.last_tick == 0 and agent.next_due() == (agent.started, "timer")


def test_a_manual_agent_has_no_tick_due(tmp_path):
    s, st, _, agent = make(tmp_path, pacing="manual")
    agent.last_tick = time.time()
    assert agent.next_due() == (None, "on_demand")


@pytest.mark.parametrize("why", ["asleep", "resting", "busy", "waiting"])
def test_what_holds_the_heartbeat_back_puts_the_next_tick_off(tmp_path, why):
    s, st, _, agent = make(tmp_path, heartbeat_seconds=300)
    agent.last_tick = now = time.time()
    later = now + 3 * 3600
    if why == "asleep":
        st.update_agent(activity="sleeping")
        st.set_meta(sleep_until=later)
    elif why == "resting":
        st.update_agent(activity="resting")
        st.set_meta(rest_until=str(later))
    elif why == "busy":
        st.start_session(0, 0, 180, later, kind="walk")
    else:
        st.update_agent(activity="watching")
        st.set_meta(wait_until=str(later), wait_label="watching")
    assert agent.next_due() == (later, why)
    st.end_session()
    st.update_agent(activity="idle")                              # nothing holds it any more: the heartbeat again
    assert agent.next_due() == (now + 300, "timer")


def test_a_hold_that_ends_before_the_heartbeat_changes_nothing(tmp_path):
    s, st, _, agent = make(tmp_path, heartbeat_seconds=300)
    agent.last_tick = now = time.time()
    st.update_agent(activity="sleeping")
    st.set_meta(sleep_until=now + 60)
    assert agent.next_due() == (now + 300, "timer")
    st.set_meta(sleep_until=now + 300)                            # one that ends just as the heartbeat is due: the heartbeat's
    assert agent.next_due() == (now + 300, "timer")


def test_in_a_talk_no_tick_is_due(tmp_path, monkeypatch):
    s, st, _, agent = make(tmp_path)
    agent.last_tick = time.time()
    monkeypatch.setattr(agent.world, "talking_with", lambda a: object())
    assert agent.next_due() == (None, "talking")


@pytest.mark.asyncio
async def test_a_tick_records_when_it_finished(tmp_path):
    s, st, backend, agent = make(tmp_path, [LLMResponse("hm", [], Usage(1, 1))])
    assert agent.last_tick_done == 0
    before = time.time()
    await agent.tick("test")
    assert before <= agent.last_tick <= agent.last_tick_done <= time.time()


@pytest.mark.asyncio
async def test_a_failed_tick_still_records_when_it_finished(tmp_path, monkeypatch):
    s, st, backend, agent = make(tmp_path)

    async def broken(reason):
        raise RuntimeError("boom")
    monkeypatch.setattr(agent, "_tick", broken)
    with pytest.raises(RuntimeError):
        await agent.tick("test")
    assert agent.last_tick_done > 0


@pytest.mark.asyncio
async def test_a_turn_says_which_of_its_messages_its_next_call_will_send_again(tmp_path):
    """What the agent sees opens every call of the turn, and each round of results is sent again by the round after: both are flagged for
    a backend that can keep them (docs/DESIGN-prompt-cache.md). The agent's own answer between them is not the end of anything."""
    script = [LLMResponse("searching", [ToolCall("c1", "fake_search", {})], Usage(10, 5)),
              LLMResponse("again", [ToolCall("c2", "fake_search", {})], Usage(10, 5)), LLMResponse("done")]
    s, st, backend, agent = make(tmp_path, script)
    agent.tools = tools_mod.enabled_tools(Settings(tools=["fake_search"]))
    await agent.tick("test")
    assert [(m["role"], m.get("cache", False)) for m in backend.calls[2]["messages"]] == [
        ("user", True), ("assistant", False), ("tool", True), ("assistant", False), ("tool", True)]
