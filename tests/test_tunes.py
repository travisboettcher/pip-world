"""Tunes (docs/DESIGN-art.md, "Tunes"): a third thing to make beside pictures and writing. A tune is a line of notes in a plain
notation, checked by the engine, kept in the gallery and played by the dashboard. `write_piece` carries it: no new tool."""
import pytest
from fastapi.testclient import TestClient

from app import tools as T, tunes
from tests.test_art import call, drawer


def test_a_tune_is_notes_with_lengths_and_rests_tidied_into_one_form():
    assert tunes.clean("c4 D4:2  e4:0.5 | - f#4 Bb3:1.5 -:2") == ("C4 D4:2 E4:0.5 - F#4 Bb3:1.5 -:2", "")
    assert tunes.clean("C4 D4") == ("C4 D4", "") and tunes.clean("C4:1 D4:1.0")[0] == "C4 D4"
    assert tunes.clean(" ".join(["G4"] * tunes.MOST))[1] == ""


@pytest.mark.parametrize("raw, why", [
    ("", "a tune is at least 2 notes"), ("C4", "a tune is at least 2 notes"), ("- - -", "a tune is at least 2 notes"),
    ("C4 H4", "'H4' isn't a note"), ("C4 D9", "'D9' isn't a note"), ("C4 D4:0", "'D4:0' isn't a note"), ("C4 D4:9", "'D4:9' isn't a note"),
    ("C4 D4:x", "'D4:x' isn't a note"), ("C4 do re mi", "'do' isn't a note"), (None, "a tune is at least 2 notes"),
    (" ".join(["G4"] * 97), "a tune is at most 96 notes and rests"),
])
def test_what_isnt_a_tune_says_why(raw, why):
    tune, said = tunes.clean(raw)
    assert tune == "" and said.startswith(why)
    assert "C4 D4:2 E4 - G4:0.5" in tunes.clean("zz")[1]                                    # and shows the form


def test_the_notes_of_a_tune_for_whatever_plays_it():
    assert tunes.notes("A4 C4:2 - F#4:0.5 Bb3") == [{"hz": 440.0, "beats": 1.0}, {"hz": 261.63, "beats": 2.0}, {"hz": None, "beats": 1.0},
                                                   {"hz": 369.99, "beats": 0.5}, {"hz": 233.08, "beats": 1.0}]
    assert tunes.notes("A2 A6")[0]["hz"] == 110.0 and tunes.notes("A2 A6")[1]["hz"] == 1760.0
    assert tunes.beats("A4 C4:2 - F#4:0.5 Bb3") == 5.5 and (tunes.MOST, tunes.LEAST) == (96, 2)


@pytest.mark.asyncio
async def test_a_tune_is_written_with_write_piece_and_kept_in_the_gallery(tmp_path):
    s, st, agent = await drawer(tmp_path)
    r = await call(agent, "write_piece", title="Rain on tin", kind="tune", text="e4 e4 g4:2 | - e4 d4 c4:2")
    assert r.text == "you finish a tune, #1: Rain on tin (7 notes and rests, 9 beats). It's in your gallery, where it can be played."
    (w,) = st.works()
    assert (w["kind"], w["title"], w["body"]) == ("tune", "Rain on tin", "E4 E4 G4:2 - E4 D4 C4:2")
    (e,) = st.events_of(["made_work"], 5)
    assert e["data"]["what"] == "tune" and e["data"]["text"] == "E4 E4 G4:2 - E4 D4 C4:2"
    assert "- #1 Rain on tin (tune)" in agent._gallery()
    st.db.execute("UPDATE works SET ts = ts - 86400")
    bad = await call(agent, "write_piece", title="Wrong", kind="tune", text="la la la")
    assert bad.text.startswith("that isn't a tune yet: 'la' isn't a note") and bad.followup and len(st.works()) == 1
    assert (await call(agent, "write_piece", title="Odd", kind="opera", text="C4 D4 E4 F4 G4 A4 B4")).text == "a piece is writing or a tune"
    plain = await call(agent, "write_piece", title="Brass", kind="writing", text="A poem about brass, quite long enough to keep.")
    assert "finish a piece, #2" in plain.text and st.works()[0]["kind"] == "writing"


def test_the_gallery_serves_a_tune_with_its_notes(tmp_path):
    from app.config import Settings
    from app.llm.fake import FakeBackend
    from app.main import create_app
    s = Settings(db_path=str(tmp_path / "t.db"), persona_path="/x", pacing="manual")
    with TestClient(create_app(s, FakeBackend())) as client:
        st = client.app.state.agent.state
        st.add_work("tune", "Rain on tin", "A4 C4:2")
        poem = st.add_work("writing", "A poem", "line one and line two")
        got = client.get("/works/1").json()
        assert got["kind"] == "tune" and got["notes"] == [{"hz": 440.0, "beats": 1.0}, {"hz": 261.63, "beats": 2.0}]
        assert [w["body"] for w in client.get("/works?kind=tune").json()] == ["A4 C4:2"]
        assert len(client.get("/works").json()) == 2 and client.get("/works/1.svg").status_code == 404
        assert "notes" not in client.get(f"/works/{poem}").json()


def test_the_tool_says_how_a_tune_is_written():
    spec = T.REGISTRY["write_piece"][0]
    assert spec.parameters["properties"]["kind"]["enum"] == ["writing", "tune"]
    assert "C4 D4:2 E4 - G4:0.5" in spec.parameters["properties"]["kind"]["description"]
