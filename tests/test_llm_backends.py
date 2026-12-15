"""Every LLM backend passes the BackendContract (tests/backend_contract.py): the fake one, and the two that talk to vendors, driven through
a mocked HTTP layer that answers from tests/fixtures/llm/<vendor>/ (no network)."""
import json
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.llm.base import LLMResponse, ToolCall, UnparseableResponse, Usage
from app.llm.fake import FakeBackend
from tests.backend_contract import BackendContract

FIXTURES = Path(__file__).parent / "fixtures" / "llm"


def fixture(vendor: str, scenario: str) -> dict | None:
    f = FIXTURES / vendor / f"{scenario}.json"
    return json.loads(f.read_text()) if f.is_file() else None


class WireHarness:
    """A vendor over a mock transport: each request is recorded, and answered from the queued fixture."""
    vendor = ""

    def __init__(self):
        self.requests: list[dict] = []
        self.next: dict | None = None

    def answer(self, scenario):
        if scenario == "unreachable":
            self.next = {"unreachable": True}
            return {"error": True}
        self.next = fixture(self.vendor, scenario)
        return self.next and self.next["expect"]

    def respond(self, request, http):
        self.requests.append(json.loads(request.content))
        f = self.next
        if f.get("unreachable"):
            raise http.ConnectError("connection refused", request=request)
        if "body_text" in f:
            return http.Response(f["status"], text=f["body_text"], headers={"content-type": "text/html"})
        return http.Response(f["status"], json=f["body"])


class AnthropicHarness(WireHarness):
    vendor = "anthropic"

    def __init__(self, **settings):
        super().__init__()
        import httpx2                                        # the transport the anthropic SDK is built on
        from app.llm.anthropic_backend import AnthropicBackend
        self.backend = AnthropicBackend(Settings(llm_backend="anthropic", llm_api_key="test-key", llm_model="claude-test-model", **settings))
        mock = httpx2.AsyncClient(transport=httpx2.MockTransport(lambda r: self.respond(r, httpx2)))
        self.backend.client = self.backend.client.with_options(http_client=mock, max_retries=0)   # the backend's own client, minus retries

    def sent(self) -> dict:
        body = self.requests[-1]
        blocks = [b for m in body["messages"] if isinstance(m["content"], list) for b in m["content"]]
        results = [b for b in blocks if b["type"] == "tool_result"]
        system = body["system"] if isinstance(body["system"], str) else "".join(b["text"] for b in body["system"])
        return {"system": system, "max_tokens": body["max_tokens"], "tools": [t["name"] for t in body["tools"]],
                "replayed_calls": [b["id"] for b in blocks if b["type"] == "tool_use"],
                "results": [b["tool_use_id"] for b in results],
                "images": sum(1 for r in results if isinstance(r["content"], list) for c in r["content"] if c["type"] == "image")}


class OpenAIHarness(WireHarness):
    vendor = "openai"

    def __init__(self):
        super().__init__()
        from app.llm.openai_compat import OpenAICompatBackend
        self.backend = OpenAICompatBackend(Settings(llm_backend="openai_compat", llm_base_url="https://llm.test/v1/",
                                                    llm_api_key="test-key", llm_model="test-model"))
        self.backend.http = httpx.AsyncClient(transport=httpx.MockTransport(self.handle), timeout=self.backend.http.timeout)

    def handle(self, request):
        assert str(request.url) == "https://llm.test/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer test-key"
        return self.respond(request, httpx)

    def sent(self) -> dict:
        body = self.requests[-1]
        msgs = body["messages"]
        return {"system": msgs[0]["content"] if msgs[0]["role"] == "system" else None, "max_tokens": body["max_tokens"],
                "tools": [t["function"]["name"] for t in body["tools"]],
                "replayed_calls": [c["id"] for m in msgs if m["role"] == "assistant" for c in m.get("tool_calls", [])],
                "results": [m["tool_call_id"] for m in msgs if m["role"] == "tool"],
                "images": sum(1 for m in msgs if m["role"] == "user" and isinstance(m["content"], list)
                              for c in m["content"] if c["type"] == "image_url")}


class FakeHarness:
    """The fake has no wire: it is scripted with what the engine should see (the same answers the vendors' fixtures stand for), and with
    the exception a failing vendor's backend raises."""

    def __init__(self):
        self.backend = FakeBackend()

    def answer(self, scenario):
        if scenario in ("arguments_not_object", "arguments_as_object", "usage_missing"):
            return None                                       # wire-level quirks: the fake has no wire to be quirky on
        expect = fixture("anthropic", scenario)["expect"] if scenario != "unreachable" else {"error": True}
        if expect.get("error"):
            self.backend.queue(ConnectionError(f"scripted failure: {scenario}"))
        else:
            self.backend.queue(LLMResponse(expect["text"], [ToolCall(c["id"], c["name"], c["arguments"]) for c in expect["tool_calls"]],
                                           Usage(*expect["usage"]), raw={"scripted": scenario}))
        return expect

    def sent(self) -> dict:
        call = self.backend.calls[-1]
        msgs = call["messages"]
        return {"system": call["system"], "max_tokens": call["max_tokens"], "tools": call["tools"],
                "replayed_calls": [c.id for m in msgs if m["role"] == "assistant" for c in m.get("tool_calls", [])],
                "results": [r["id"] for m in msgs if m["role"] == "tool" for r in m["results"]],
                "images": sum(len(r.get("images", [])) for m in msgs if m["role"] == "tool" for r in m["results"])}


class TestFakeBackend(BackendContract):
    @pytest.fixture
    def harness(self):
        return FakeHarness()

    async def test_with_nothing_scripted_it_says_an_ellipsis(self):
        """A zero-cost dry run (LLM_BACKEND=fake) with no script: a short placeholder reply, no tool calls, nothing raised."""
        r = await FakeBackend().complete("system", [], [], 100)
        assert r.text == "..." and r.tool_calls == []


class TestAnthropicBackend(BackendContract):
    @pytest.fixture
    def harness(self):
        return AnthropicHarness()


class TestOpenAICompatBackend(BackendContract):
    @pytest.fixture
    def harness(self):
        return OpenAIHarness()


def test_every_fixture_is_marked_hand_built_or_recorded_and_says_what_the_engine_sees():
    files = sorted(FIXTURES.glob("*/*.json"))
    assert len(files) >= 29
    for f in files:
        d = json.loads(f.read_text())
        assert d["_about"] and ("Hand-built" in d["_about"] or "Recorded" in d["_about"]), f
        assert isinstance(d["status"], int) and ("body" in d) != ("body_text" in d), f
        assert d["expect"] == {"error": True} or set(d["expect"]) == {"text", "tool_calls", "usage"}, f
        assert (d["status"] >= 400 or "body_text" in d or f.stem == "missing_fields") == (d["expect"] == {"error": True}), f


@pytest.mark.asyncio
@pytest.mark.parametrize("make", [AnthropicHarness, OpenAIHarness])
async def test_the_recorder_keeps_the_vendors_body_and_hands_the_backend_the_same_answer(make):
    """scripts/record_llm_fixtures.py (L3.2) wraps the backend's own client; here the vendor is the mocked one, not the network."""
    import importlib.util
    spec = importlib.util.spec_from_file_location("record_llm_fixtures", Path(__file__).parent.parent / "scripts" / "record_llm_fixtures.py")
    rec = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rec)
    h = make()
    expect = h.answer("tool_call")
    if h.vendor == "anthropic":
        import httpx2
        inner = httpx2.MockTransport(lambda r: h.respond(r, httpx2))
    else:
        inner = httpx.MockTransport(h.handle)
    seen: list = []
    rec.install(h.backend, seen, inner=inner)
    resp = await h.backend.complete("s", [{"role": "user", "content": "hi"}], [], 16)
    assert [c.arguments for c in resp.tool_calls] == [c["arguments"] for c in expect["tool_calls"]]
    assert seen[0][0] == 200 and json.loads(seen[0][1]) == fixture(h.vendor, "tool_call")["body"]
    assert set(rec.SCENARIOS) <= {f.stem for f in (FIXTURES / h.vendor).glob("*.json")}


@pytest.mark.asyncio
@pytest.mark.parametrize("make", [AnthropicHarness, OpenAIHarness])
@pytest.mark.parametrize("scenario", ["not_json", "missing_fields"])
async def test_an_answer_the_backend_cannot_read_raises_unparseable_so_metrics_can_tell_it_from_an_outage(make, scenario):
    h = make()
    h.answer(scenario)
    with pytest.raises(UnparseableResponse):
        await h.backend.complete("s", [{"role": "user", "content": "hi"}], [], 16)


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario,unparsed", [("tool_call", 0), ("truncated_tool_call", 1), ("arguments_not_object", 1)])
async def test_tool_arguments_that_are_not_json_are_counted_on_the_response(scenario, unparsed):
    h = OpenAIHarness()
    h.answer(scenario)
    assert (await h.backend.complete("s", [{"role": "user", "content": "hi"}], [], 16)).unparsed == unparsed


# --- Prompt caching (docs/DESIGN-prompt-cache.md): the part of a prompt that repeats is marked, so the vendor bills it as read again ---

HOUR, SHORT = {"type": "ephemeral", "ttl": "1h"}, {"type": "ephemeral"}
TURN = [{"role": "user", "content": "What you see.", "cache": True},
        {"role": "assistant", "content": "", "tool_calls": [ToolCall("c1", "look", {}), ToolCall("c2", "say", {"text": "hm"})]},
        {"role": "tool", "results": [{"id": "c1", "name": "look", "content": "a wall"}, {"id": "c2", "name": "say", "content": "said"}],
         "cache": True}]


def marks(body: dict) -> dict:
    """Where a request carries cache marks: on which tools, on the system prompt, and on which blocks of which messages."""
    return {"tools": [t.get("cache_control") for t in body["tools"]],
            "system": [b.get("cache_control") for b in body["system"]] if isinstance(body["system"], list) else None,
            "messages": [[b.get("cache_control") for b in m["content"]] if isinstance(m["content"], list) else None for m in body["messages"]]}


async def anthropic_request(messages, tools=None, **settings) -> dict:
    from tests.backend_contract import SYSTEM, TOOLS
    h = AnthropicHarness(**settings)
    h.answer("text")
    await h.backend.complete(SYSTEM, messages, TOOLS if tools is None else tools, 64)
    return h.requests[-1]


async def test_what_repeats_from_call_to_call_is_marked_to_be_kept_an_hour():
    """The tools and the system prompt are the same on an agent's every turn, a quarter of an hour apart: marked once each, at their end."""
    from tests.backend_contract import ASK, SYSTEM
    body = await anthropic_request(ASK)
    assert marks(body) == {"tools": [None, HOUR], "system": [HOUR], "messages": [None]}
    assert body["system"] == [{"type": "text", "text": SYSTEM, "cache_control": HOUR}]
    assert body["messages"] == [{"role": "user", "content": "Anything to report?"}]          # an unmarked message goes as it always did


async def test_a_message_the_caller_says_will_be_sent_again_is_marked_at_its_end_for_a_few_minutes():
    body = await anthropic_request(TURN[:1])
    assert body["messages"] == [{"role": "user", "content": [{"type": "text", "text": "What you see.", "cache_control": SHORT}]}]


async def test_only_the_last_such_message_is_marked_on_the_last_of_its_blocks():
    """A request may carry four marks, and one at the end reads back everything before it."""
    body = await anthropic_request(TURN)
    assert marks(body)["messages"] == [None, [None, None], [None, SHORT]]
    assert body["messages"][0] == {"role": "user", "content": "What you see."}
    assert "cache" not in json.dumps(body["messages"]).replace("cache_control", "")          # the engine's own flag never reaches the vendor


async def test_with_no_tools_only_the_system_prompt_is_marked():
    assert marks(await anthropic_request(TURN[:1], tools=[]))["tools"] == []


async def test_caching_can_be_switched_off_and_then_nothing_is_marked():
    from tests.backend_contract import SYSTEM
    body = await anthropic_request(TURN, llm_cache="off")
    assert body["system"] == SYSTEM
    assert marks(body) == {"tools": [None, None], "system": None, "messages": [None, [None, None], [None, None]]}


def cached_answer(**usage) -> dict:
    body = fixture("anthropic", "text")["body"]
    return {"status": 200, "body": {**body, "usage": {**body["usage"], **usage}}}


async def test_tokens_read_from_and_written_to_the_cache_count_as_input_and_are_told_apart():
    """The vendor reports only what it didn't cache as `input_tokens`. The engine's budgets count what was sent, so the whole prompt is
    the call's input, and what was read back or kept is said beside it."""
    from tests.backend_contract import ASK, SYSTEM, TOOLS
    h = AnthropicHarness()
    h.next = cached_answer(input_tokens=40, cache_read_input_tokens=9000, cache_creation_input_tokens=700, output_tokens=27)
    resp = await h.backend.complete(SYSTEM, ASK, TOOLS, 64)
    assert resp.usage == Usage(input_tokens=9740, output_tokens=27, cache_read=9000, cache_write=700)


async def test_an_answer_that_says_nothing_of_a_cache_counts_none():
    from tests.backend_contract import ASK, SYSTEM, TOOLS
    h = AnthropicHarness()
    body = fixture("anthropic", "text")["body"]
    h.next = {"status": 200, "body": {**body, "usage": {"input_tokens": 429, "output_tokens": 27}}}
    resp = await h.backend.complete(SYSTEM, ASK, TOOLS, 64)
    assert resp.usage == Usage(input_tokens=429, output_tokens=27, cache_read=0, cache_write=0)


async def test_a_backend_with_no_cache_marks_sends_a_marked_message_as_any_other():
    from tests.backend_contract import SYSTEM, TOOLS
    h = OpenAIHarness()
    if h.answer("text") is None:
        pytest.skip("no recorded answer")
    await h.backend.complete(SYSTEM, TURN, TOOLS, 64)
    assert "cache" not in json.dumps(h.requests[-1])
    assert h.requests[-1]["messages"][1] == {"role": "user", "content": "What you see."}
