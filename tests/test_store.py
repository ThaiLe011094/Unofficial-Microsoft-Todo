import pytest

from plan_chat.plan.store import ListNotFoundError, PlanStore, StepNotFoundError, TaskNotFoundError
from plan_chat.storage.db import get_connection


@pytest.fixture
def plan_store():
    conn = get_connection(":memory:")
    store = PlanStore(conn)
    store.create_list("Work")
    store.create_list("Study")
    return store


def test_create_list(plan_store):
    created = plan_store.create_list("Personal", graph_list_id="remote-123")
    assert created.name == "Personal"
    assert created.graph_list_id == "remote-123"
    names = {plan_list.name for plan_list in plan_store.all_lists()}
    assert names == {"Work", "Study", "Personal"}


def test_get_list_by_graph_id(plan_store):
    created = plan_store.create_list("Personal", graph_list_id="remote-123")
    found = plan_store.get_list_by_graph_id("remote-123")
    assert found.id == created.id


def test_duplicate_list_names_allowed(plan_store):
    # Microsoft To Do allows duplicate display names across distinct list ids.
    plan_store.create_list("Work")
    names = [plan_list.name for plan_list in plan_store.all_lists()]
    assert names.count("Work") == 2


def test_rename_list(plan_store):
    work = plan_store.get_list("Work")
    plan_store.rename_list(work.id, "Renamed")
    assert plan_store.get_list_by_id(work.id).name == "Renamed"


def test_create_and_fetch_task(plan_store):
    item = plan_store.create_task("Work", "Buy milk", due_date="2026-11-22")
    fetched = plan_store.get_task(item.local_uid)
    assert fetched.title == "Buy milk"
    assert fetched.list_name == "Work"
    assert fetched.due_date == "2026-11-22"
    assert fetched.sync_status == "pending"


def test_create_task_unknown_list_raises(plan_store):
    with pytest.raises(ListNotFoundError):
        plan_store.create_task("Personal", "Buy milk")


def test_complete_task(plan_store):
    item = plan_store.create_task("Work", "Buy milk")
    plan_store.complete_task(item.local_uid)
    assert plan_store.get_task(item.local_uid).status == "completed"


def test_complete_unknown_task_raises(plan_store):
    with pytest.raises(TaskNotFoundError):
        plan_store.complete_task("does-not-exist")


def test_move_task(plan_store):
    item = plan_store.create_task("Work", "Buy milk")
    moved = plan_store.move_task(item.local_uid, "Study")
    assert moved.list_name == "Study"


def test_delete_task(plan_store):
    item = plan_store.create_task("Work", "Buy milk")
    plan_store.delete_task(item.local_uid)
    assert plan_store.get_task(item.local_uid) is None


def test_lists_snapshot_keyed_by_list_id(plan_store):
    work = plan_store.get_list("Work")
    study = plan_store.get_list("Study")
    plan_store.create_task("Work", "Finish report")
    plan_store.create_task("Study", "Read chapter 4")

    snapshot = plan_store.get_lists_snapshot()

    assert [t.title for t in snapshot[work.id][1]] == ["Finish report"]
    assert [t.title for t in snapshot[study.id][1]] == ["Read chapter 4"]
    assert snapshot[work.id][0].name == "Work"


def test_insert_and_get_task_by_graph_id(plan_store):
    work = plan_store.get_list("Work")
    item = plan_store.insert_remote_task(
        list_id=work.id,
        graph_task_id="remote-task-1",
        title="Buy milk",
        notes=None,
        status="notStarted",
        due_date=None,
        due_timezone=None,
        etag="etag-1",
    )
    assert item.sync_status == "synced"
    found = plan_store.get_task_by_graph_id("remote-task-1")
    assert found.local_uid == item.local_uid


def test_overwrite_from_remote_preserves_local_uid(plan_store):
    work = plan_store.get_list("Work")
    item = plan_store.insert_remote_task(
        list_id=work.id,
        graph_task_id="remote-task-1",
        title="Buy milk",
        notes=None,
        status="notStarted",
        due_date=None,
        due_timezone=None,
        etag="etag-1",
    )
    updated = plan_store.overwrite_from_remote(
        item.local_uid,
        title="Buy oat milk",
        notes=None,
        status="completed",
        due_date=None,
        due_timezone=None,
        etag="etag-2",
    )
    assert updated.local_uid == item.local_uid
    assert updated.title == "Buy oat milk"
    assert updated.status == "completed"
    assert updated.sync_status == "synced"


def test_all_tasks_for_list(plan_store):
    work = plan_store.get_list("Work")
    study = plan_store.get_list("Study")
    plan_store.create_task("Work", "Finish report")
    plan_store.create_task("Study", "Read chapter 4")
    assert [t.title for t in plan_store.all_tasks_for_list(work.id)] == ["Finish report"]
    assert [t.title for t in plan_store.all_tasks_for_list(study.id)] == ["Read chapter 4"]


# -- Steps ----------------------------------------------------------------------------


def test_create_and_fetch_step(plan_store):
    task = plan_store.create_task("Work", "Plan trip")
    step = plan_store.create_step(task.local_uid, "Book flight")
    assert step.display_name == "Book flight"
    assert step.is_checked is False
    assert step.task_local_uid == task.local_uid
    assert plan_store.steps_for_task(task.local_uid) == [step]


def test_create_step_unknown_task_raises(plan_store):
    with pytest.raises(TaskNotFoundError):
        plan_store.create_step("does-not-exist", "Book flight")


def test_complete_step(plan_store):
    task = plan_store.create_task("Work", "Plan trip")
    step = plan_store.create_step(task.local_uid, "Book flight")
    plan_store.complete_step(step.local_uid)
    assert plan_store.get_step(step.local_uid).is_checked is True


def test_complete_unknown_step_raises(plan_store):
    with pytest.raises(StepNotFoundError):
        plan_store.complete_step("does-not-exist")


def test_delete_step(plan_store):
    task = plan_store.create_task("Work", "Plan trip")
    step = plan_store.create_step(task.local_uid, "Book flight")
    plan_store.delete_step(step.local_uid)
    assert plan_store.get_step(step.local_uid) is None


def test_deleting_task_cascades_to_its_steps(plan_store):
    task = plan_store.create_task("Work", "Plan trip")
    step = plan_store.create_step(task.local_uid, "Book flight")
    plan_store.delete_task(task.local_uid)
    assert plan_store.get_step(step.local_uid) is None


def test_insert_and_overwrite_remote_step(plan_store):
    task = plan_store.create_task("Work", "Plan trip")
    plan_store.mark_synced(task.local_uid, "remote-task-1", "etag-1")
    task = plan_store.get_task(task.local_uid)

    step = plan_store.insert_remote_step(task.id, "remote-step-1", "Book flight", False)
    assert step.sync_status == "synced"
    found = plan_store.get_step_by_graph_id("remote-step-1")
    assert found.local_uid == step.local_uid

    updated = plan_store.overwrite_step_from_remote(step.local_uid, "Book flight (confirmed)", True)
    assert updated.display_name == "Book flight (confirmed)"
    assert updated.is_checked is True


# -- Thread safety, migration and the newer task fields --------------------------------


def test_store_is_usable_from_worker_threads(plan_store):
    """The UI creates the store on the event-loop thread and uses it from worker threads."""
    import threading

    errors = []

    def worker():
        try:
            for i in range(20):
                plan_store.create_task("Work", f"task {i}")
                plan_store.all_tasks()
        except Exception as exc:  # pragma: no cover - surfaced via the assert below
            errors.append(exc)

    threads = [threading.Thread(target=worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert errors == []
    assert len(plan_store.all_tasks("Work")) == 80


def test_old_database_is_migrated_in_place(tmp_path):
    import sqlite3

    from plan_chat.storage.db import get_connection

    db_path = tmp_path / "old.db"
    old = sqlite3.connect(db_path)
    old.executescript(
        """CREATE TABLE lists (id INTEGER PRIMARY KEY, name TEXT NOT NULL, graph_list_id TEXT UNIQUE,
                               created_at TEXT NOT NULL);
           CREATE TABLE tasks (id INTEGER PRIMARY KEY, local_uid TEXT NOT NULL UNIQUE,
                               list_id INTEGER NOT NULL REFERENCES lists(id), title TEXT NOT NULL, notes TEXT,
                               status TEXT NOT NULL DEFAULT 'notStarted', due_date TEXT, due_timezone TEXT,
                               graph_task_id TEXT, etag TEXT, sync_status TEXT NOT NULL DEFAULT 'pending',
                               last_synced_at TEXT, last_error TEXT, local_updated_at TEXT NOT NULL,
                               created_at TEXT NOT NULL);
           INSERT INTO lists (name, created_at) VALUES ('Work', 'now');
           INSERT INTO tasks (local_uid, list_id, title, local_updated_at, created_at)
                  VALUES ('abcd1234', 1, 'Kept across upgrade', 'now', 'now');"""
    )
    old.commit()
    old.close()

    store = PlanStore(get_connection(db_path))

    task = store.get_task("abcd1234")
    assert task.title == "Kept across upgrade"
    assert task.importance == "normal"


def test_update_task_none_leaves_fields_unchanged(plan_store):
    item = plan_store.create_task("Work", "Buy milk", notes="2 litres", due_date="2026-12-02")
    after = plan_store.update_task(item.local_uid, importance="high")
    assert (after.title, after.notes, after.due_date, after.importance) == (
        "Buy milk",
        "2 litres",
        "2026-12-02",
        "high",
    )


def test_update_task_clears_only_with_explicit_flags(plan_store):
    item = plan_store.create_task("Work", "Buy milk", notes="2 litres", due_date="2026-12-02")
    after = plan_store.update_task(item.local_uid, notes="", due_date="")  # empty is "no change"
    assert (after.notes, after.due_date) == ("2 litres", "2026-12-02")
    after = plan_store.update_task(item.local_uid, clear_notes=True, clear_due_date=True)
    assert (after.notes, after.due_date) == (None, None)


def test_complete_and_reopen_task(plan_store):
    item = plan_store.create_task("Work", "Buy milk")
    done = plan_store.complete_task(item.local_uid)
    assert done.is_completed and done.completed_at
    reopened = plan_store.reopen_task(item.local_uid)
    assert not reopened.is_completed and reopened.completed_at is None


def test_reopen_step(plan_store):
    task = plan_store.create_task("Work", "Plan trip")
    step = plan_store.create_step(task.local_uid, "Book flight")
    plan_store.complete_step(step.local_uid)
    assert plan_store.reopen_step(step.local_uid).is_checked is False


def test_step_counts_on_task(plan_store):
    task = plan_store.create_task("Work", "Plan trip")
    first = plan_store.create_step(task.local_uid, "Book flight")
    plan_store.create_step(task.local_uid, "Book hotel")
    plan_store.complete_step(first.local_uid)
    after = plan_store.get_task(task.local_uid)
    assert (after.steps_done, after.step_count) == (1, 2)


def test_counts_and_smart_lists(plan_store):
    work = plan_store.get_list("Work")
    important = plan_store.create_task("Work", "Important", importance="high")
    plan_store.create_task("Work", "Planned", due_date="2026-12-02")
    done = plan_store.create_task("Study", "Done", importance="high", due_date="2026-12-02")
    plan_store.complete_task(done.local_uid)

    assert plan_store.incomplete_counts()[work.id] == 2
    assert plan_store.smart_counts() == {"important": 1, "planned": 1}
    assert {t.title for t in plan_store.important_tasks()} == {"Important", "Done"}
    assert {t.title for t in plan_store.planned_tasks()} == {"Planned", "Done"}
    assert [t.title for t in plan_store.incomplete_tasks()] == ["Planned", "Important"]
    assert important.local_uid in {t.local_uid for t in plan_store.important_tasks()}


def test_search_matches_title_and_notes_and_escapes_wildcards(plan_store):
    plan_store.create_task("Work", "Quarterly report", notes="send to finance")
    plan_store.create_task("Work", "100% done")
    assert [t.title for t in plan_store.search_tasks("FINANCE")] == ["Quarterly report"]
    assert [t.title for t in plan_store.search_tasks("%")] == ["100% done"]


def test_default_list(plan_store):
    assert plan_store.default_list() is None
    plan_store.create_list("Tasks", wellknown_list_name="defaultList")
    assert plan_store.default_list().name == "Tasks"


def test_delete_list_removes_its_tasks_and_steps(plan_store):
    work = plan_store.get_list("Work")
    task = plan_store.create_task("Work", "Plan trip")
    step = plan_store.create_step(task.local_uid, "Book flight")
    plan_store.delete_list(work.id)
    assert plan_store.get_list_by_id(work.id) is None
    assert plan_store.get_task(task.local_uid) is None
    assert plan_store.get_step(step.local_uid) is None


def test_create_task_in_exact_list_when_names_are_duplicated(plan_store):
    second_work = plan_store.create_list("Work")
    item = plan_store.create_task(title="Buy milk", list_id=second_work.id)
    assert item.list_id == second_work.id
