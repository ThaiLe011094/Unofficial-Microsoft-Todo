import pytest

from plan_chat.actions.models import ActionType, ProposedAction
from plan_chat.chat.history import ChatHistoryStore
from plan_chat.chat.orchestrator import ChatOrchestrator
from plan_chat.chat.rewind import apply_undo
from plan_chat.graph.auth import SignInRequired
from plan_chat.graph.mappers import parse_due_date_time
from plan_chat.graph.sync_service import GraphSyncService
from plan_chat.plan.store import PlanStore
from plan_chat.storage.db import get_connection
from tests.fakes import FakeGraphClient, ScriptedAI, ai_turn, confirm_deletes


@pytest.fixture
def setup():
    conn = get_connection(":memory:")
    store = PlanStore(conn)
    store.create_list("Work")
    store.create_list("Study")
    ai = ScriptedAI()
    orchestrator = ChatOrchestrator(ai, store, ChatHistoryStore(conn))
    return store, ai, orchestrator


def undo_from(orchestrator, turn_id):
    records = orchestrator.changes_since(turn_id)
    return apply_undo(records, orchestrator.plan_store, orchestrator.apply_local)


def by_user(orchestrator, *actions: ProposedAction) -> None:
    """A change made by the user (e.g. in the task view), not by the AI."""
    results, notices = orchestrator.apply_local(list(actions))
    assert all(r.success for r in results) and not notices


def test_a_turn_records_what_it_changed(setup):
    store, ai, orchestrator = setup
    turn = ai_turn(orchestrator, ai, {"type": "create_task", "list_name": "Work", "title": "Plan trip"})
    task = store.all_tasks("Work")[0]
    ai_turn(orchestrator, ai, {"type": "add_step", "local_id": task.local_uid, "title": "Book flight"})

    assert [r.description for r in orchestrator.changes_since(turn)] == [
        "Added 'Plan trip' to Work",
        "Added step 'Book flight' to 'Plan trip'",
    ]


def test_undo_removes_what_the_ai_added_across_turns(setup):
    store, ai, orchestrator = setup
    turn = ai_turn(orchestrator, ai, {"type": "create_task", "list_name": "Work", "title": "Plan trip"})
    task = store.all_tasks("Work")[0]
    ai_turn(
        orchestrator,
        ai,
        {"type": "add_step", "local_id": task.local_uid, "title": "Book flight"},
        {"type": "add_step", "local_id": task.local_uid, "title": "Book hotel"},
    )

    undone, results, kept = undo_from(orchestrator, turn)

    assert (undone, kept) == (3, [])  # newest first: both steps, then the task
    assert store.all_tasks() == []
    assert all(r.success for r in results)  # these get synced to Microsoft To Do


def test_undo_keeps_a_task_you_changed_after_the_ai_created_it(setup):
    store, ai, orchestrator = setup
    turn = ai_turn(orchestrator, ai, {"type": "create_task", "list_name": "Work", "title": "Plan trip"})
    task = store.all_tasks("Work")[0]
    by_user(orchestrator, ProposedAction(type=ActionType.UPDATE_TASK, local_id=task.local_uid, notes="my own notes"))

    undone, _, kept = undo_from(orchestrator, turn)

    assert undone == 0
    assert store.get_task(task.local_uid) is not None
    assert "Kept 'Plan trip'" in kept[0]


def test_undo_restores_only_the_fields_you_didnt_change_since(setup):
    store, ai, orchestrator = setup
    task = store.create_task("Work", "Draft", due_date="2026-12-01")
    turn = ai_turn(
        orchestrator,
        ai,
        {
            "type": "update_task",
            "local_id": task.local_uid,
            "title": "Draft report",
            "due_date": "2026-12-05",
            "importance": "high",
        },
    )
    by_user(orchestrator, ProposedAction(type=ActionType.UPDATE_TASK, local_id=task.local_uid, title="My own title"))

    undone, _, kept = undo_from(orchestrator, turn)

    after = store.get_task(task.local_uid)
    assert undone == 1
    assert (after.title, after.due_date, after.importance) == ("My own title", "2026-12-01", "normal")
    assert "Kept your later edits" in kept[0]


def test_undo_clears_a_due_date_the_ai_added(setup):
    store, ai, orchestrator = setup
    task = store.create_task("Work", "Draft")
    turn = ai_turn(orchestrator, ai, {"type": "update_task", "local_id": task.local_uid, "due_date": "2026-12-05"})
    undo_from(orchestrator, turn)
    assert store.get_task(task.local_uid).due_date is None


def test_undo_reopens_a_task_the_ai_completed(setup):
    store, ai, orchestrator = setup
    task = store.create_task("Work", "Draft")
    turn = ai_turn(orchestrator, ai, {"type": "complete_task", "local_id": task.local_uid})
    undo_from(orchestrator, turn)
    assert not store.get_task(task.local_uid).is_completed


def test_undo_brings_back_a_deleted_task_with_its_steps(setup):
    store, ai, orchestrator = setup
    task = store.create_task("Study", "Read chapter 4", notes="pages 80-120", due_date="2026-12-03", importance="high")
    first = store.create_step(task.local_uid, "Skim")
    store.create_step(task.local_uid, "Take notes")
    store.complete_step(first.local_uid)
    turn = ai_turn(orchestrator, ai, {"type": "delete_task", "local_id": task.local_uid})
    confirm_deletes(orchestrator)

    undone, _, _ = undo_from(orchestrator, turn)

    [restored] = store.all_tasks("Study")
    assert undone == 1
    assert (restored.title, restored.notes, restored.due_date, restored.importance) == (
        "Read chapter 4",
        "pages 80-120",
        "2026-12-03",
        "high",
    )
    assert [(s.display_name, s.is_checked) for s in store.steps_for_task(restored.local_uid)] == [
        ("Skim", True),
        ("Take notes", False),
    ]


def test_undo_moves_a_task_back_unless_you_moved_it_again(setup):
    store, ai, orchestrator = setup
    task = store.create_task("Work", "Draft")
    turn = ai_turn(
        orchestrator,
        ai,
        {"type": "move_task", "local_id": task.local_uid, "list_name": "Work", "target_list_name": "Study"},
    )
    undo_from(orchestrator, turn)
    assert store.get_task(task.local_uid).list_name == "Work"


def test_undo_step_changes(setup):
    store, ai, orchestrator = setup
    task = store.create_task("Work", "Plan trip")
    keep = store.create_step(task.local_uid, "Book flight")
    gone = store.create_step(task.local_uid, "Book hotel")
    turn = ai_turn(
        orchestrator,
        ai,
        {"type": "complete_step", "local_id": task.local_uid, "step_local_id": keep.local_uid},
        {"type": "delete_step", "local_id": task.local_uid, "step_local_id": gone.local_uid},
    )
    confirm_deletes(orchestrator)
    assert [s.display_name for s in store.steps_for_task(task.local_uid)] == ["Book flight"]

    undo_from(orchestrator, turn)

    steps = {s.display_name: s.is_checked for s in store.steps_for_task(task.local_uid)}
    assert steps == {"Book flight": False, "Book hotel": False}


def test_undo_keeps_a_step_you_checked_off_after_the_ai_added_it(setup):
    store, ai, orchestrator = setup
    task = store.create_task("Work", "Plan trip")
    turn = ai_turn(orchestrator, ai, {"type": "add_step", "local_id": task.local_uid, "title": "Book flight"})
    step = store.steps_for_task(task.local_uid)[0]
    by_user(
        orchestrator,
        ProposedAction(type=ActionType.COMPLETE_STEP, local_id=task.local_uid, step_local_id=step.local_uid),
    )

    undone, _, kept = undo_from(orchestrator, turn)

    assert undone == 0 and store.get_step(step.local_uid) is not None
    assert "Kept step 'Book flight'" in kept[0]


def test_rewind_drops_later_messages_and_their_change_records(setup):
    _, ai, orchestrator = setup
    first = ai_turn(orchestrator, ai, {"type": "create_task", "list_name": "Work", "title": "One"})
    second = ai_turn(orchestrator, ai, {"type": "create_task", "list_name": "Work", "title": "Two"})

    orchestrator.rewind(second)

    assert [m.id for m in orchestrator.history.messages()][-1] < second
    assert orchestrator.changes_since(second) == []
    assert [r.description for r in orchestrator.changes_since(first)] == ["Added 'One' to Work"]


def test_changes_you_make_yourself_are_never_part_of_a_rewind(setup):
    _, ai, orchestrator = setup
    turn = ai_turn(orchestrator, ai, {"type": "create_task", "list_name": "Work", "title": "One"})
    by_user(orchestrator, ProposedAction(type=ActionType.CREATE_TASK, list_name="Work", title="Mine"))
    assert len(orchestrator.changes_since(turn)) == 1


def test_new_chat_forgets_change_records(setup):
    store, ai, orchestrator = setup
    turn = ai_turn(orchestrator, ai, {"type": "create_task", "list_name": "Work", "title": "One"})
    orchestrator.reset_conversation()
    assert orchestrator.changes_since(turn) == []
    assert store.all_tasks("Work")  # starting over never deletes tasks


# -- With Microsoft To Do sync ----------------------------------------------------------


@pytest.fixture
def synced():
    """Like setup, but changes sync to an in-memory stand-in for Microsoft To Do."""
    conn = get_connection(":memory:")
    store = PlanStore(conn)
    remote = FakeGraphClient()
    for name in ("Work", "Study"):
        store.create_list(name, graph_list_id=remote.create_task_list(name)["id"])
    ai = ScriptedAI()
    orchestrator = ChatOrchestrator(ai, store, ChatHistoryStore(conn), graph_sync=GraphSyncService(remote, store))
    return store, ai, orchestrator, remote


def remote_tasks(remote, store, list_name="Work") -> list[dict]:
    return list(remote.tasks[store.get_list(list_name).graph_list_id].values())


def remote_steps(remote, graph_task_id) -> list[tuple[str, bool]]:
    return sorted((s["displayName"], s["isChecked"]) for s in remote.checklist_items.get(graph_task_id, {}).values())


def edit_on_phone(remote, store, task, changes: dict) -> None:
    """A change made in Microsoft To Do elsewhere, which this app hasn't pulled yet."""
    remote.update_task(store.get_list_by_id(task.list_id).graph_list_id, task.graph_task_id, changes)


def test_synced_undo_removes_the_task_and_its_steps_from_microsoft_to_do(synced):
    store, ai, orchestrator, remote = synced
    turn = ai_turn(orchestrator, ai, {"type": "create_task", "list_name": "Work", "title": "Plan trip"})
    task = store.all_tasks("Work")[0]
    ai_turn(
        orchestrator,
        ai,
        {"type": "add_step", "local_id": task.local_uid, "title": "Book flight"},
        {"type": "add_step", "local_id": task.local_uid, "title": "Book hotel"},
    )
    assert len(remote_tasks(remote, store)) == 1

    undone, kept, notices = orchestrator.undo_changes(orchestrator.changes_since(turn))

    assert (undone, kept, notices) == (3, [], [])
    assert store.all_tasks() == [] and remote_tasks(remote, store) == []


def test_synced_undo_of_a_deletion_brings_the_task_back_once_with_its_steps(synced):
    store, ai, orchestrator, remote = synced
    task = store.create_task("Study", "Read chapter 4")
    skim = store.create_step(task.local_uid, "Skim")
    store.create_step(task.local_uid, "Take notes")
    store.complete_step(skim.local_uid)
    orchestrator.graph_sync.push_task(task)
    turn = ai_turn(orchestrator, ai, {"type": "delete_task", "local_id": task.local_uid})
    confirm_deletes(orchestrator)
    assert remote_tasks(remote, store, "Study") == []

    undone, _, notices = orchestrator.undo_changes(orchestrator.changes_since(turn))

    [restored] = remote_tasks(remote, store, "Study")
    assert (undone, notices, restored["title"]) == (1, [], "Read chapter 4")
    assert remote_steps(remote, restored["id"]) == [("Skim", True), ("Take notes", False)]  # no duplicates


def test_undo_keeps_a_task_changed_elsewhere_in_a_way_this_app_doesnt_show(synced):
    store, ai, orchestrator, remote = synced
    turn = ai_turn(orchestrator, ai, {"type": "create_task", "list_name": "Work", "title": "Plan trip"})
    task = store.all_tasks("Work")[0]
    edit_on_phone(remote, store, task, {"isReminderOn": True})  # title, notes etc. all unchanged

    undone, kept, _ = orchestrator.undo_changes(orchestrator.changes_since(turn))

    assert undone == 0 and "Kept 'Plan trip'" in kept[0]
    assert len(remote_tasks(remote, store)) == 1


def test_undo_sees_an_edit_made_elsewhere_that_hasnt_synced_here_yet(synced):
    store, ai, orchestrator, remote = synced
    turn = ai_turn(orchestrator, ai, {"type": "create_task", "list_name": "Work", "title": "Plan trip"})
    task = store.all_tasks("Work")[0]
    edit_on_phone(remote, store, task, {"title": "Plan the trip"})

    undone, _, _ = orchestrator.undo_changes(orchestrator.changes_since(turn))

    assert undone == 0
    assert store.get_task(task.local_uid).title == "Plan the trip"  # re-read before deciding
    assert [t["title"] for t in remote_tasks(remote, store)] == ["Plan the trip"]


def test_undo_keeps_a_moved_task_where_it_is_if_it_changed_since(synced):
    store, ai, orchestrator, remote = synced
    task = store.create_task("Work", "Draft")
    orchestrator.graph_sync.push_task(task)
    turn = ai_turn(
        orchestrator,
        ai,
        {"type": "move_task", "local_id": task.local_uid, "list_name": "Work", "target_list_name": "Study"},
    )
    edit_on_phone(remote, store, store.get_task(task.local_uid), {"isReminderOn": True})

    undone, kept, _ = orchestrator.undo_changes(orchestrator.changes_since(turn))

    assert undone == 0 and "where it is" in kept[0]
    assert store.get_task(task.local_uid).list_name == "Study"
    assert (len(remote_tasks(remote, store, "Work")), len(remote_tasks(remote, store, "Study"))) == (0, 1)


def test_undoing_field_and_step_changes_together_is_not_a_conflict(synced):
    store, ai, orchestrator, remote = synced
    task = store.create_task("Work", "Draft report", due_date="2026-12-01")
    orchestrator.graph_sync.push_task(task)
    turn = ai_turn(
        orchestrator,
        ai,
        {"type": "update_task", "local_id": task.local_uid, "due_date": "2026-12-05"},
        {"type": "add_step", "local_id": task.local_uid, "title": "Outline"},
    )

    undone, kept, notices = orchestrator.undo_changes(orchestrator.changes_since(turn))

    [remote_task] = remote_tasks(remote, store)
    assert (undone, kept, notices) == (2, [], [])
    assert parse_due_date_time(remote_task["dueDateTime"]) == "2026-12-01"
    assert remote_steps(remote, remote_task["id"]) == []


def test_changing_steps_then_the_task_in_one_reply_is_not_a_conflict(synced):
    """A step change gives the task a new etag on the server; the task's own edit from the
    same reply must not then look like it was changed on another device."""
    store, ai, orchestrator, remote = synced
    task = store.create_task("Work", "Draft report")
    orchestrator.graph_sync.push_task(task)

    ai_turn(
        orchestrator,
        ai,
        {"type": "add_step", "local_id": task.local_uid, "title": "Outline"},
        {"type": "update_task", "local_id": task.local_uid, "due_date": "2026-12-05"},
    )

    [remote_task] = remote_tasks(remote, store)
    assert "another device" not in orchestrator.history.messages()[-1].content
    assert parse_due_date_time(remote_task["dueDateTime"]) == "2026-12-05"
    assert remote_steps(remote, remote_task["id"]) == [("Outline", False)]


def test_undo_while_signed_out_still_undoes_here_and_says_so(synced):
    store, ai, orchestrator, _ = synced
    turn = ai_turn(orchestrator, ai, {"type": "create_task", "list_name": "Work", "title": "Plan trip"})

    class SignedOut:
        def __getattr__(self, name):
            def fail(*args, **kwargs):
                raise SignInRequired("Your Microsoft sign-in has expired. Sign in again to keep syncing.")

            return fail

    orchestrator.graph_sync = SignedOut()
    undone, _, notices = orchestrator.undo_changes(orchestrator.changes_since(turn))

    assert undone == 1 and store.all_tasks() == []
    assert "Sign in again" in notices[0]


def test_undo_of_a_create_then_a_move_removes_the_task_everywhere(synced):
    store, ai, orchestrator, remote = synced
    turn = ai_turn(orchestrator, ai, {"type": "create_task", "list_name": "Work", "title": "Plan trip"})
    task = store.all_tasks("Work")[0]
    ai_turn(
        orchestrator,
        ai,
        {"type": "move_task", "local_id": task.local_uid, "list_name": "Work", "target_list_name": "Study"},
    )

    undone, kept, notices = orchestrator.undo_changes(orchestrator.changes_since(turn))

    assert (undone, kept, notices) == (2, [], [])  # moved back, then removed
    assert store.all_tasks() == []
    assert remote_tasks(remote, store, "Work") == remote_tasks(remote, store, "Study") == []
