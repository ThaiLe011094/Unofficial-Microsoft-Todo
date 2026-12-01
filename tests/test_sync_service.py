import pytest

from plan_chat.graph.sync_service import GraphSyncService
from plan_chat.plan.models import PlanList
from plan_chat.plan.store import PlanStore
from plan_chat.storage.db import get_connection
from tests.fakes import FakeGraphClient


@pytest.fixture
def plan_store():
    conn = get_connection(":memory:")
    return PlanStore(conn)


@pytest.fixture
def fake_client():
    return FakeGraphClient()


@pytest.fixture
def sync(fake_client, plan_store):
    return GraphSyncService(fake_client, plan_store)


def _linked_list(fake_client, plan_store, name: str) -> PlanList:
    """Convenience for tests that just need a list that's already linked to Graph,
    without exercising pull_all()'s own list-discovery/linking logic."""
    remote = fake_client.create_task_list(name)
    return plan_store.create_list(name, graph_list_id=remote["id"])


def _synced_task(sync, plan_store, list_name: str, title: str):
    item = plan_store.create_task(list_name, title)
    sync.push_task(item)
    return plan_store.get_task(item.local_uid)


# -- pull_all: lists ----------------------------------------------------------------


def test_pull_all_discovers_remote_lists(sync, fake_client, plan_store):
    fake_client.create_task_list("Personal")
    fake_client.create_task_list("Groceries")

    sync.pull_all()

    names = {plan_list.name for plan_list in plan_store.all_lists()}
    assert names == {"Personal", "Groceries"}
    assert all(plan_list.graph_list_id for plan_list in plan_store.all_lists())


def test_pull_all_records_wellknown_default_list(sync, fake_client, plan_store):
    fake_client.create_task_list("Tasks", wellknown="defaultList")
    fake_client.create_task_list("Groceries")

    sync.pull_all()

    assert plan_store.default_list().name == "Tasks"
    assert plan_store.get_list("Groceries").wellknown_list_name is None


def test_pull_all_links_unlinked_local_list_with_same_name(sync, fake_client, plan_store):
    plan_store.create_list("Work")  # created locally before ever syncing
    fake_client.create_task_list("Work")  # the same list, already real, discovered on pull

    sync.pull_all()

    lists = plan_store.all_lists()
    assert len(lists) == 1  # not duplicated
    assert lists[0].graph_list_id is not None


def test_pull_all_pushes_purely_local_list_with_no_remote_counterpart(sync, fake_client, plan_store):
    plan_store.create_list("Brand New")

    sync.pull_all()

    assert plan_store.get_list("Brand New").graph_list_id is not None
    assert any(remote["displayName"] == "Brand New" for remote in fake_client.list_task_lists())


def test_pull_all_removes_list_deleted_remotely(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    _synced_task(sync, plan_store, "Work", "Buy milk")

    fake_client.delete_task_list(work.graph_list_id)
    sync.pull_all()

    assert plan_store.get_list_by_id(work.id) is None
    assert plan_store.all_tasks() == []


def test_pull_all_applies_remote_rename(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    fake_client.update_task_list(work.graph_list_id, "Office")

    sync.pull_all()

    assert plan_store.get_list_by_id(work.id).name == "Office"


# -- pull_all: tasks ------------------------------------------------------------------


def test_pull_all_discovers_new_remote_task_with_all_fields(sync, fake_client, plan_store):
    remote_list = fake_client.create_task_list("Work")
    fake_client.create_task(
        remote_list["id"],
        {
            "title": "Buy milk",
            "status": "notStarted",
            "importance": "high",
            "body": {"content": "2 litres", "contentType": "text"},
            "createdDateTime": "2021-12-16T03:57:14.5226374Z",
        },
    )

    sync.pull_all()

    [task] = plan_store.all_tasks("Work")
    assert task.title == "Buy milk"
    assert task.importance == "high"
    assert task.notes == "2 litres"
    assert task.created_at.startswith("2021-12-16T03:57:14")
    assert task.sync_status == "synced"


def test_pull_all_overwrites_matched_task_from_remote(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    synced = _synced_task(sync, plan_store, "Work", "Buy milk")

    # Someone renames + completes it on another device.
    fake_client.update_task(work.graph_list_id, synced.graph_task_id, {"title": "Buy oat milk", "status": "completed"})

    sync.pull_all()

    after = plan_store.get_task(synced.local_uid)
    assert after.title == "Buy oat milk"
    assert after.status == "completed"
    assert after.sync_status == "synced"


def test_pull_all_keeps_unsynced_local_edit_for_retry(sync, fake_client, plan_store):
    """A pull before the pending push must not wipe an edit made while offline."""
    _linked_list(fake_client, plan_store, "Work")
    synced = _synced_task(sync, plan_store, "Work", "Buy milk")
    plan_store.complete_task(synced.local_uid)  # offline edit, not pushed yet

    sync.pull_all()

    assert plan_store.get_task(synced.local_uid).status == "completed"
    sync.retry_pending()
    remote = fake_client.list_tasks(plan_store.get_list("Work").graph_list_id)[0]
    assert remote["status"] == "completed"


def test_pull_all_deletes_task_removed_remotely(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    synced = _synced_task(sync, plan_store, "Work", "Buy milk")

    fake_client.delete_task(work.graph_list_id, synced.graph_task_id)

    sync.pull_all()

    assert plan_store.get_task(synced.local_uid) is None


def test_pull_all_preserves_unsynced_local_task(sync, fake_client, plan_store):
    _linked_list(fake_client, plan_store, "Work")
    item = plan_store.create_task("Work", "Offline-created, never pushed")

    sync.pull_all()

    still_there = plan_store.get_task(item.local_uid)
    assert still_there is not None
    assert still_there.sync_status == "pending"


# -- Steps: pull -----------------------------------------------------------------------


def test_pull_all_brings_in_steps_inline(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    synced = _synced_task(sync, plan_store, "Work", "Plan trip")
    fake_client.create_checklist_item(work.graph_list_id, synced.graph_task_id, "Book flight")
    fake_client.create_checklist_item(work.graph_list_id, synced.graph_task_id, "Book hotel", is_checked=True)

    sync.pull_all()

    steps = plan_store.steps_for_task(synced.local_uid)
    assert [(s.display_name, s.is_checked) for s in steps] == [("Book flight", False), ("Book hotel", True)]
    task = plan_store.get_task(synced.local_uid)
    assert (task.steps_done, task.step_count) == (1, 2)


def test_pull_steps_for_task_discovers_and_reconciles(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    synced = _synced_task(sync, plan_store, "Work", "Plan trip")
    fake_client.create_checklist_item(work.graph_list_id, synced.graph_task_id, "Book flight")

    steps = sync.pull_steps_for_task(synced)

    assert [s.display_name for s in steps] == ["Book flight"]
    assert steps[0].sync_status == "synced"


def test_pull_steps_for_task_deletes_step_removed_remotely(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    synced = _synced_task(sync, plan_store, "Work", "Plan trip")

    remote_step = fake_client.create_checklist_item(work.graph_list_id, synced.graph_task_id, "Book flight")
    sync.pull_steps_for_task(synced)
    fake_client.delete_checklist_item(work.graph_list_id, synced.graph_task_id, remote_step["id"])

    assert sync.pull_steps_for_task(synced) == []


# -- push_task / push_update -----------------------------------------------------------


def test_push_task_success_without_notes_marker(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    item = plan_store.create_task("Work", "Buy milk", notes="2 litres")
    sync.push_task(item)

    synced = plan_store.get_task(item.local_uid)
    assert synced.sync_status == "synced"
    remote = fake_client.tasks[work.graph_list_id][synced.graph_task_id]
    assert remote["body"]["content"] == "2 litres"  # user's notes untouched, no hidden ids


def test_push_task_fails_gracefully_without_linked_list(sync, plan_store):
    plan_store.create_list("Work")  # deliberately unlinked
    item = plan_store.create_task("Work", "Buy milk")
    sync.push_task(item)
    assert plan_store.get_task(item.local_uid).sync_status == "error"


def test_push_update_success(sync, fake_client, plan_store):
    _linked_list(fake_client, plan_store, "Work")
    synced = _synced_task(sync, plan_store, "Work", "Buy milk")

    updated = plan_store.update_task(synced.local_uid, title="Buy oat milk", importance="high")
    assert sync.push_update(updated) is None

    after = plan_store.get_task(synced.local_uid)
    assert after.sync_status == "synced"
    remote = fake_client.list_tasks(plan_store.get_list("Work").graph_list_id)[0]
    assert (remote["title"], remote["importance"]) == ("Buy oat milk", "high")


def test_push_update_clears_due_date_remotely(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    item = plan_store.create_task("Work", "Buy milk", due_date="2026-12-02")
    sync.push_task(item)
    synced = plan_store.get_task(item.local_uid)

    cleared = plan_store.update_task(synced.local_uid, clear_due_date=True)
    sync.push_update(cleared)

    assert fake_client.tasks[work.graph_list_id][synced.graph_task_id]["dueDateTime"] is None


def test_push_update_conflict_keeps_remote_version(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    synced = _synced_task(sync, plan_store, "Work", "Buy milk")

    # Someone else edits the task remotely (new etag), without going through our client.
    fake_client.update_task(work.graph_list_id, synced.graph_task_id, {"title": "Buy almond milk"})

    stale_local = plan_store.update_task(synced.local_uid, title="Buy soy milk")  # still holds the old etag
    notice = sync.push_update(stale_local)

    assert notice is not None
    assert "another device" in notice
    after = plan_store.get_task(synced.local_uid)
    assert after.title == "Buy almond milk"  # remote version kept, not clobbered
    assert after.sync_status == "error"


def test_push_move_deletes_old_and_recreates_with_steps(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    study = _linked_list(fake_client, plan_store, "Study")
    synced = _synced_task(sync, plan_store, "Work", "Plan trip")
    step = plan_store.create_step(synced.local_uid, "Book flight")
    sync.push_add_step(step)
    previous_ref = (work.graph_list_id, synced.graph_task_id)

    moved = plan_store.move_task(synced.local_uid, "Study")
    assert sync.push_move(moved, previous_ref) is None

    assert synced.graph_task_id not in fake_client.tasks[work.graph_list_id]
    after = plan_store.get_task(synced.local_uid)
    assert after.sync_status == "synced"
    assert after.graph_task_id in fake_client.tasks[study.graph_list_id]
    remote_steps = fake_client.list_checklist_items(study.graph_list_id, after.graph_task_id)
    assert [s["displayName"] for s in remote_steps] == ["Book flight"]


def test_push_delete_removes_remote_task(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    synced = _synced_task(sync, plan_store, "Work", "Buy milk")

    assert sync.push_delete((work.graph_list_id, synced.graph_task_id), "Buy milk") is None
    assert synced.graph_task_id not in fake_client.tasks[work.graph_list_id]


def test_push_delete_already_gone_is_not_an_error(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    assert sync.push_delete((work.graph_list_id, "never-existed"), "Buy milk") is None


def test_retry_pending_resyncs_tasks_and_steps(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    a = plan_store.create_task("Work", "Buy milk")  # sync_status='pending', never pushed
    b = _synced_task(sync, plan_store, "Work", "Finish report")
    plan_store.mark_sync_error(b.local_uid, "simulated transient failure")
    step = plan_store.create_step(b.local_uid, "Write summary")  # never pushed

    retried = sync.retry_pending()

    assert retried == 3
    assert plan_store.get_task(a.local_uid).sync_status == "synced"
    assert plan_store.get_task(b.local_uid).sync_status == "synced"
    assert plan_store.get_step(step.local_uid).sync_status == "synced"
    assert fake_client.list_checklist_items(work.graph_list_id, b.graph_task_id)[0]["displayName"] == "Write summary"


# -- Lists: push ----------------------------------------------------------------------


def test_push_rename_and_delete_list(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")

    plan_store.rename_list(work.id, "Office")
    assert sync.push_rename_list(plan_store.get_list_by_id(work.id)) is None
    assert fake_client.lists[work.graph_list_id]["displayName"] == "Office"

    assert sync.push_delete_list(work.graph_list_id, "Office") is None
    assert work.graph_list_id not in fake_client.lists


# -- Steps: push ----------------------------------------------------------------------


def test_push_add_step_success(sync, fake_client, plan_store):
    _linked_list(fake_client, plan_store, "Work")
    synced_task = _synced_task(sync, plan_store, "Work", "Plan trip")

    step = plan_store.create_step(synced_task.local_uid, "Book flight")
    sync.push_add_step(step)

    after = plan_store.get_step(step.local_uid)
    assert after.sync_status == "synced"
    assert after.graph_checklist_item_id is not None


def test_push_add_step_fails_gracefully_if_parent_task_not_synced(sync, plan_store):
    plan_store.create_list("Work")
    task = plan_store.create_task("Work", "Plan trip")  # never pushed, no graph_task_id
    step = plan_store.create_step(task.local_uid, "Book flight")

    sync.push_add_step(step)

    assert plan_store.get_step(step.local_uid).sync_status == "error"


def test_push_step_check_and_uncheck(sync, fake_client, plan_store):
    _linked_list(fake_client, plan_store, "Work")
    synced_task = _synced_task(sync, plan_store, "Work", "Plan trip")
    step = plan_store.create_step(synced_task.local_uid, "Book flight")
    sync.push_add_step(step)

    sync.push_step_check(plan_store.complete_step(step.local_uid))
    item_id = plan_store.get_step(step.local_uid).graph_checklist_item_id
    assert fake_client.checklist_items[synced_task.graph_task_id][item_id]["isChecked"] is True

    sync.push_step_check(plan_store.reopen_step(step.local_uid))
    assert fake_client.checklist_items[synced_task.graph_task_id][item_id]["isChecked"] is False
    assert plan_store.get_step(step.local_uid).sync_status == "synced"


def test_push_step_check_creates_if_never_synced(sync, fake_client, plan_store):
    """Checking a step before its first add-sync succeeded should still create it
    remotely (already checked), not get stuck."""
    _linked_list(fake_client, plan_store, "Work")
    synced_task = _synced_task(sync, plan_store, "Work", "Plan trip")

    step = plan_store.create_step(synced_task.local_uid, "Book flight")
    sync.push_step_check(plan_store.complete_step(step.local_uid))

    after = plan_store.get_step(step.local_uid)
    assert after.sync_status == "synced"
    assert fake_client.checklist_items[synced_task.graph_task_id][after.graph_checklist_item_id]["isChecked"] is True


def test_push_delete_step_removes_remote(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    synced_task = _synced_task(sync, plan_store, "Work", "Plan trip")

    step = plan_store.create_step(synced_task.local_uid, "Book flight")
    sync.push_add_step(step)
    synced_step = plan_store.get_step(step.local_uid)

    notice = sync.push_delete_step(
        (work.graph_list_id, synced_task.graph_task_id, synced_step.graph_checklist_item_id), "Book flight"
    )

    assert notice is None
    assert synced_step.graph_checklist_item_id not in fake_client.checklist_items[synced_task.graph_task_id]


def test_push_delete_step_already_gone_is_not_an_error(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    assert sync.push_delete_step((work.graph_list_id, "task-1", "never-existed"), "Book flight") is None


def test_editing_a_task_after_changing_its_steps_is_not_a_false_conflict(sync, fake_client, plan_store):
    """Graph bumps a task's etag when its checklist changes; our own step edits must not make
    the next edit to that task look like it was changed on another device."""
    _linked_list(fake_client, plan_store, "Work")
    task = _synced_task(sync, plan_store, "Work", "Plan trip")
    step = plan_store.create_step(task.local_uid, "Book flight")
    sync.push_add_step(step)
    sync.push_step_check(plan_store.complete_step(step.local_uid))
    synced_step = plan_store.get_step(step.local_uid)
    ref = (plan_store.get_list("Work").graph_list_id, task.graph_task_id, synced_step.graph_checklist_item_id)
    plan_store.delete_step(step.local_uid)
    sync.push_delete_step(ref, "Book flight", task.local_uid)

    edited = plan_store.update_task(task.local_uid, notes="bring passport")
    assert sync.push_update(edited) is None  # no "changed on another device" notice
    assert plan_store.get_task(task.local_uid).sync_status == "synced"


def test_step_push_does_not_overwrite_pending_task_edits(sync, fake_client, plan_store):
    _linked_list(fake_client, plan_store, "Work")
    task = _synced_task(sync, plan_store, "Work", "Plan trip")
    plan_store.update_task(task.local_uid, title="Plan the trip")  # pending, not pushed yet

    sync.push_add_step(plan_store.create_step(task.local_uid, "Book flight"))

    after = plan_store.get_task(task.local_uid)
    assert (after.title, after.sync_status) == ("Plan the trip", "pending")


def test_sync_stops_cleanly_when_sign_in_expires(plan_store):
    """An expired sign-in mid-batch returns one notice instead of raising (so the AI's reply
    isn't lost) and leaves every change pending for after the user signs in again."""
    from plan_chat.actions.models import ActionResult, ActionType, ProposedAction
    from plan_chat.chat.history import ChatHistoryStore
    from plan_chat.chat.orchestrator import ChatOrchestrator
    from plan_chat.graph.auth import SignInRequired

    class ExpiredSync:
        def push_task(self, item):
            raise SignInRequired("Your Microsoft sign-in has expired. Sign in again to keep syncing.")

    plan_store.create_list("Work")
    items = [plan_store.create_task("Work", t) for t in ("one", "two")]
    results = [ActionResult(ProposedAction(type=ActionType.CREATE_TASK), True, "", i.local_uid, item=i) for i in items]
    orchestrator = ChatOrchestrator(None, plan_store, ChatHistoryStore(plan_store.conn), graph_sync=ExpiredSync())

    notices = orchestrator.sync_results(results)

    assert len(notices) == 1 and "sign in again" in notices[0].lower()
    assert all(plan_store.get_task(i.local_uid).sync_status == "pending" for i in items)


# -- Pushes are idempotent and use what's stored now ----------------------------------


def test_steps_pushed_with_their_new_task_are_not_created_twice(sync, fake_client, plan_store):
    """A new task's push creates the steps it already has, so their own pushes (e.g. queued
    from the same batch, or a slow connection) must not create them again."""
    _linked_list(fake_client, plan_store, "Work")
    task = plan_store.create_task("Work", "Plan trip")
    flight = plan_store.create_step(task.local_uid, "Book flight")
    hotel = plan_store.create_step(task.local_uid, "Book hotel")
    checked = plan_store.complete_step(flight.local_uid)

    sync.push_task(task)
    sync.push_add_step(flight)
    sync.push_add_step(hotel)
    sync.push_step_check(checked)

    remote_task_id = plan_store.get_task(task.local_uid).graph_task_id
    remote = sorted((s["displayName"], s["isChecked"]) for s in fake_client.checklist_items[remote_task_id].values())
    assert remote == [("Book flight", True), ("Book hotel", False)]


def test_a_task_is_never_created_twice(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    item = plan_store.create_task("Work", "Buy milk")
    sync.push_task(item)
    sync.push_task(item)  # e.g. a retry got there first
    assert len(fake_client.tasks[work.graph_list_id]) == 1


def test_two_edits_to_one_task_in_a_batch_are_not_a_false_conflict(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    synced = _synced_task(sync, plan_store, "Work", "Buy milk")
    renamed = plan_store.update_task(synced.local_uid, title="Buy oat milk")  # both snapshots hold
    completed = plan_store.complete_task(synced.local_uid)  # the etag from before either push

    assert sync.push_update(renamed) is None
    assert sync.push_update(completed) is None

    remote = fake_client.tasks[work.graph_list_id][synced.graph_task_id]
    assert (remote["title"], remote["status"]) == ("Buy oat milk", "completed")
    assert plan_store.get_task(synced.local_uid).sync_status == "synced"


def test_pushes_for_something_deleted_since_do_nothing(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    item = plan_store.create_task("Work", "Buy milk")
    step = plan_store.create_step(item.local_uid, "Check fridge")
    plan_store.delete_task(item.local_uid)

    sync.push_task(item)
    assert sync.push_update(item) is None
    sync.push_add_step(step)
    sync.push_step_check(step)
    assert fake_client.tasks[work.graph_list_id] == {}


# -- refresh_task -------------------------------------------------------------------------


def test_refresh_task_sees_changes_made_on_another_device(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    task = _synced_task(sync, plan_store, "Work", "Plan trip")
    fake_client.update_task(work.graph_list_id, task.graph_task_id, {"title": "Plan the trip"})
    fake_client.create_checklist_item(work.graph_list_id, task.graph_task_id, "Pack")

    sync.refresh_task(task)

    after = plan_store.get_task(task.local_uid)
    assert after.title == "Plan the trip"
    assert after.etag == fake_client.tasks[work.graph_list_id][task.graph_task_id]["@odata.etag"]
    assert [s.display_name for s in plan_store.steps_for_task(task.local_uid)] == ["Pack"]


def test_refresh_task_leaves_a_task_with_unsynced_edits_alone(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    task = _synced_task(sync, plan_store, "Work", "Plan trip")
    fake_client.update_task(work.graph_list_id, task.graph_task_id, {"title": "Remote title"})
    pending = plan_store.update_task(task.local_uid, title="My title")

    sync.refresh_task(pending)

    assert plan_store.get_task(task.local_uid).title == "My title"


def test_refresh_task_removes_a_task_deleted_elsewhere(sync, fake_client, plan_store):
    work = _linked_list(fake_client, plan_store, "Work")
    task = _synced_task(sync, plan_store, "Work", "Plan trip")
    fake_client.delete_task(work.graph_list_id, task.graph_task_id)

    sync.refresh_task(task)

    assert plan_store.get_task(task.local_uid) is None
