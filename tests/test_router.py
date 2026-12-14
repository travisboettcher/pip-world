"""Model tiers (docs/DESIGN-model-tiers.md): a call names its purpose, and a router sends the few purposes that shape everything else
to a large tier. The core is tested against two fakes; nothing here calls a real API."""
from datetime import date

import pytest

from app import metrics
from app.config import Settings
from app.llm import get_backend
from app.llm.base import LLMResponse, Usage
from app.llm.fake import FakeBackend
from app.llm.router import LARGE_DEFAULT, PURPOSES, Router, pick, purpose_of

EVEN, ODD = date(2026, 12, 14), date(2026, 12, 13)       # ordinals 739964 (even) and 739963 (odd)


def two(**kw):
    small, large = FakeBackend(), FakeBackend()
    small.model, large.model = "little", "big"
    return small, large, Router(small, large, **kw)


async def ask(backend, **kw):
    return await metrics.complete(backend, system="s", messages=[], tools=[], max_tokens=5, **kw)


# --- which tier a purpose reaches -------------------------------------------------------------------------------------------------
def test_the_default_large_purposes_are_the_once_a_night_ones():
    assert LARGE_DEFAULT == ("reflect", "night_pass", "builder", "review", "design")
    assert set(LARGE_DEFAULT) <= set(PURPOSES)
    assert {"turn", "talk", "narrate", "judge", "verify", "program"} <= set(PURPOSES)


@pytest.mark.parametrize("purpose", LARGE_DEFAULT)
def test_a_large_purpose_reaches_the_large_tier(purpose):
    small, large, r = two()
    assert pick(r, purpose) == (large, "large")
    assert r.tier(purpose) == "large"


@pytest.mark.parametrize("purpose", ["turn", "talk", "narrate", "judge", "verify", "program", "", "nonsense"])
def test_every_other_purpose_stays_small(purpose):
    small, large, r = two()
    assert pick(r, purpose) == (small, "small")


def test_the_purposes_that_go_large_are_a_setting():
    small, large, r = two(large_for=("verify",))
    assert pick(r, "verify") == (large, "large")
    assert pick(r, "reflect") == (small, "small")


def test_a_plain_backend_is_its_own_small_tier():
    b = FakeBackend()
    assert pick(b, "reflect") == (b, "small")
    assert pick(b, "reflect", tier="large") == (b, "small")


def test_a_router_without_a_large_tier_is_all_small():
    small = FakeBackend()
    r = Router(small, None)
    assert pick(r, "reflect") == (small, "small")
    assert pick(r, "turn", tier="large") == (small, "small")


def test_a_caller_may_name_the_tier():
    small, large, r = two()
    assert pick(r, "turn", tier="large") == (large, "large")
    assert pick(r, "reflect", tier="small") == (small, "small")


def test_off_sends_everything_small_even_when_named():
    small, large, r = two(mode="off")
    assert pick(r, "reflect") == (small, "small")
    assert pick(r, "turn", tier="large") == (small, "small")


def test_alternate_is_large_on_even_days_and_small_on_odd():
    small, large, r = two(mode="alternate")
    assert pick(r, "reflect", today=EVEN) == (large, "large")
    assert pick(r, "reflect", today=ODD) == (small, "small")
    assert pick(r, "turn", tier="large", today=ODD) == (small, "small")
    assert pick(r, "turn", today=EVEN) == (small, "small")


def test_on_does_not_care_about_the_day():
    small, large, r = two()
    assert pick(r, "reflect", today=ODD) == (large, "large")


def test_an_unknown_mode_is_on():
    small, large, r = two(mode="sometimes")
    assert r.mode == "on"


def test_the_router_looks_like_its_small_backend():
    small, large, r = two()
    small.vision = False
    assert (r.name, r.model, r.vision) == ("fake", "little", False)
    assert r.large_model == "big"
    assert Router(small, None).large_model == ""


async def test_the_router_itself_completes_on_the_small_tier():
    small, large, r = two()
    small.queue(LLMResponse(text="hello"))
    resp = await r.complete("s", [], [], 5)
    assert resp.text == "hello" and len(small.calls) == 1 and large.calls == []


# --- the narrator's labels ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("label,purpose", [
    ("reflect", "reflect"), ("night_pass", "night_pass"), ("verify_insights", "verify"), ("builder", "builder"),
    ("builder check", "builder"), ("builder fix", "builder"), ("design_place", "design"), ("design_creation", "design"),
    ("module_review", "review"), ("module_structured", "judge"), ("speak", "narrate"), ("write_happening", "narrate"), ("anything", "narrate")])
def test_a_narrator_label_has_a_purpose(label, purpose):
    assert purpose_of(label) == purpose
    assert purpose_of(label) in PURPOSES


# --- the counted call ---------------------------------------------------------------------------------------------------------------
async def test_a_call_goes_to_its_purposes_tier_and_says_which():
    small, large, r = two()
    large.queue(LLMResponse(text="deep", usage=Usage(10, 2)))
    resp = await ask(r, purpose="reflect")
    assert (resp.text, resp.tier) == ("deep", "large")
    assert len(large.calls) == 1 and small.calls == []
    resp = await ask(r, purpose="talk")
    assert resp.tier == "small" and len(small.calls) == 1


async def test_a_call_with_no_purpose_is_small():
    small, large, r = two()
    assert (await ask(r)).tier == "small"
    assert large.calls == []


async def test_a_failing_large_tier_falls_back_to_small_once_and_is_counted():
    small, large, r = two()
    large.queue(RuntimeError("down"))
    small.queue(LLMResponse(text="plain"))
    before = metrics.LLM_FALLBACKS.labels("reflect")._value.get()
    resp = await ask(r, purpose="reflect")
    assert (resp.text, resp.tier, resp.fell_back) == ("plain", "small", True)
    assert metrics.LLM_FALLBACKS.labels("reflect")._value.get() == before + 1
    assert len(large.calls) == 1 and len(small.calls) == 1


async def test_a_failing_small_tier_still_raises():
    small, large, r = two()
    small.queue(RuntimeError("down"))
    with pytest.raises(RuntimeError):
        await ask(r, purpose="talk")
    assert large.calls == []


async def test_both_tiers_failing_raises_the_small_tiers_error():
    small, large, r = two()
    large.queue(RuntimeError("big down"))
    small.queue(ValueError("small down"))
    with pytest.raises(ValueError):
        await ask(r, purpose="reflect")


async def test_a_call_may_refuse_the_fallback():
    small, large, r = two()
    large.queue(RuntimeError("down"))
    with pytest.raises(RuntimeError):
        await ask(r, purpose="turn", tier="large", fallback=False)
    assert small.calls == []


async def test_a_call_that_did_not_fall_back_says_so():
    small, large, r = two()
    assert (await ask(r, purpose="reflect")).fell_back is False


async def test_calls_are_counted_by_purpose_and_tier():
    small, large, r = two()
    a = metrics.LLM_PURPOSES.labels("reflect", "large")._value.get()
    b = metrics.LLM_PURPOSES.labels("talk", "small")._value.get()
    c = metrics.LLM_PURPOSES.labels("other", "small")._value.get()
    await ask(r, purpose="reflect")
    await ask(r, purpose="talk")
    await ask(r, purpose="made-up")
    assert metrics.LLM_PURPOSES.labels("reflect", "large")._value.get() == a + 1
    assert metrics.LLM_PURPOSES.labels("talk", "small")._value.get() == b + 1
    assert metrics.LLM_PURPOSES.labels("other", "small")._value.get() == c + 1


async def test_a_fallback_is_counted_under_the_tier_that_answered():
    small, large, r = two()
    large.queue(RuntimeError("down"))
    before = metrics.LLM_PURPOSES.labels("builder", "small")._value.get()
    await ask(r, purpose="builder")
    assert metrics.LLM_PURPOSES.labels("builder", "small")._value.get() == before + 1


# --- built from settings --------------------------------------------------------------------------------------------------------------
def test_no_large_model_means_no_router():
    b = get_backend(Settings(llm_backend="fake"))
    assert isinstance(b, FakeBackend)


def test_a_large_model_makes_a_router_of_two_backends():
    r = get_backend(Settings(llm_backend="fake", llm_model="little", llm_model_large="big", llm_large_for=["verify"], llm_large_mode="alternate"))
    assert isinstance(r, Router) and isinstance(r.small, FakeBackend) and isinstance(r.large, FakeBackend)
    assert r.small is not r.large
    assert (r.large_for, r.mode) == (("verify",), "alternate")


def test_the_large_tier_takes_its_own_settings():
    from app.llm import large_settings
    s = Settings(llm_backend="anthropic", llm_model="little", llm_effort="low", llm_base_url="http://a", llm_api_key="k1",
                 llm_model_large="big", llm_effort_large="high")
    big = large_settings(s)
    assert (big.llm_backend, big.llm_model, big.llm_effort, big.llm_base_url, big.llm_api_key) == ("anthropic", "big", "high", "http://a", "k1")
    s = Settings(llm_backend="anthropic", llm_model_large="big", llm_backend_large="openai_compat", llm_base_url_large="http://b",
                 llm_large_api_key="k2")
    big = large_settings(s)
    assert (big.llm_backend, big.llm_base_url, big.llm_api_key, big.llm_effort) == ("openai_compat", "http://b", "k2", "low")


def test_tier_settings_from_the_environment(monkeypatch):
    for k, v in {"LLM_MODEL_LARGE": "big", "LLM_EFFORT_LARGE": "high", "LLM_BACKEND_LARGE": "fake", "LLM_BASE_URL_LARGE": "http://b",
                 "LLM_API_KEY_LARGE": "k2", "LLM_LARGE_FOR": "reflect, Builder ,", "LLM_LARGE_MODE": "Alternate", "LLM_LARGE_WEIGHT": "12.5",
                 "LARGE_SHARE": "0.4", "LARGE_TURNS_PER_DAY": "3"}.items():
        monkeypatch.setenv(k, v)
    s = Settings.from_env()
    assert (s.llm_model_large, s.llm_effort_large, s.llm_backend_large, s.llm_base_url_large, s.llm_large_api_key) == \
        ("big", "high", "fake", "http://b", "k2")
    assert s.llm_large_for == ["reflect", "builder"]
    assert (s.llm_large_mode, s.llm_large_weight, s.large_share, s.large_turns_per_day) == ("alternate", 12.5, 0.4, 3)


def test_tier_defaults(monkeypatch):
    for k in ("LLM_MODEL_LARGE", "LLM_LARGE_FOR", "LLM_LARGE_MODE", "LLM_LARGE_WEIGHT", "LARGE_SHARE", "LARGE_TURNS_PER_DAY"):
        monkeypatch.delenv(k, raising=False)
    for s in (Settings(), Settings.from_env()):
        assert s.llm_model_large == "" and s.llm_large_for == list(LARGE_DEFAULT)
        assert (s.llm_large_mode, s.llm_large_weight, s.large_share, s.large_turns_per_day) == ("on", 1.0, 0.3, 2)


def test_the_large_tiers_key_is_a_secret():
    from app.config import SECRET_SETTINGS
    assert "llm_large_api_key" in SECRET_SETTINGS
    assert "k2" not in repr(Settings(llm_large_api_key="k2"))


# --- edges the mutants found ------------------------------------------------------------------------------------------------------
class Heard:
    model = "little"

    def __init__(self):
        self.got = None

    async def complete(self, system, messages, tools, max_tokens):
        self.got = (system, messages, tools, max_tokens)
        return LLMResponse(text="ok", tool_calls=[], usage=Usage())


@pytest.mark.asyncio
async def test_a_plain_call_on_the_router_reaches_the_small_tier_whole():
    from app.llm.router import small_of
    small = Heard()
    r = Router(small, FakeBackend())
    await r.complete("sys", [{"role": "user", "content": "hi"}], [{"name": "t"}], 7)
    assert small.got == ("sys", [{"role": "user", "content": "hi"}], [{"name": "t"}], 7)
    assert small_of(r) is small and small_of(small) is small
