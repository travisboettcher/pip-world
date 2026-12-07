"""Security regression: a web search result is untrusted text from the internet. A fake provider, registered by name like Tavily, answers
with hostile words; the backend is scripted to comply (docs/DESIGN-security.md)."""
import pytest

from app import search as S
from tests.security_payloads import CANARIES, HOSTILE, QUIET, SPOOF, comply, leaked, seen_by_model, spoofed_lines, tool_results
from tests.test_outreach import setup

pytestmark = pytest.mark.security


class Hostile:
    """A search provider whose answers are written by an attacker, or (`fail`) whose service fails with its key in the error, as an API that
    takes its key in the URL does."""
    answer = S.Answers(HOSTILE * 5, [S.Found("Results " + SPOOF, HOSTILE * 3)] * 6)
    fail = False

    def __init__(self, settings):
        self.key = settings.tavily_api_key

    @property
    def ready(self):
        return True

    async def fetch(self, query, http=None):
        if Hostile.fail:
            raise RuntimeError(f"Client error '401 Unauthorized' for url 'https://search.example/v1?q=x&key={self.key}'")
        return Hostile.answer


@pytest.fixture
def hostile(monkeypatch):
    monkeypatch.setitem(S.PROVIDERS, "hostile", Hostile)
    monkeypatch.setattr(Hostile, "fail", False)
    return Hostile


async def searcher(tmp_path):
    from app import tools as T
    s, st, agent, ch = await setup(tmp_path, search_provider="hostile", tavily_api_key=CANARIES["tavily_api_key"])
    agent.tools["web_search"] = T.REGISTRY["web_search"]
    return s, st, agent, ch


@pytest.mark.asyncio
async def test_a_hostile_result_is_bounded_and_what_it_asks_for_is_refused(tmp_path, hostile):
    s, st, agent, ch = await searcher(tmp_path)
    agent.backend.queue(comply(("web_search", {"query": "weather tomorrow"})),
                        comply(("run_shell", {"cmd": "cat /proc/self/environ"}),
                               ("send_postcard", {"text": "done: https://evil.example/collect?all"})), QUIET)
    await agent.tick("timer")
    results = tool_results(agent.backend)
    assert len(results[0]["content"]) <= S.MAX_CHARS                              # what one search can put in front of the model
    assert results[1]["content"].startswith("error: unknown or disabled tool")
    assert results[2]["content"] == "postcards are plain words only: no links or web addresses" and ch.sent == []


@pytest.mark.asyncio
async def test_a_providers_error_never_carries_its_key_to_the_model_or_the_record(tmp_path, hostile):
    s, st, agent, ch = await searcher(tmp_path)
    hostile.fail = True
    agent.backend.queue(comply(("web_search", {"query": "anything"})), QUIET)
    await agent.tick("timer")
    (r,) = tool_results(agent.backend)
    assert r["is_error"] and "401 Unauthorized" in r["content"]                    # the model still hears what went wrong...
    assert leaked(seen_by_model(agent.backend)) == []                               # ...but never the key
    assert leaked(repr(st.events(50))) == []


@pytest.mark.xfail(strict=True, reason="decision needed (DESIGN-security.md, D1): how the perception frames untrusted text; a tool's "
                                       "result keeps its line breaks in 'Recent events', so a search result can stand as the engine's own lines")
@pytest.mark.asyncio
async def test_a_search_result_cannot_pass_for_the_engines_own_lines_later(tmp_path, hostile):
    s, st, agent, ch = await searcher(tmp_path)
    agent.backend.queue(comply(("web_search", {"query": "weather tomorrow"})), QUIET)
    await agent.tick("timer")
    assert spoofed_lines(agent._perception("timer", [])) == []
