"""What a world's modules may know of its public life, and post where everyone reads (docs/DESIGN-modules.md, "News and posting"): the
`news` read (what modules' events said the public may see, of every agent, and what was written on fixtures) and the `post` proposal
(a page on a fixture, signed with a name the module gives). The shipped `paper` module is built on the two."""
import json
import time

import pytest

from app import leaving, modules as M, news, world_pack as W
from app.config import Settings
from tests.test_fixtures import act, build
from tests.test_modules import live

NOW = time.time()
RULE = {"name": "crier", "kind": "rule", "api": 2, "hooks": ["on_time"], "reads": ["time", "news"], "proposes": ["post"]}
RULE["proposes"].append("state")
SRC = "def on_time(ctx):\n    return {'state': {'n': len(ctx['news'])}}\n"


def posting(what):
    return f"def on_time(ctx):\n    return {{'post': {what!r}}}\n"


async def call(agent, m):
    from dataclasses import replace
    with agent.acting():
        return await M.call(agent.state, agent.s, M.runner_for(replace(agent.s, modules="on", module_runner="local")), m, "on_time", NOW)


@pytest.fixture
def world(tmp_path):
    yield build(tmp_path)
    W.set_active(W.load(Settings()))


def board(agent):
    with agent.acting():
        return leaving.fixture(agent.state, "notice board")["attrs"].get("pages", [])


async def post(agent, **post):
    m = live(agent.state, RULE, posting(post), author="library")
    r = await call(agent, m)
    agent.state.db.execute("DELETE FROM modules WHERE id = ?", (m["id"],))
    agent.state.db.commit()
    return r


@pytest.mark.asyncio
async def test_the_news_is_what_the_public_may_see_of_everyone_and_what_is_on_the_boards(world):
    wren, ivo = world.agents
    wren.state.remember(NOW - 3600, "observed", by="signs", item="rag", read={"line": "read the dust: thin", "public": "read the dust: thin (the ruins)"})
    wren.state.remember(NOW - 1800, "observed", by="signs", read={"line": "private line only"})          # nothing for the public: not news
    wren.state.remember(NOW - 1700, "say", text="A secret.", to=[], to_name="Ivo")                       # not a module's public event
    ivo.state.remember(NOW - 900, "sold", by="market", read={"public": "sold 3 x wire"})
    ivo.state.remember(NOW - 8 * 86400, "sold", by="market", read={"public": "sold a kettle"})           # more than a week ago
    await act(ivo, "use_item", item="notice board", write="Two lengths of wire at the lock-up.")
    with wren.acting():
        got = news.read(wren.state, NOW + 60)
    assert [(n["who"], n["text"]) for n in got] == [("Wren", "read the dust: thin (the ruins)"), ("Ivo", "sold 3 x wire"),
                                                    ("Ivo", "Two lengths of wire at the lock-up.")]
    assert got[2]["on"] == "notice board" and got[2]["where"] == "the ruins" and "on" not in got[0]
    assert got[0]["at"] == NOW - 3600 and set(got[0]) == {"who", "at", "text"}
    with ivo.acting():
        assert news.read(ivo.state, NOW + 60) == got                                                   # the same for whoever asks
    for i in range(news.MOST + 5):
        ivo.state.remember(NOW - 600 + i, "sold", by="market", read={"public": f"sold-lot-{i}-" + "x" * 300})
    with wren.acting():
        many = news.read(wren.state, NOW + 60)
    assert len(many) == news.MOST and many[-2]["text"].startswith(f"sold-lot-{news.MOST + 4}-") and len(many[-2]["text"]) == news.LINE + 3     # cut, with its dots
    assert (news.DAYS, news.MOST, news.LINE) == (7, 40, 200)


@pytest.mark.asyncio
async def test_a_module_reads_the_news(world):
    wren, ivo = world.agents
    ivo.state.remember(NOW - 900, "sold", by="market", read={"public": "sold 3 x wire"})
    m = live(wren.state, RULE, SRC, author="library")
    assert (await call(wren, m))["ok"]
    assert wren.state.module(m["id"])["state"] == {"n": 1}


@pytest.mark.asyncio
async def test_a_module_posts_a_page_on_a_fixture_once(world):
    wren, ivo = world.agents
    r = await post(wren, on="notice board", at="ruins", text="Fair on Thursday.", by="the crier")
    assert not r["refused"] and [(p["by"], p["text"], p["posted"]) for p in board(wren)] == [("the crier", "Fair on Thursday.", True)]
    assert (await post(ivo, on="notice board", at="ruins", text="Fair on Thursday.", by="the crier"))["refused"] == ""
    assert len(board(wren)) == 1                                                             # the same notice isn't pinned up twice
    assert (await post(ivo, on="Notice Board", at="ruins", text="x" * news.POST_MAX, by="the crier"))["refused"] == "" and len(board(wren)) == 2
    read = await act(ivo, "use_item", item="notice board", purpose="read")
    assert "- the crier, " in read and ": Fair on Thursday." in read                          # (how long ago depends on when the file was loaded)
    with wren.acting():
        assert [n["text"] for n in news.read(wren.state, time.time() + 5)] == []           # what a module posted is not itself news


@pytest.mark.asyncio
@pytest.mark.parametrize("bad, why", [
    ({"on": "notice board", "at": "ruins", "text": "", "by": "the crier"}, "`post` is {on, at, text, by}"),
    ({"on": "notice board", "at": "ruins", "text": "x" * 1201, "by": "the crier"}, "`post` is {on, at, text, by}"),
    ({"on": "notice board", "at": "ruins", "text": "Fair.", "by": "c" * 41}, "`post` is {on, at, text, by}"),
    ({"on": "notice board", "at": "ruins", "text": "Fair.", "by": ""}, "`post` is {on, at, text, by}"),
    ({"on": "notice board", "at": "ruins", "text": "Fair.", "by": "Ivo"}, "`post` is signed with a name of its own, not someone's who lives here"),
    ({"on": "notice board", "at": "ruins", "text": "Fair.", "by": "the crier", "more": 1}, "`post` is {on, at, text, by}"),
    ({"on": "notice board", "at": "shelter", "text": "Fair.", "by": "the crier"}, "nothing called 'notice board' stands at shelter to be written on"),
    ({"on": "rain gauge", "at": "ruins", "text": "Fair.", "by": "the crier"}, "nothing called 'rain gauge' stands at ruins to be written on"),
    ("Fair.", "`post` is {on, at, text, by}"),
])
async def test_a_post_that_isnt_one_is_refused(tmp_path, bad, why):
    world = build(tmp_path, [{"name": "notice board", "writable": True}, {"name": "rain gauge"}])
    try:
        r = await post(world.agents[0], **bad) if isinstance(bad, dict) else None
        if r is None:
            r = await call(world.agents[0], live(world.agents[0].state, RULE, posting(bad), author="library"))
        assert why in r["refused"] and board(world.agents[0]) == []
    finally:
        W.set_active(W.load(Settings()))


def test_posting_is_for_the_worlds_modules_and_has_a_days_limit():
    assert "post" in M.PROPOSES and "news" in M.READS and "post" not in M.AGENT_PROPOSES and "news" not in M.AGENT_READS
    assert (M.PER_DAY["post"], M.SHIPPED_PER_DAY["post"]) == (2, 12)


def test_a_post_is_checked_to_the_letter(world):
    """The edges of what `check` takes, and its words when it doesn't."""
    wren, _ = world.agents
    with wren.acting():
        st = wren.state
        ok = news.check(st, {"on": " Notice Board ", "at": " ruins ", "text": "Fair  on\nThursday.", "by": "c" * news.BY_MAX})
        assert ok == {"id": leaving.fixture(st, "notice board")["id"], "text": "Fair on Thursday.", "by": "c" * news.BY_MAX}
        for bad, why in (({"on": "notice board", "at": "ruins", "text": "Fair.", "by": "IVO"},
                          "`post` is signed with a name of its own, not someone's who lives here"),
                         (["on", "at", "text", "by"], f"`post` is {{on, at, text, by}}: a thing that stands at a place to be written on, up to "
                                                      f"{news.POST_MAX} characters, and a name of up to {news.BY_MAX}")):
            with pytest.raises(ValueError) as e:
                news.check(st, bad)
            assert str(e.value) == why


def test_putting_a_post_up_says_whether_it_went_up(world):
    wren, _ = world.agents
    with wren.acting():
        st = wren.state
        val = news.check(st, {"on": "notice board", "at": "ruins", "text": "Fair on Thursday.", "by": "the crier"})
        assert news.post(st, val, 1234.5) is True
        assert leaving.fixture(st, "notice board")["attrs"]["pages"] == [{"text": "Fair on Thursday.", "by": "the crier", "at": 1234.5, "posted": True}]
        assert news.post(st, val, 2000.0) is False and len(leaving.fixture(st, "notice board")["attrs"]["pages"]) == 1
        assert news.post(st, {**val, "id": val["id"] + 999}, 2000.0) is False                 # the thing is gone: nothing to write on
        assert news.post(st, {**val, "text": "Fair on Friday."}, 3000.0) is True


def at(st, kind, ts):
    st.db.execute("UPDATE events SET ts = ? WHERE id = (SELECT MAX(id) FROM events WHERE kind = ?)", (ts, kind))
    st.db.commit()


def test_the_news_goes_back_a_week_to_the_second_and_only_modules_events_count(world):
    wren, ivo = world.agents
    week = news.DAYS * 86400
    with wren.acting():
        for kind, ts, data in (("edge", NOW - week, {"by": "fair", "read": {"public": " The fair opened. "}}),
                               ("old", NOW - week - 0.5, {"by": "fair", "read": {"public": "Too long ago."}}),
                               ("own", NOW - 60, {"read": {"public": "Not a module's to tell."}}),
                               ("blank", NOW - 50, {"by": "fair", "read": {"public": "   "}}),
                               ("private", NOW - 40, {"by": "fair", "read": {"mine": "Only mine."}}),
                               ("bare", NOW - 30, {"by": "fair"})):
            wren.state.log(kind, **data)
            at(wren.state, kind, ts)
        assert news.read(wren.state, NOW) == [{"who": "Wren", "at": NOW - week, "text": "The fair opened."}]


def test_what_is_written_on_a_fixture_is_news_and_what_lies_about_is_not(world):
    wren, ivo = world.agents
    week = news.DAYS * 86400
    with wren.acting():
        st = wren.state
        board_ = leaving.fixture(st, "notice board")
        pages = [{"text": "On the edge.", "by": "Ivo", "at": NOW - week}, {"text": "Too old.", "by": "Ivo", "at": NOW - week - 0.5},
                 {"by": "", "at": NOW - 20}, {"text": "No date.", "by": "Ivo"}, {"text": "The paper.", "by": "the crier", "at": NOW - 10, "posted": True}]
        st.db.execute("UPDATE left_things SET attrs = ? WHERE id = ?", (json.dumps({**board_["attrs"], "pages": pages}), board_["id"]))
        cols = [c[1] for c in st.db.execute("PRAGMA table_info(left_things)") if c[1] not in ("id", "name", "attrs")]
        st.db.execute(f"INSERT INTO left_things ({', '.join(cols)}, name, attrs) SELECT {', '.join(cols)}, 'dropped note', ? FROM left_things "
                      "WHERE id = ?", (json.dumps({"pages": [{"text": "Lying about.", "by": "Ivo", "at": NOW - 5}]}), board_["id"]))
        st.db.commit()
        where = news.read(st, NOW)[0]["where"]
        assert news.read(st, NOW) == [{"who": "Ivo", "at": NOW - week, "text": "On the edge.", "on": "notice board", "where": where},
                                      {"who": "someone", "at": NOW - 20, "text": "", "on": "notice board", "where": where}]
        assert "ruins" in where


def test_with_no_world_running_the_news_is_the_acting_agent_s(tmp_path, monkeypatch):
    from app import others
    from tests.test_invented_places import make
    s, st, gm, agent = make(tmp_path)
    monkeypatch.setattr(others, "_world", [])                       # no world of several: the one agent is all there is
    st.log("fair", by="fair", read={"public": "The fair opened."})
    (n,) = news.read(st, time.time() + 1)
    assert n["who"] == W.active().agent.name and n["text"] == "The fair opened."
