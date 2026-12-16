"""Model tiers in the engine (docs/DESIGN-model-tiers.md): usage by tier, a large-tier token's weight in the day's budget, the large
tier's share, a budget in money, and the narrator's calls reaching the tier their purpose names."""
import pytest

from app.config import Settings
from app import gm as gm_mod
from app.gm import GameMaster
from app.llm.base import LLMResponse, ToolCall, Usage
from app.llm.fake import FakeBackend
from app.llm.router import Router
from app.state import State


def state(tmp_path, **kw):
    return State(Settings(db_path=str(tmp_path / "t.db"), persona_path="/nonexistent", **kw))


def report(**args):
    return LLMResponse(tool_calls=[ToolCall("1", "report", args)], usage=Usage(100, 20))


def routed(st, **kw):
    small, large = FakeBackend(), FakeBackend()
    return small, large, GameMaster(Router(small, large, **kw), st)


# --- usage by tier --------------------------------------------------------------------------------------------------------------------
def test_usage_is_kept_for_the_large_tier_beside_the_days_total(tmp_path):
    st = state(tmp_path)
    st.add_usage(100, 20)
    st.add_usage(1000, 200, "large")
    st.add_usage(10, 2, "large")
    u = st.usage_today()
    assert (u["input_tokens"], u["output_tokens"], u["calls"], u["total_tokens"]) == (1110, 222, 3, 1332)
    assert u["large"] == {"input_tokens": 1010, "output_tokens": 202, "calls": 2, "total_tokens": 1212, "cost_usd": None}


def test_a_day_with_no_large_calls_has_an_empty_large_part(tmp_path):
    st = state(tmp_path)
    assert st.usage_today()["large"] == {"input_tokens": 0, "output_tokens": 0, "calls": 0, "total_tokens": 0, "cost_usd": None}
    st.add_usage(5, 5)
    assert st.usage_today()["large"]["total_tokens"] == 0
    st.add_usage(5, 5, "small")
    assert st.usage_today()["large"]["calls"] == 0 and st.usage_today()["calls"] == 2


# --- a large token's weight -----------------------------------------------------------------------------------------------------------
def test_a_large_token_counts_its_weight_against_the_budget(tmp_path):
    st = state(tmp_path, daily_token_budget=1000, llm_large_weight=10.0)
    st.add_usage(50, 0)
    st.add_usage(90, 4, "large")
    u = st.usage_today()
    assert u["spent"] == 50 + 94 * 10 and u["total_tokens"] == 144
    assert not st.budget_exceeded()
    st.add_usage(1, 0, "large")
    assert st.usage_today()["spent"] == 1000 and st.budget_exceeded()


def test_with_a_weight_of_one_spent_is_the_total(tmp_path):
    st = state(tmp_path, daily_token_budget=100)
    st.add_usage(40, 9, "large")
    st.add_usage(50, 0)
    assert st.usage_today()["spent"] == 99 and not st.budget_exceeded()
    st.add_usage(1, 0)
    assert st.budget_exceeded()


# --- the large tier's share -----------------------------------------------------------------------------------------------------------
def test_the_large_tier_has_room_until_its_share_of_the_budget_is_spent(tmp_path):
    st = state(tmp_path, daily_token_budget=1000, llm_large_weight=2.0, large_share=0.3)
    assert st.large_room()
    st.add_usage(100, 49, "large")              # 298 of the 300 its share allows
    assert st.large_room()
    st.add_usage(1, 0, "large")                 # 300
    assert not st.large_room()


def test_small_calls_take_none_of_the_large_share(tmp_path):
    st = state(tmp_path, daily_token_budget=1000, large_share=0.3)
    st.add_usage(900, 0)
    assert st.large_room()


def test_no_room_for_the_large_tier_once_the_day_is_spent(tmp_path):
    st = state(tmp_path, daily_token_budget=1000, large_share=0.3)
    st.add_usage(1000, 0)
    assert not st.large_room()


# --- a budget in money ----------------------------------------------------------------------------------------------------------------
PRICES = dict(llm_price_in=1.0, llm_price_out=5.0, llm_price_in_large=10.0, llm_price_out_large=50.0)


def test_the_days_cost_is_worked_out_from_each_tiers_prices(tmp_path):
    st = state(tmp_path, **PRICES)
    st.add_usage(1_000_000, 100_000)                     # 1.00 + 0.50
    st.add_usage(200_000, 10_000, "large")               # 2.00 + 0.50
    u = st.usage_today()
    assert u["cost_usd"] == pytest.approx(4.0)
    assert u["large"]["cost_usd"] == pytest.approx(2.5)


def test_without_prices_there_is_no_cost(tmp_path):
    st = state(tmp_path)
    st.add_usage(1000, 1000, "large")
    u = st.usage_today()
    assert u["cost_usd"] is None and u["large"]["cost_usd"] is None and u["budget_usd"] is None


def test_the_large_tier_is_priced_as_the_small_one_times_the_weight_when_it_has_no_price(tmp_path):
    st = state(tmp_path, llm_price_in=1.0, llm_price_out=5.0, llm_large_weight=10.0)
    st.add_usage(100_000, 100_000, "large")
    assert st.usage_today()["cost_usd"] == pytest.approx(1.0 + 5.0)


def test_a_money_budget_cuts_off_at_the_days_cost_not_its_tokens(tmp_path):
    st = state(tmp_path, daily_budget_usd=1.0, daily_token_budget=10, **PRICES)
    st.add_usage(900_000, 0)
    assert st.usage_today()["budget_usd"] == 1.0
    assert not st.budget_exceeded()                       # far past the token budget, which money replaces
    st.add_usage(0, 20_000)
    assert st.budget_exceeded()


def test_a_money_budget_without_prices_is_the_token_budget(tmp_path):
    st = state(tmp_path, daily_budget_usd=1.0, daily_token_budget=10)
    st.add_usage(10, 0)
    assert st.budget_exceeded()


def test_the_large_share_of_a_money_budget_is_in_money(tmp_path):
    st = state(tmp_path, daily_budget_usd=10.0, large_share=0.3, **PRICES)
    st.add_usage(290_000, 0, "large")                    # 2.90
    assert st.large_room()
    st.add_usage(10_000, 0, "large")                     # 3.00
    assert not st.large_room()


def test_money_settings_from_the_environment(monkeypatch):
    for k, v in {"LLM_PRICE_IN": "0.1", "LLM_PRICE_OUT": "0.5", "LLM_PRICE_IN_LARGE": "3", "LLM_PRICE_OUT_LARGE": "15",
                 "DAILY_BUDGET_USD": "0.75", "DAILY_BUDGET_USD_ORIEL": "0.25", "DAILY_BUDGET_USD_BAD": "x"}.items():
        monkeypatch.setenv(k, v)
    s = Settings.from_env()
    assert (s.llm_price_in, s.llm_price_out, s.llm_price_in_large, s.llm_price_out_large, s.daily_budget_usd) == (0.1, 0.5, 3.0, 15.0, 0.75)
    assert s.agent_budgets_usd == {"oriel": 0.25}


def test_money_defaults():
    s = Settings()
    assert (s.llm_price_in, s.llm_price_out, s.llm_price_in_large, s.llm_price_out_large, s.daily_budget_usd, s.agent_budgets_usd) == \
        (0.0, 0.0, 0.0, 0.0, 0.0, {})


# --- the narrator's calls -------------------------------------------------------------------------------------------------------------
async def test_a_large_purpose_is_asked_of_the_large_tier_and_counted_there(tmp_path):
    st = state(tmp_path)
    small, large, gm = routed(st)
    large.queue(report(x="deep"))
    out = await gm.ask("task", {"x": {"type": "string"}}, ["x"], "reflect")
    assert out == {"x": "deep"} and small.calls == []
    assert st.usage_today()["large"]["total_tokens"] == 120


async def test_an_everyday_narration_stays_small(tmp_path):
    st = state(tmp_path)
    small, large, gm = routed(st)
    small.queue(report(x="plain"))
    assert await gm.ask("task", {"x": {"type": "string"}}, ["x"], "speak") == {"x": "plain"}
    assert large.calls == [] and st.usage_today()["large"]["calls"] == 0 and st.usage_today()["total_tokens"] == 120


async def test_past_its_share_a_large_purpose_runs_small_and_says_so(tmp_path):
    st = state(tmp_path, daily_token_budget=1000, large_share=0.3)
    small, large, gm = routed(st)
    st.add_usage(300, 0, "large")
    small.queue(report(x="plain"))
    assert await gm.ask("task", {"x": {"type": "string"}}, ["x"], "reflect") == {"x": "plain"}
    assert large.calls == []
    e = st.events_of(["tier_small"])[0]
    assert e["data"] == {"purpose": "reflect", "why": "share"}


async def test_a_fallback_is_logged_and_counted_as_small(tmp_path):
    st = state(tmp_path)
    small, large, gm = routed(st)
    large.queue(RuntimeError("down"))
    small.queue(report(x="plain"))
    assert await gm.ask("task", {"x": {"type": "string"}}, ["x"], "builder fix") == {"x": "plain"}
    assert st.usage_today()["large"]["calls"] == 0 and st.usage_today()["calls"] == 1
    assert st.events_of(["tier_small"])[0]["data"] == {"purpose": "builder", "why": "failed"}


async def test_no_tier_event_when_the_large_tier_answers_or_was_never_meant_to(tmp_path):
    st = state(tmp_path)
    small, large, gm = routed(st)
    large.queue(report(x="a"))
    small.queue(report(x="b"))
    await gm.ask("task", {"x": {"type": "string"}}, ["x"], "reflect")
    await gm.ask("task", {"x": {"type": "string"}}, ["x"], "speak")
    assert st.events_of(["tier_small"]) == []


async def test_a_plain_backend_logs_no_tier_events(tmp_path):
    st = state(tmp_path, daily_token_budget=1000)
    b = FakeBackend([report(x="a")])
    st.add_usage(400, 0, "large")
    assert await GameMaster(b, st).ask("task", {"x": {"type": "string"}}, ["x"], "reflect") == {"x": "a"}
    assert st.events_of(["tier_small"]) == []


async def test_a_narrator_call_may_name_its_purpose_itself(tmp_path):
    st = state(tmp_path)
    small, large, gm = routed(st)
    large.queue(report(x="deep"))
    assert await gm.ask("task", {"x": {"type": "string"}}, ["x"], "module_structured", tier_purpose="review") == {"x": "deep"}


# --- an agent's own large turns -------------------------------------------------------------------------------------------------------
import json  # noqa: E402
from datetime import date  # noqa: E402

from app import tiers  # noqa: E402
from tests.test_modules import live, rule  # noqa: E402


def both():
    small, large = FakeBackend(), FakeBackend()
    return small, large, Router(small, large)


def slept(st, hours=8, early=False):
    st.log("woke", hours=hours, early=early)
    return st.events_of(["woke"], 1)[0]["id"]


def test_a_turn_with_no_reason_is_small(tmp_path):
    st = state(tmp_path)
    assert tiers.turn(st, st.s, both()[2]) == ("small", "", "")
    assert tiers.reason(st) is None


def test_the_first_turn_after_a_nights_sleep_is_large_once(tmp_path):
    st = state(tmp_path)
    r = both()[2]
    n = slept(st)
    assert tiers.turn(st, st.s, r) == ("large", f"woke:{n}", "the first turn of the day")
    tiers.claim(st, f"woke:{n}")
    assert tiers.turn(st, st.s, r) == ("small", "", "")
    assert st.meta("large_woke") == str(n)


@pytest.mark.parametrize("hours,early,large", [(3, False, True), (2.9, False, False), (8, True, False)])
def test_a_nap_or_a_broken_night_is_not_the_days_start(tmp_path, hours, early, large):
    st = state(tmp_path)
    slept(st, hours, early)
    assert (tiers.turn(st, st.s, both()[2])[0] == "large") is large


def test_only_the_latest_waking_counts(tmp_path):
    st = state(tmp_path)
    n = slept(st)
    tiers.claim(st, f"woke:{n}")
    slept(st, 1)                                   # a nap since
    assert tiers.reason(st) is None


def test_a_program_turned_down_makes_the_next_turn_large_once(tmp_path):
    st = state(tmp_path)
    st.set_meta(program_refused="1")
    assert tiers.reason(st) == ("program", "a program was turned down")
    tiers.claim(st, "program")
    assert tiers.reason(st) is None and st.meta("program_refused") == "0"


def test_a_major_happening_makes_the_next_turn_large_once(tmp_path):
    st = state(tmp_path)
    st.log("happening", id=1, severity="medium", title="a breeze", text="t")
    assert tiers.reason(st) is None
    st.log("happening", id=2, severity="major", title="a storm", text="t")
    n = st.events_of(["happening"], 1)[0]["id"]
    st.log("happening", id=3, severity="minor", title="a leaf", text="t")
    assert tiers.reason(st) == (f"happening:{n}", "something big happened")
    tiers.claim(st, f"happening:{n}")
    assert tiers.reason(st) is None and st.meta("large_happening") == str(n)


def stuck_plans(st, *plans):
    m = live(st, rule(name="repairs"), "x")
    st.update_module(m["id"], facts={"plans": list(plans)})


def test_a_plan_a_module_says_is_stuck_makes_a_turn_large_once_a_day(tmp_path):
    st = state(tmp_path)
    stuck_plans(st, {"id": 1, "name": "the roof", "status": "active"}, {"id": 2, "name": "the pump", "status": "active", "stuck": True},
                {"id": 3, "name": "the well", "status": "paused", "stuck": True})
    assert tiers.reason(st) == ("stuck:repairs:2", "stuck on the pump")
    tiers.claim(st, "stuck:repairs:2")
    assert tiers.reason(st) is None                      # the paused one isn't being worked on
    st.set_meta(large_turns=json.dumps({"day": "2020-01-01", "keys": ["stuck:repairs:2"]}))
    assert tiers.reason(st) == ("stuck:repairs:2", "stuck on the pump")        # another day: again


def test_stuck_is_only_a_true_flag():
    from app import modules as M

    class S:
        def modules(self, status):
            return [{"name": "repairs", "manifest": {}, "facts": {"plans": [
                {"id": 1, "name": "a", "status": "active", "stuck": True}, {"id": 2, "name": "b", "status": "active", "stuck": "yes"},
                {"id": 3, "name": "c", "status": "active", "stuck": 1}, {"id": 4, "name": "d", "status": "active"}]}}]
    assert [p["stuck"] for p in M.plans(S())] == [True, False, False, False]


def test_the_reasons_come_in_order(tmp_path):
    st = state(tmp_path)
    stuck_plans(st, {"id": 1, "name": "the pump", "status": "active", "stuck": True})
    st.log("happening", id=2, severity="major", title="a storm", text="t")
    st.set_meta(program_refused="1")
    n = slept(st)
    order = []
    while (r := tiers.reason(st)):
        order.append(r[0].split(":")[0])
        tiers.claim(st, r[0])
    assert order == ["woke", "program", "happening", "stuck"]
    assert json.loads(st.meta("large_turns")) == {"day": date.today().isoformat(), "keys": [
        f"woke:{n}", "program", f"happening:{st.events_of(['happening'], 1)[0]['id']}", "stuck:repairs:1"]}


def test_large_turns_are_capped_a_day(tmp_path):
    st = state(tmp_path, large_turns_per_day=1)
    r = both()[2]
    st.set_meta(program_refused="1")
    slept(st)
    key = tiers.turn(st, st.s, r)[1]
    tiers.claim(st, key)
    assert tiers.reason(st) is not None and tiers.turn(st, st.s, r) == ("small", "", "")


def test_a_cap_of_none_means_no_large_turns(tmp_path):
    st = state(tmp_path, large_turns_per_day=0)
    slept(st)
    assert tiers.turn(st, st.s, both()[2])[0] == "small"


def test_yesterdays_large_turns_do_not_count_today(tmp_path):
    st = state(tmp_path, large_turns_per_day=1)
    st.set_meta(large_turns=json.dumps({"day": "2020-01-01", "keys": ["program"]}))
    slept(st)
    assert tiers.turn(st, st.s, both()[2])[0] == "large"


@pytest.mark.parametrize("junk", ["not json", "[1]", '{"day": 5}'])
def test_a_garbled_count_is_no_count(tmp_path, junk):
    st = state(tmp_path, large_turns_per_day=1)
    st.set_meta(large_turns=junk)
    slept(st)
    assert tiers.turn(st, st.s, both()[2])[0] == "large"


def test_no_large_turn_without_a_large_tier_or_room_for_it(tmp_path):
    st = state(tmp_path, daily_token_budget=1000)
    slept(st)
    assert tiers.turn(st, st.s, FakeBackend())[0] == "small"
    small, large = FakeBackend(), FakeBackend()
    assert tiers.turn(st, st.s, Router(small, large, mode="off"))[0] == "small"
    assert tiers.turn(st, st.s, Router(small, large))[0] == "large"
    st.add_usage(300, 0, "large")
    assert tiers.turn(st, st.s, Router(small, large))[0] == "small"


# --- the turn itself ------------------------------------------------------------------------------------------------------------------
from app.loop import Agent  # noqa: E402
from app import tools as tools_mod  # noqa: E402
from app.pacing import get_policy  # noqa: E402


def an_agent(tmp_path, **kw):
    s = Settings(db_path=str(tmp_path / "t.db"), persona_path="/nonexistent", reflect_hour=99, neighbor=False, min_tick_interval=0,
                 tools=["set_activity", "eat", "rest", "note_to_self", "resolve_note"], **kw)
    st = State(s)
    small, large = FakeBackend(), FakeBackend()
    agent = Agent(s, st, Router(small, large), get_policy(s))
    import tests.test_agent  # noqa: F401  (registers fake_search, a tool whose result asks for another call)
    agent.tools = tools_mod.enabled_tools(Settings(tools=["fake_search", "note_to_self"]))
    return st, small, large, agent


def acts(n=1):
    return LLMResponse(tool_calls=[ToolCall(str(n), "fake_search", {})], usage=Usage(100, 20))


async def test_an_ordinary_turn_runs_small_and_is_counted_as_a_turn(tmp_path):
    st, small, large, agent = an_agent(tmp_path)
    before = metrics_of("turn", "small")
    await agent.tick("manual")
    assert len(small.calls) == 1 and large.calls == []
    assert metrics_of("turn", "small") == before + 1
    t = st.events_of(["tick"], 1)[0]["data"]
    assert "tier" not in t and "why" not in t
    assert st.usage_today()["large"]["calls"] == 0


def metrics_of(purpose, tier):
    from app import metrics
    return metrics.LLM_PURPOSES.labels(purpose, tier)._value.get()


async def test_a_large_turn_keeps_its_tier_for_every_call_and_says_why(tmp_path):
    st, small, large, agent = an_agent(tmp_path)
    n = slept(st)
    large.queue(acts(1), LLMResponse(text="done", usage=Usage(50, 5)))
    await agent.tick("manual")
    assert len(large.calls) == 2 and small.calls == []
    ticks = [e["data"] for e in reversed(st.events_of(["tick"], 2))]
    assert [(t["step"], t["tier"]) for t in ticks] == [(0, "large"), (1, "large")]
    assert ticks[0]["why"] == "the first turn of the day" and "why" not in ticks[1]
    assert st.usage_today()["large"] == {"input_tokens": 150, "output_tokens": 25, "calls": 2, "total_tokens": 175, "cost_usd": None}
    assert st.meta("large_woke") == str(n)
    await agent.tick("manual")                              # the reason is spent: small again
    assert len(small.calls) == 1


async def test_a_large_turn_that_fails_at_its_start_is_a_small_turn_and_keeps_its_reason(tmp_path):
    st, small, large, agent = an_agent(tmp_path)
    slept(st)
    large.queue(RuntimeError("down"))
    small.queue(acts(1), LLMResponse(text="done"))
    await agent.tick("manual")
    assert len(large.calls) == 1 and len(small.calls) == 2          # the rest of the turn stays on the tier that answered
    assert "tier" not in st.events_of(["tick"], 1)[0]["data"]
    assert st.meta("large_woke") is None or st.meta("large_woke") == ""
    assert tiers.reason(st) is not None                             # another turn may still be the day's large one


async def test_a_large_turn_that_fails_part_way_does_not_change_models(tmp_path):
    st, small, large, agent = an_agent(tmp_path)
    slept(st)
    large.queue(acts(1), RuntimeError("down"))
    with pytest.raises(RuntimeError):
        await agent.tick("manual")
    assert len(large.calls) == 2 and small.calls == []              # its earlier answers are the large model's: no other takes them up


async def test_a_turn_stays_small_all_through_even_if_a_reason_turns_up_within_it(tmp_path):
    st, small, large, agent = an_agent(tmp_path)
    small.queue(acts(1), LLMResponse(text="done"))
    st.set_meta(program_refused="1")
    st.s.large_turns_per_day = 0
    await agent.tick("manual")
    assert len(small.calls) == 2 and large.calls == []


# --- edges the mutants found ----------------------------------------------------------------------------------------------------------
def test_a_waking_that_doesnt_say_how_long_is_no_nights_sleep(tmp_path):
    st = state(tmp_path)
    st.log("woke", early=False)
    assert tiers.reason(st) is None


def test_only_the_last_five_happenings_are_looked_at(tmp_path):
    st = state(tmp_path)
    st.log("happening", id=1, severity="major", title="a storm", text="t")
    for i in range(5):
        st.log("happening", id=2 + i, severity="minor", title="a leaf", text="t")
    assert tiers.reason(st) is None


# --- the world's own calls, on a meter (issue #5) ---------------------------------------------------------------------------------------
async def test_a_meters_large_call_has_room_whatever_the_agent_has_spent(tmp_path):
    st = state(tmp_path, daily_token_budget=1000, large_share=0.3)
    small, large, gm = routed(st)
    st.add_usage(1000, 0, "large")                       # the agent's day, and its large share, are gone
    meter = st.meter("builder", 500)
    large.queue(report(x="wise"))
    with gm_mod.spending(meter):
        assert await gm.ask("task", {"x": {"type": "string"}}, ["x"], "builder") == {"x": "wise"}
    assert small.calls == [] and len(large.calls) == 1 and not st.events_of(["tier_small"])
    assert meter.usage_today()["total_tokens"] > 0 and meter.usage_today()["calls"] == 1
    assert st.usage_today()["total_tokens"] == 1000 and st.usage_today()["large"]["calls"] == 1        # its own only


def test_a_meter_has_room_for_the_large_tier_until_it_is_spent(tmp_path):
    meter = state(tmp_path, llm_large_weight=10.0).meter("builder", 100)
    meter.add_usage(90, 9, "large")                      # tokens as they are: a meter's cap isn't weighted
    assert meter.large_room() and not meter.budget_exceeded()
    meter.add_usage(1, 0)
    assert not meter.large_room() and meter.budget_exceeded()
