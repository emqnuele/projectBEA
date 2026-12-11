"""Being with people in the game: knowing where they are, looking at them, staying with them."""

import asyncio
import time

import pytest

from src.core.skills.minecraft.people import People, find, nearby, side
from tests.test_minecraft_playing import finish, make, start, tool


def world(*people, yaw=0.0, **extra) -> dict:
    return {"player": {"uuid": "me", "name": "Bea", "position": {"x": 0, "y": 64, "z": 0},
                       "rotation": {"yaw": yaw, "pitch": 0}}, **extra,
            "people": list(people), "people_radius": 64}


def person(name="Marco", x=0.0, y=64.0, z=5.0, distance=5.0) -> dict:
    return {"name": name, "uuid": f"u-{name}", "pos": {"x": x, "y": y, "z": z}, "distance": distance}


# --- where they are ------------------------------------------------------------------


@pytest.mark.parametrize("x, z, where", [
    # yaw 0 looks at +z; west (-x) is on her right
    (0, 5, "in front of you"), (-5, 0, "on your right"), (5, 0, "on your left"),
    (0, -5, "behind you"), (-5, 5, "ahead on your right"), (5, -5, "behind you on your left"),
])
def test_the_side_somebody_is_on(x, z, where):
    assert side(world(), person(x=x, z=z)) == where


def test_the_side_turns_with_her_head():
    # yaw -90 looks at +x
    assert side(world(yaw=-90), person(x=5, z=0)) == "in front of you"
    assert side(world(yaw=450), person(x=5, z=0)) == "behind you"


def test_somebody_up_a_tower_is_above_her():
    assert side(world(), person(y=80)) == "in front of you, 16 above you"


def test_she_sees_if_they_are_coming_or_going():
    people = People()
    for second, distance in enumerate([5, 6, 8]):
        people.update(world(person(distance=distance)), now=100.0 + second)
    assert people.trend(person()) == "moving away"
    for second, distance in enumerate([7, 5, 3]):
        people.update(world(person(distance=distance)), now=103.0 + second)
    assert people.trend(person()) == "coming closer"


def test_somebody_standing_there_is_neither():
    people = People()
    for second in range(4):
        people.update(world(person(distance=5.2)), now=100.0 + second)
    assert people.trend(person()) == ""


def test_somebody_out_of_sight_is_forgotten():
    people = People()
    people.update(world(person()), now=100.0)
    people.update(world(), now=200.0)
    assert people._seen == {}


def test_everybody_near_is_in_every_frame():
    s = make()
    s.client.latest_state = world(person("Marco"), person("Luca", x=-40, z=0, distance=40))
    s.client.latest_state["players_online"] = [{"name": "Bea"}, {"name": "Marco"}, {"name": "Gino"}]
    now = s.live_state()
    assert "Marco 5m at (0, 64, 5), in front of you" in now
    assert "Luca 40m at (-40, 64, 0), on your right" in now
    assert "too far to see: Gino" in now


def test_nobody_near_is_said_too():
    s = make()
    s.client.latest_state = world()
    assert "people near you: nobody within 64 blocks" in s.live_state()


def test_a_jar_that_lists_no_people_still_shows_them():
    state = world()
    del state["people"], state["people_radius"]
    state["entities"] = [{"name": "Zombie", "distance": 2}, {**person(), "is_player": True}]
    assert [p["name"] for p in nearby(state)] == ["Marco"]
    assert find(state, "MARCO") and not find(state, "Zombie")


def test_a_state_with_holes_in_it_does_not_break_the_frame():
    s = make()
    s.client.latest_state = {"player": {}, "people": [{"name": "Marco"}]}
    assert "Marco" in s.live_state()


# --- looking at them -----------------------------------------------------------------


def wrote(name="Marco"):
    return {"text": "ciao", "author": {"uuid": "u", "name": name}, "distance": 5}


async def test_she_turns_to_whoever_writes_to_her():
    s = make()
    s.client.latest_state = world(person())
    s._on_chat(wrote())
    await asyncio.sleep(0)
    assert s.client.calls == [("look_at", {"player": "Marco"})]


async def test_she_turns_to_whoever_hits_her():
    s = make()
    s.client.latest_state = world(person())
    s._on_combat({"source": "player", "by": {"name": "Marco"}, "damage": 1, "health": 19})
    await asyncio.sleep(0)
    assert s.client.calls == [("look_at", {"player": "Marco"})]


async def test_she_does_not_look_for_somebody_who_is_not_there():
    s = make()
    s.client.latest_state = world()
    s._on_chat(wrote())
    await asyncio.sleep(0)
    assert s.client.calls == []


async def test_a_burst_of_lines_is_one_glance():
    s = make()
    s.client.latest_state = world(person())
    for _ in range(5):
        s._on_chat(wrote())
    await asyncio.sleep(0)
    assert len(s.client.calls) == 1


# --- staying with them ----------------------------------------------------------------


async def with_marco():
    s = make()
    s.client.latest_state = world(person())
    await tool(s, "follow_player").handler(name="Marco")
    return s


def free_for_a_while(s):
    s._idle_since = time.time() - 60


async def test_following_is_not_standing_still():
    s = await with_marco()
    free_for_a_while(s)
    assert "you are with Marco, following" in s.live_state()
    assert s._nudge() is None


async def test_following_the_one_she_already_follows_changes_nothing():
    """Asked again, the mod started the following over every few seconds."""
    s = await with_marco()
    sent = len(s.client.calls)
    result = await tool(s, "follow_player").handler(name=" marco ")
    assert result.startswith("SUCCESS") and "already following Marco" in result
    assert len(s.client.calls) == sent
    assert "following them around" in s.live_state()


async def test_following_somebody_else_is_a_new_following():
    s = await with_marco()
    s.client.latest_state = world(person(), person("Luca"))
    await tool(s, "follow_player").handler(name="Luca")
    assert s.client.calls[-1] == ("follow_player", {"name": "Luca"})


async def test_she_goes_back_to_them_after_doing_something_else():
    s = await with_marco()
    task = await start(s, "find_block", block="log")
    s._on_state(world(person()))
    await finish(s, task)
    assert "you go back to them" in s.live_state()
    free_for_a_while(s)
    s._on_state(world(person()))
    await s._returning
    assert s.client.calls[-1] == ("follow_player", {"name": "Marco"})
    assert "following them around" in s.live_state()


async def test_she_does_not_walk_off_mid_action():
    s = await with_marco()
    task = await start(s, "find_block", block="log")
    free_for_a_while(s)
    s._on_state(world(person()))
    assert s._returning is None
    await finish(s, task)


async def test_between_two_things_in_a_row_she_stays_put():
    s = await with_marco()
    await finish(s, await start(s, "find_block", block="log"))
    s._on_state(world(person()))
    assert s._returning is None


async def test_she_waits_for_somebody_who_is_not_in_sight():
    s = await with_marco()
    s._on_activity({"action": "follow_player", "result": "FAILURE_LOST", "message": "lost Marco"})
    free_for_a_while(s)
    s._on_state(world())
    assert s._returning is None
    s._on_state(world(person()))
    await s._returning
    assert s._following


async def test_stopping_is_leaving_them():
    s = await with_marco()
    await tool(s, "stop_moving").handler()
    free_for_a_while(s)
    s._on_state(world(person()))
    assert s.companion is None and s._returning is None


async def test_the_dashboard_stop_is_leaving_them_too():
    s = await with_marco()
    await s.stop_doing()
    assert s.companion is None


async def test_following_somebody_who_is_not_there_is_not_being_with_them():
    s = make()
    s.client.results["follow_player"] = "FAILURE_NOT_FOUND: can't see Marco"
    await tool(s, "follow_player").handler(name="Marco")
    assert s.companion is None


async def test_a_return_that_fails_is_not_tried_every_second():
    s = await with_marco()
    s._following = False
    s.client.results["follow_player"] = "FAILURE_DEAD: you are dead"
    free_for_a_while(s)
    s._on_state(world(person()))
    await s._returning
    tries = len(s.client.calls)
    s._on_state(world(person()))
    await asyncio.sleep(0)
    assert len(s.client.calls) == tries
