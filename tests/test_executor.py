import pytest

from plan_chat.actions.executor import apply
from plan_chat.actions.models import ActionType, ProposedAction
from plan_chat.plan.store import PlanStore
from plan_chat.storage.db import get_connection


@pytest.fixture
def plan_store():
    store = PlanStore(get_connection(":memory:"))
    store.create_list("Work")
    store.create_list("Study")
    return store


def test_reopen_task(plan_store):
    item = plan_store.create_task("Work", "Buy milk")
    plan_store.complete_task(item.local_uid)
    [result] = apply([ProposedAction(type=ActionType.REOPEN_TASK, local_id=item.local_uid)], plan_store)
    assert result.success
    assert not result.item.is_completed


def test_step_lifecycle(plan_store):
    task = plan_store.create_task("Work", "Plan trip")
    [added] = apply(
        [ProposedAction(type=ActionType.ADD_STEP, local_id=task.local_uid, title="Book flight")], plan_store
    )
    step_uid = added.step.local_uid
    assert added.message == "Added step 'Book flight' to 'Plan trip'"

    [checked] = apply([ProposedAction(type=ActionType.COMPLETE_STEP, step_local_id=step_uid)], plan_store)
    assert checked.step.is_checked

    [unchecked] = apply([ProposedAction(type=ActionType.REOPEN_STEP, step_local_id=step_uid)], plan_store)
    assert not unchecked.step.is_checked

    [deleted] = apply([ProposedAction(type=ActionType.DELETE_STEP, step_local_id=step_uid)], plan_store)
    assert deleted.step.display_name == "Book flight"  # pre-delete snapshot, for the sync step
    assert plan_store.steps_for_task(task.local_uid) == []


def test_delete_task_keeps_pre_delete_snapshot(plan_store):
    item = plan_store.create_task("Work", "Buy milk")
    [result] = apply([ProposedAction(type=ActionType.DELETE_TASK, local_id=item.local_uid)], plan_store)
    assert result.item.title == "Buy milk"
    assert plan_store.get_task(item.local_uid) is None


def test_update_description_lists_what_changed(plan_store):
    item = plan_store.create_task("Work", "Buy milk")
    action = ProposedAction(
        type=ActionType.UPDATE_TASK, local_id=item.local_uid, due_date="2026-12-02", importance="high"
    )
    [result] = apply([action], plan_store)
    assert result.message == "Updated 'Buy milk' (due 2026-12-02, marked important)"


def test_move_task_resets_step_links_so_they_are_recreated(plan_store):
    task = plan_store.create_task("Work", "Plan trip")
    step = plan_store.create_step(task.local_uid, "Book flight")
    plan_store.mark_step_synced(step.local_uid, "remote-step-1")
    apply([ProposedAction(type=ActionType.MOVE_TASK, local_id=task.local_uid, target_list_name="Study")], plan_store)
    moved_step = plan_store.get_step(step.local_uid)
    assert moved_step.graph_checklist_item_id is None
    assert moved_step.sync_status == "pending"
