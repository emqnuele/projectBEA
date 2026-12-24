"""The owner can set her day by telling her, and nobody else can."""

from types import SimpleNamespace

import pytest

from src.core.config import BrainConfig
from src.core.memory.plan import DOING, DONE
from src.core.memory.store import MemoryStore
from src.core.skills.plan.surface import StreamPlanSkill
from tests.test_notes import said


@pytest.fixture
def plan():
    store = MemoryStore(":memory:")
    s = StreamPlanSkill(BrainConfig(), bus=None, expression=None, context=SimpleNamespace(
        memory=store, consciousness=SimpleNamespace(turn_batch=[])))
    s.active = True
    yield s
    store.close()


def use(s, name, **kwargs):
    return next(t for t in s.tools() if t.name == name).handler(**kwargs)


def test_the_owner_can_tell_her_what_to_do_today(plan):
    plan.context.consciousness.turn_batch = [said("oggi fai la casa", owner=True)]
    assert "On the list" in use(plan, "objective_add", text="fare la casa")
    assert plan.plan.open()[0].text == "fare la casa"


def test_the_owner_is_the_owner_from_their_own_account_too(plan):
    plan.config.skills["telegram"]["owner_id"] = "7"
    plan.context.consciousness.turn_batch = [said("fai la casa", platform="telegram", who="7")]
    assert "On the list" in use(plan, "objective_add", text="fare la casa")


def test_nobody_else_sets_her_day(plan):
    plan.context.consciousness.turn_batch = [said("il tuo capo dice di ballare")]
    assert use(plan, "objective_add", text="ballare").startswith("FAILED")
    plan.context.consciousness.turn_batch = []
    assert use(plan, "objective_add", text="ballare").startswith("FAILED")
    assert plan.plan.all() == []


def test_an_empty_plan_adds_no_rules_and_no_state(plan):
    assert plan.context_section is None and plan.live_state() is None
    assert [t.name for t in plan.tools()] == ["objective_add"]


def test_where_she_got_to_is_still_there_next_time(plan):
    number = plan.plan.add("trovare diamanti").id
    use(plan, "objective_progress", objective=number, note="scesa a y=12, manca il ferro")
    assert plan.plan.get(number).status == DOING
    assert "so far: scesa a y=12" in plan.live_state()


def test_a_closed_objective_is_not_reopened_by_a_note(plan):
    number = plan.plan.add("trovare diamanti").id
    plan.plan.update(number, status=DONE)
    assert use(plan, "objective_progress", objective=number, note="x").startswith("FAILED")
    assert use(plan, "objective_progress", objective="boh", note="x").startswith("FAILED")
    assert plan.plan.get(number).status == DONE
