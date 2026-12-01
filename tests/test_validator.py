import pytest

from plan_chat.actions.models import ActionType, ProposedAction
from plan_chat.actions.validator import validate
from plan_chat.plan.store import PlanStore
from plan_chat.storage.db import get_connection


@pytest.fixture
def plan_store():
    conn = get_connection(":memory:")
    store = PlanStore(conn)
    store.create_list("Work")
    store.create_list("Study")
    return store


def test_create_task_requires_title(plan_store):
    action = ProposedAction(type=ActionType.CREATE_TASK, list_name="Work", title=None)
    valid, rejected = validate([action], plan_store)
    assert valid == []
    assert len(rejected) == 1


def test_create_task_rejects_unknown_list(plan_store):
    action = ProposedAction(type=ActionType.CREATE_TASK, list_name="Personal", title="Buy milk")
    valid, rejected = validate([action], plan_store)
    assert valid == []
    assert "Personal" in rejected[0][1]


def test_complete_task_rejects_hallucinated_local_id(plan_store):
    action = ProposedAction(type=ActionType.COMPLETE_TASK, local_id="does-not-exist")
    valid, rejected = validate([action], plan_store)
    assert valid == []
    assert "does-not-exist" in rejected[0][1]


def test_complete_task_accepts_real_local_id(plan_store):
    item = plan_store.create_task("Work", "Buy milk")
    action = ProposedAction(type=ActionType.COMPLETE_TASK, local_id=item.local_uid)
    valid, rejected = validate([action], plan_store)
    assert valid == [action]
    assert rejected == []


def test_move_task_requires_valid_target_list(plan_store):
    item = plan_store.create_task("Work", "Buy milk")
    action = ProposedAction(type=ActionType.MOVE_TASK, local_id=item.local_uid, target_list_name="Personal")
    valid, rejected = validate([action], plan_store)
    assert valid == []
    assert len(rejected) == 1


def test_malformed_due_date_is_stripped_not_rejected(plan_store):
    action = ProposedAction(type=ActionType.CREATE_TASK, list_name="Work", title="Buy milk", due_date="tomorrow")
    valid, rejected = validate([action], plan_store)
    assert rejected == []
    assert valid[0].due_date is None


def test_update_task_with_nothing_to_change_is_rejected(plan_store):
    item = plan_store.create_task("Work", "Buy milk")
    action = ProposedAction(type=ActionType.UPDATE_TASK, local_id=item.local_uid, title="", notes="")
    valid, rejected = validate([action], plan_store)
    assert valid == []
    assert "change" in rejected[0][1]


def test_invalid_importance_is_dropped(plan_store):
    item = plan_store.create_task("Work", "Buy milk")
    action = ProposedAction(type=ActionType.UPDATE_TASK, local_id=item.local_uid, importance="URGENT!!", title="x")
    valid, _ = validate([action], plan_store)
    assert valid[0].importance is None


def test_add_step_requires_real_parent_task_and_text(plan_store):
    item = plan_store.create_task("Work", "Plan trip")
    ok = ProposedAction(type=ActionType.ADD_STEP, local_id=item.local_uid, title="Book flight")
    no_text = ProposedAction(type=ActionType.ADD_STEP, local_id=item.local_uid, title="")
    bad_parent = ProposedAction(type=ActionType.ADD_STEP, local_id="nope", title="Book flight")
    valid, rejected = validate([ok, no_text, bad_parent], plan_store)
    assert valid == [ok]
    assert len(rejected) == 2


def test_step_action_rejects_step_from_another_task(plan_store):
    trip = plan_store.create_task("Work", "Plan trip")
    other = plan_store.create_task("Work", "Other")
    step = plan_store.create_step(trip.local_uid, "Book flight")
    action = ProposedAction(type=ActionType.COMPLETE_STEP, local_id=other.local_uid, step_local_id=step.local_uid)
    valid, rejected = validate([action], plan_store)
    assert valid == []
    assert "doesn't belong" in rejected[0][1]


def test_step_action_rejects_hallucinated_step_id(plan_store):
    trip = plan_store.create_task("Work", "Plan trip")
    action = ProposedAction(type=ActionType.DELETE_STEP, local_id=trip.local_uid, step_local_id="ghost123")
    valid, rejected = validate([action], plan_store)
    assert valid == []
    assert "ghost123" in rejected[0][1]
