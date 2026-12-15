"""Going somewhere nobody has named (docs/DESIGN-invented-places.md, "Striking out"): `go_to` a direction from a place the agent
knows ("north of the woods", "past the junkyard"). The agent says only which way; what is there is the world's to design, on
arrival, as it designs a place a character spoke of."""
import random
import time

import pytest

from app import frontier as F, invented_places as IP, places
from tests.test_invented_places import call, make

DAY = 86400


def test_a_direction_from_a_known_place_is_read_and_nothing_else_is(tmp_path):
    s, st, gm, agent = make(tmp_path)
    ways = {"north of the woods": ("north", "woods"), "North past the Woods": ("north", "woods"), "past the junkyard": ("beyond", "junkyard"),
            "beyond the junkyard": ("beyond", "junkyard"), "somewhere south-west of the woods": ("southwest", "woods"),
            "further east from the junkyard": ("east", "junkyard"), "west of home": ("west", places.home_key())}
    for said, way in ways.items():
        assert F.parse(st, agent.library, said) == way, said
    for said in ("the woods", "north", "north of nowhere", "north of", "Saltholm", "the northern woods", "", "upstairs of the woods", None):
        assert F.parse(st, agent.library, said) is None, said


@pytest.mark.asyncio
async def test_go_to_a_direction_walks_out_past_the_place_to_somewhere_only_placed_not_described(tmp_path):
    s, st, gm, agent = make(tmp_path, work_speed=1)
    woods = places.registry(st, s, agent.library)["woods"].walk_minutes
    r = await call(agent, "go_to", place="north of the woods")
    rec = st.place_row("north of the woods")
    assert rec["status"] == "heard" and rec["core"] == "north of the woods" and rec["distance"] == "far"
    assert woods + F.FURTHER[0] <= rec["walk_minutes"] <= min(IP.WALK_CAP, woods + F.FURTHER[1])
    assert rec["mentions"][0]["by"] == F.BY and rec["mentions"][0]["there"] == "somewhere north of the woods that no one has spoken of"
    assert r.text.startswith(f"you set off for north of the woods; you'll be there in about {round(rec['walk_minutes'])} min.") and not r.followup
    assert st.session()["target"] == "north of the woods"
    (e,) = st.events_of(["struck_out"], 5)
    assert e["data"] == {"place": "north of the woods", "way": "north", "from": "woods"}


@pytest.mark.asyncio
async def test_the_same_way_is_the_same_place_and_one_new_way_a_day(tmp_path, monkeypatch):
    s, st, gm, agent = make(tmp_path, work_speed=1)
    now = time.time()
    with_rng = random.Random(1)
    first, why = F.strike_out(st, s, agent.library, "north", "woods", now, with_rng)
    assert why == "" and first["key"] == "north of the woods"
    again, why = F.strike_out(st, s, agent.library, "north", "woods", now + 60, with_rng)
    assert why == "" and again["key"] == first["key"] and again["walk_minutes"] == first["walk_minutes"] and len(st.place_rows()) == 1
    none, why = F.strike_out(st, s, agent.library, "beyond", "junkyard", now + 120, with_rng)
    assert none is None and why == "you've struck out somewhere new once today already; go there first, or try another way tomorrow"
    r = await call(agent, "go_to", place="past the junkyard")
    assert r.text == why and r.followup and st.session() is None
    other, why = F.strike_out(st, s, agent.library, "beyond", "junkyard", now + DAY + 1, with_rng)
    assert why == "" and other["key"] == "beyond the junkyard" and F.PER_DAY == 1
    assert places.label("beyond the junkyard") == "beyond the junkyard"
    far, _ = F.strike_out(st, s, agent.library, *F.parse(st, agent.library, "north of north of the woods"), now + 3 * DAY, with_rng)   # on from there
    assert far["key"] == "north of north of the woods" and far["walk_minutes"] <= IP.WALK_CAP


@pytest.mark.asyncio
async def test_no_room_for_more_places_says_so_and_a_named_place_still_wins(tmp_path):
    s, st, gm, agent = make(tmp_path, work_speed=1, invented_places_max=0)
    r = await call(agent, "go_to", place="north of the woods")
    assert r.text == "there's nowhere new to find out that way just now" and r.followup and st.place_rows() == []
    r = await call(agent, "go_to", place="the woods")
    assert r.text.startswith("you set off for the woods")
    r = await call(agent, "go_to", place="north of Atlantis")
    assert r.text.startswith("error: you don't know a place called 'north of Atlantis'")


@pytest.mark.asyncio
async def test_arriving_the_world_designs_what_is_there(tmp_path):
    s, st, gm, agent = make(tmp_path, work_speed=1)
    rec, _ = F.strike_out(st, s, agent.library, "north", "woods", time.time(), random.Random(2))
    seen = {}

    class GM:
        async def design_place(self, label, said, items):
            seen["label"], seen["said"] = label, said
            return {"kind": "wild", "description": "A burn of young birch above a dry stream bed.", "loot": []}
    made = await IP.realise(st, GM(), rec["key"], places.label(rec["key"]))
    assert seen == {"label": "north of the woods", "said": [f"{F.BY} says: somewhere north of the woods that no one has spoken of"]}
    assert made["status"] == "real" and made["description"].startswith("A burn of young birch")


def test_go_to_says_a_direction_can_be_tried():
    from app import tools as T
    assert ('Or a direction from a place you know ("north of", "past" or "beyond" it), to see what lies that way: one new way a day.'
            in T.REGISTRY["go_to"][0].description)
