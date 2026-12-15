"""The shipped `signs` module (docs/DESIGN-regularities.md): a world's regularities, from its data, read with a carried thing. What is
hidden (a cycle, one sign following another) is never said; only what a reading shows."""
import pytest

from app import modules as M
from app import tools as T
from tests.test_modules import live, modular

HOUR = 3600.0
T0 = 1_800_000_000.0 - 1_800_000_000.0 % (24 * HOUR)        # a time on a whole number of hours since the epoch
TIDE = "the tide; with tide staff; at scrapyard, market; shows very low, low, half, high, very high; every 12 hours from 0"
BIRDS = "the birds; with field glasses; at scrapyard; shows none, a few, many; against the tide by 1 hours"
DUST = "the dust; with rag; shows still, thin, thick; every 30 hours from 6; off 0.3"


def code():
    out = {}
    exec(M.library("signs")[1], out)
    return out


G = code()


def signs(st, *lines, uses=("tide staff", "field glasses", "rag")):
    man, src = M.library("signs")
    man.pop("reason", None)
    return live(st, {**man, "params": {"signs": list(lines), "uses": list(uses)}}, src, author="library")


def use(agent, **args):
    return T.REGISTRY["use_item"][1](agent.ctx, args)


# --- the data ---------------------------------------------------------------------------------------------------------------------
def test_a_sign_is_read_from_a_line_of_the_worlds_data():
    assert G["parse"](TIDE) == {"name": "the tide", "item": "tide staff", "places": ["scrapyard", "market"],
                                "levels": ["very low", "low", "half", "high", "very high"], "period": 12.0, "phase": 0.0,
                                "follows": "", "lag": 0.0, "invert": False, "noise": 0.0}
    assert G["parse"](BIRDS) == {"name": "the birds", "item": "field glasses", "places": ["scrapyard"], "levels": ["none", "a few", "many"],
                                 "period": 0.0, "phase": 0.0, "follows": "the tide", "lag": 1.0, "invert": True, "noise": 0.0}
    d = G["parse"](DUST)
    assert (d["places"], d["period"], d["phase"], d["noise"]) == ([], 30.0, 6.0, 0.3)
    assert G["parse"]("the well; with stick; shows low, high; after the tide by 2.5 hours")["invert"] is False
    for bad in ("", "the tide", "the tide; with staff", "the tide; with staff; shows low", "x; with y; shows a, b; every 0 hours from 0",
                "x; with y; shows a, b", "x; with y; shows a, b; every soon", "x; with y; shows a, b, c, d, e, f, g, h; every 5 hours from 0",
                "x; with y; shows a, b; every 5 hours from 0; off 0.9", 7):
        assert G["parse"](bad) is None


def test_a_cycle_rises_and_falls_once_a_period():
    tide = G["parse"](TIDE)
    read = [G["level"]([tide], tide, T0 + h * HOUR) for h in range(13)]
    assert read == [0, 0, 1, 2, 3, 4, 4, 4, 3, 2, 1, 0, 0]                    # lowest at the phase, highest half a period on
    assert G["level"]([tide], tide, T0 + 12 * HOUR) == G["level"]([tide], tide, T0)


def test_a_sign_that_follows_another_runs_behind_it_and_perhaps_the_other_way_up():
    tide, birds = G["parse"](TIDE), G["parse"](BIRDS)
    both = [tide, birds]
    assert [G["level"](both, birds, T0 + h * HOUR) for h in (1, 4, 7, 10)] == [2, 1, 0, 1]   # many when the tide was lowest an hour ago
    lost = G["parse"]("the owls; with field glasses; shows none, some; after the moon by 1 hours")
    assert G["level"]([lost], lost, T0) == 0                                  # what it follows isn't there: it never moves
    loop = G["parse"]("a; with x; shows lo, hi; after a by 1 hours")
    assert G["level"]([loop], loop, T0) == 0                                  # nor does one that follows itself


def test_noise_moves_some_readings_one_level_the_same_for_all_in_the_hour():
    dust = G["parse"](DUST)
    true = lambda t: G["level"]([{**dust, "noise": 0.0}], {**dust, "noise": 0.0}, t)   # noqa: E731
    seen = [(G["level"]([dust], dust, T0 + h * HOUR), true(T0 + h * HOUR)) for h in range(200)]
    off = [abs(a - b) for a, b in seen]
    assert set(off) == {0, 1} and 30 <= sum(off) <= 90                       # about three in ten, never by more than one, never out of range
    assert all(0 <= a <= 2 for a, _ in seen)
    assert G["level"]([dust], dust, T0 + 100) == G["level"]([dust], dust, T0 + 3500)


# --- a reading ---------------------------------------------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_a_reading_says_what_is_seen_and_logs_it(tmp_path, monkeypatch):
    s, st, agent = modular(tmp_path)
    signs(st, TIDE, BIRDS)
    st.add_item("tide staff", 1, "tool")
    st.update_agent(location="scrapyard")
    monkeypatch.setattr("time.time", lambda: T0 + 5 * HOUR)
    r = await use(agent, item="tide staff", purpose="read the water")
    assert r.text == "At the scrapyard, your tide staff shows the tide: very high." and not r.followup
    (e,) = st.events_of(["observed"], 5)
    assert {k: e["data"][k] for k in ("item", "place", "shown")} == {"item": "tide staff", "place": "scrapyard", "shown": {"the tide": "very high"}}
    assert e["data"]["read"] == {"line": "read the tide: very high (the scrapyard)", "public": "read the tide: very high (the scrapyard)"}
    assert st.expectations() == []
    assert st.find_item("tide staff")[0]["qty"] == 1


@pytest.mark.asyncio
async def test_a_prediction_is_settled_by_the_reading(tmp_path, monkeypatch):
    s, st, agent = modular(tmp_path)
    signs(st, TIDE)
    st.add_item("tide staff", 1, "tool")
    st.update_agent(location="scrapyard")
    monkeypatch.setattr("time.time", lambda: T0 + 5 * HOUR)
    r = await use(agent, item="tide staff", purpose="read the water", expect="Half")
    assert r.text == "At the scrapyard, your tide staff shows the tide: very high. You expected half."
    r = await use(agent, item="tide staff", purpose="read the water", expect="high")
    r = await use(agent, item="tide staff", purpose="read the water", expect="very high")
    assert r.text == "At the scrapyard, your tide staff shows the tide: very high, as you expected."
    got = [(e["kind"], e["subject"], e["expected"], e["actual"], e["error"], e["direction"]) for e in reversed(st.expectations())]
    assert got == [("reading", "the tide", "half", "very high", 2, "higher"), ("reading", "the tide", "high", "very high", 1, None),
                   ("reading", "the tide", "very high", "very high", 0, None)]
    monkeypatch.setattr("time.time", lambda: T0)
    await use(agent, item="tide staff", purpose="read", expect="half")
    assert st.expectations()[0]["direction"] == "lower" and st.expectations()[0]["error"] == -2


@pytest.mark.asyncio
async def test_a_guess_that_isnt_one_of_its_words_is_told_the_words_and_settles_nothing(tmp_path, monkeypatch):
    s, st, agent = modular(tmp_path)
    signs(st, TIDE)
    st.add_item("tide staff", 1, "tool")
    st.update_agent(location="market")
    monkeypatch.setattr("time.time", lambda: T0)
    r = await use(agent, item="tide staff", purpose="read", expect="rising fast")
    assert r.text == ("At the market, your tide staff shows the tide: very low. (To say what you expect, use one of the words it can "
                      "show: very low, low, half, high, very high.)")
    assert st.expectations() == []


@pytest.mark.asyncio
async def test_where_it_cant_be_read_it_says_where_it_can(tmp_path):
    s, st, agent = modular(tmp_path)
    signs(st, TIDE, DUST, "junk line")
    st.add_item("tide staff", 1, "tool")
    st.add_item("rag", 1, "tool")
    r = await use(agent, item="tide staff", purpose="read")
    assert r.text == "Your tide staff shows nothing here. It shows the tide at: scrapyard, market." and r.followup is False
    assert st.events_of(["observed"], 5) == []
    assert (await use(agent, item="rag", purpose="hold it up")).text.startswith("At home, your rag shows the dust: ")


@pytest.mark.asyncio
async def test_one_thing_may_read_two_signs_and_a_thing_with_no_sign_says_so(tmp_path, monkeypatch):
    s, st, agent = modular(tmp_path)
    signs(st, TIDE, "the birds; with tide staff; at scrapyard; shows none, a few, many; against the tide by 1 hours", uses=("tide staff", "old hat"))
    st.add_item("tide staff", 1, "tool")
    st.add_item("old hat", 1, "tool")
    st.update_agent(location="scrapyard")
    monkeypatch.setattr("time.time", lambda: T0 + HOUR)
    r = await use(agent, item="tide staff", purpose="look", expect="many")
    assert r.text == "At the scrapyard, your tide staff shows the tide: very low; the birds: many. (Say what you expect when it shows one thing.)"
    (e,) = st.events_of(["observed"], 5)
    assert e["data"]["shown"] == {"the tide": "very low", "the birds": "many"} and st.expectations() == []
    assert (await use(agent, item="old hat", purpose="wear")).text == "Your old hat shows nothing."


# --- in Pip's world ------------------------------------------------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_in_pips_world_the_tide_and_the_birds_are_read_on_the_marsh(tmp_path, monkeypatch):
    import os
    from app import loop, world_pack as W
    from app.config import Settings
    from app.llm.fake import FakeBackend
    monkeypatch.delenv("TOOLS", raising=False)
    os.makedirs(tmp_path / "data")
    s = Settings(world_pack="worlds/pip", db_path=str(tmp_path / "data" / "agent.db"), persona_path="/nonexistent", pacing="manual",
                 min_tick_interval=0, modules="on", module_library="on", module_runner="local", reflect_hour=99)
    try:
        w = loop.build(s, FakeBackend())
        by = {a.identity.key: a for a in w.agents}
        oriel, tansy, pip = by["oriel"], by["tansy"], by["pip"]
        await w.step()
        for a in (oriel, tansy):
            await a.step()
        low = 12.4 * HOUR * 40000 + 3 * HOUR                                  # the tide's hidden low
        monkeypatch.setattr("time.time", lambda: low + 6.2 * HOUR)

        async def read(agent, **args):
            with agent.acting():
                return (await T.REGISTRY["use_item"][1](agent.ctx, args)).text
        got = await read(oriel, item="tide staff", purpose="read the water")
        assert got in ("At home, your tide staff shows the tide: very high.", "At home, your tide staff shows the tide: high.")   # now and then one off
        assert await read(tansy, item="field glasses", purpose="look for birds") == \
            "Your field glasses shows nothing here. It shows the birds on the flats at: Oriel Vantosh's home."
        tansy.state.update_agent(location="Oriel Vantosh's home")
        monkeypatch.setattr("time.time", lambda: low + HOUR)
        assert (await read(tansy, item="field glasses", purpose="look for birds")).endswith("your field glasses shows the birds on the flats: many.")
        assert pip.state.find_item("tide staff")[0] is None and oriel.state.find_item("tide staff")[0]["qty"] == 1
    finally:
        W.set_active(W.load(Settings()))


def test_every_line_of_both_worlds_signs_is_a_sign_and_its_item_is_one_the_module_answers_for():
    import json
    for pack in ("worlds/pip", "worlds/ashfall"):
        (entry,) = [m for m in json.load(open(pack + "/world.json"))["modules"] if isinstance(m, dict) and m["module"] == "std:signs"]
        parsed = [G["parse"](line) for line in entry["params"]["signs"]]
        assert all(parsed) and len(parsed) == 2, pack
        assert {s["item"] for s in parsed} == set(entry["params"]["uses"]), pack
        assert all(not s["follows"] or s["follows"] in {o["name"] for o in parsed} for s in parsed), pack
