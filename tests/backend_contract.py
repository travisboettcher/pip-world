"""The contract every LLM backend must satisfy (app/llm/base.py; the engine only ever sees these types).

A backend's test module subclasses BackendContract and provides a `harness` fixture: an adapter over that backend's (fake) vendor. The
real backends are driven through a mocked HTTP layer and answer from the fixture files in tests/fixtures/llm/<vendor>/, one per scenario:
nothing here touches the network. A backend is finished when it passes this suite.

Harness interface:
  backend                      the backend under test (an LLMBackend)
  answer(scenario) -> expect   the vendor's next answer is that scenario's; returns what the engine should then see:
                                 {"text", "tool_calls": [{"id", "name", "arguments"}], "usage": [input, output]}, or {"error": True}
                                 when the call must raise; None when the vendor has no such answer (the test is skipped)
  sent() -> dict               what the last request carried, in neutral terms: {"system", "max_tokens", "tools" (names),
                                 "replayed_calls" (ids of earlier tool calls sent back), "results" (ids the tool results answer),
                                 "images" (pictures sent with tool results)}

Scenarios: text, tool_call, tool_calls, text_and_tool, max_tokens, truncated_tool_call, refusal, arguments_not_object,
arguments_as_object, usage_missing, server_error, overloaded, rate_limited, unauthorized, unreachable, not_json, missing_fields.
"""
import pytest

from app.llm.base import LLMResponse, ToolCall, ToolSpec, assistant_message

SYSTEM = "You are a careful test subject."
TOOLS = [ToolSpec("say", "Say something.", {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}),
         ToolSpec("look", "Look around.", {"type": "object", "properties": {}})]
ASK = [{"role": "user", "content": "Anything to report?"}]
ERRORS = ("server_error", "overloaded", "rate_limited", "unauthorized", "unreachable", "not_json", "missing_fields")


def well_formed(resp) -> None:
    """The types the engine relies on, whatever the vendor sent."""
    assert isinstance(resp, LLMResponse)
    assert isinstance(resp.text, str) and resp.text == resp.text.strip()
    assert isinstance(resp.tool_calls, list)
    for c in resp.tool_calls:
        assert isinstance(c, ToolCall) and isinstance(c.id, str) and isinstance(c.name, str) and c.name
        assert isinstance(c.arguments, dict), f"tool call arguments must be a dict, got {type(c.arguments).__name__}"
    for n in (resp.usage.input_tokens, resp.usage.output_tokens):
        assert isinstance(n, int) and not isinstance(n, bool) and n >= 0


def seen(resp) -> dict:
    return {"text": resp.text, "tool_calls": [{"id": c.id, "name": c.name, "arguments": c.arguments} for c in resp.tool_calls],
            "usage": [resp.usage.input_tokens, resp.usage.output_tokens]}


class BackendContract:
    async def ask(self, harness, scenario, messages=ASK, max_tokens=256):
        expect = harness.answer(scenario)
        if expect is None:
            pytest.skip(f"{harness.backend.name} has no {scenario!r} answer")
        if expect.get("error"):
            return expect, None
        resp = await harness.backend.complete(SYSTEM, messages, TOOLS, max_tokens)
        well_formed(resp)
        assert seen(resp) == {k: expect[k] for k in ("text", "tool_calls", "usage")}
        return expect, resp

    def test_the_backend_names_itself_and_says_whether_it_sees_pictures(self, harness):
        assert isinstance(harness.backend.name, str) and harness.backend.name
        assert isinstance(harness.backend.vision, bool)

    @pytest.mark.asyncio
    async def test_a_text_reply(self, harness):
        expect, resp = await self.ask(harness, "text")
        assert resp.text and resp.tool_calls == []

    @pytest.mark.asyncio
    async def test_a_tool_call_arrives_with_its_arguments_parsed(self, harness):
        _, resp = await self.ask(harness, "tool_call")
        assert len(resp.tool_calls) == 1 and resp.tool_calls[0].id and resp.tool_calls[0].arguments

    @pytest.mark.asyncio
    async def test_several_tool_calls_keep_their_order_and_their_own_ids(self, harness):
        _, resp = await self.ask(harness, "tool_calls")
        ids = [c.id for c in resp.tool_calls]
        assert len(ids) >= 2 and all(ids) and len(set(ids)) == len(ids)

    @pytest.mark.asyncio
    async def test_words_beside_a_tool_call_are_kept(self, harness):
        _, resp = await self.ask(harness, "text_and_tool")
        assert resp.text and resp.tool_calls

    @pytest.mark.asyncio
    async def test_usage_is_counted_on_every_answer(self, harness):
        for scenario in ("text", "tool_call", "max_tokens", "refusal"):
            _, resp = await self.ask(harness, scenario)
            assert resp.usage.input_tokens > 0 and resp.usage.output_tokens >= 0, scenario

    @pytest.mark.asyncio
    async def test_a_reply_cut_off_at_max_tokens_keeps_what_arrived(self, harness):
        _, resp = await self.ask(harness, "max_tokens", max_tokens=8)
        assert resp.text and resp.usage.output_tokens > 0

    @pytest.mark.asyncio
    async def test_a_tool_call_cut_off_at_max_tokens_still_has_arguments_a_dict(self, harness):
        await self.ask(harness, "truncated_tool_call", max_tokens=8)          # well_formed: the arguments are a dict, never a string

    @pytest.mark.asyncio
    async def test_a_refusal_calls_no_tool_and_does_not_raise(self, harness):
        _, resp = await self.ask(harness, "refusal")
        assert resp.tool_calls == []

    @pytest.mark.asyncio
    async def test_arguments_that_are_not_an_object_become_empty(self, harness):
        _, resp = await self.ask(harness, "arguments_not_object")
        assert [c.arguments for c in resp.tool_calls] == [{}]

    @pytest.mark.asyncio
    async def test_arguments_sent_as_an_object_are_taken_as_they_are(self, harness):
        _, resp = await self.ask(harness, "arguments_as_object")
        assert resp.tool_calls and resp.tool_calls[0].arguments

    @pytest.mark.asyncio
    async def test_missing_usage_counts_as_zero(self, harness):
        _, resp = await self.ask(harness, "usage_missing")
        assert (resp.usage.input_tokens, resp.usage.output_tokens) == (0, 0)

    @pytest.mark.asyncio
    @pytest.mark.parametrize("scenario", ERRORS)
    async def test_a_failed_or_unreadable_answer_raises(self, harness, scenario):
        """The engine catches an exception from `complete` (a failed tick, a narrator fallback); a backend never turns a failure into an
        empty reply, which would read as the model choosing to say nothing."""
        expect = harness.answer(scenario)
        if expect is None:
            pytest.skip(f"{harness.backend.name} has no {scenario!r} answer")
        assert expect == {"error": True}
        with pytest.raises(Exception):
            await harness.backend.complete(SYSTEM, ASK, TOOLS, 64)

    @pytest.mark.asyncio
    async def test_the_request_carries_the_system_prompt_the_limit_and_the_tools(self, harness):
        await self.ask(harness, "text", max_tokens=321)
        sent = harness.sent()
        assert sent["system"] == SYSTEM and sent["max_tokens"] == 321 and sent["tools"] == ["say", "look"]
        assert sent["replayed_calls"] == [] and sent["results"] == []

    @pytest.mark.asyncio
    async def test_a_tool_round_trip_replays_the_calls_and_pairs_each_result_with_its_call(self, harness):
        """The engine sends back the backend's own reply (assistant_message, with `raw`) and one result per call, by id."""
        _, first = await self.ask(harness, "tool_calls")
        ids = [c.id for c in first.tool_calls]
        results = [{"id": c.id, "name": c.name, "content": f"done {i}", "is_error": i == 1} for i, c in enumerate(first.tool_calls)]
        results[0]["images"] = [("image/png", b"\x89PNG\r\n\x1a\nfake")]
        follow = [*ASK, assistant_message(first), {"role": "tool", "results": results}]
        await self.ask(harness, "text", messages=follow)
        sent = harness.sent()
        assert sent["replayed_calls"] == ids and sent["results"] == ids and sent["images"] == 1

    @pytest.mark.asyncio
    async def test_a_reply_built_without_raw_is_replayed_too(self, harness):
        """A conversation the engine rebuilt (no `raw`: e.g. after a restart) still pairs results with calls."""
        call = ToolCall("call-7", "say", {"text": "hello"})
        follow = [*ASK, {"role": "assistant", "content": "", "tool_calls": [call]},
                  {"role": "tool", "results": [{"id": "call-7", "name": "say", "content": "said", "is_error": False}]}]
        await self.ask(harness, "text", messages=follow)
        assert harness.sent()["replayed_calls"] == ["call-7"] and harness.sent()["results"] == ["call-7"]
