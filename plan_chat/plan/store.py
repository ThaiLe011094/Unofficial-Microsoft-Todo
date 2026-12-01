import functools
import sqlite3
import uuid
from datetime import UTC, datetime

from plan_chat.plan.models import DEFAULT_LIST, PlanItem, PlanList, Step
from plan_chat.storage.db import LockedConnection

VALID_IMPORTANCE = ("low", "normal", "high")


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _new_uid() -> str:
    return uuid.uuid4().hex[:8]


def _escape_like(text: str) -> str:
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def _synchronized(method):
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self.conn.lock:
            return method(self, *args, **kwargs)

    return wrapper


class TaskNotFoundError(Exception):
    pass


class ListNotFoundError(Exception):
    pass


class StepNotFoundError(Exception):
    pass


class PlanStore:
    def __init__(self, conn: LockedConnection):
        self.conn = conn

    # -- Lists -----------------------------------------------------------------------

    def _row_to_list(self, row: sqlite3.Row) -> PlanList:
        return PlanList(
            id=row["id"],
            name=row["name"],
            graph_list_id=row["graph_list_id"],
            wellknown_list_name=row["wellknown_list_name"],
        )

    @_synchronized
    def create_list(
        self, name: str, graph_list_id: str | None = None, wellknown_list_name: str | None = None
    ) -> PlanList:
        cursor = self.conn.execute(
            "INSERT INTO lists (name, graph_list_id, wellknown_list_name, created_at) VALUES (?, ?, ?, ?)",
            (name, graph_list_id, wellknown_list_name, _now()),
        )
        self.conn.commit()
        return self.get_list_by_id(cursor.lastrowid)

    @_synchronized
    def get_list(self, name: str) -> PlanList | None:
        """Best-effort lookup by name for chat/free-text references. List names aren't
        unique in Microsoft To Do, so this returns the oldest match if there are
        duplicates - use get_list_by_id/get_list_by_graph_id when identity matters."""
        row = self.conn.execute("SELECT * FROM lists WHERE name = ? COLLATE NOCASE ORDER BY id", (name,)).fetchone()
        return self._row_to_list(row) if row else None

    @_synchronized
    def get_list_by_id(self, list_id: int) -> PlanList | None:
        row = self.conn.execute("SELECT * FROM lists WHERE id = ?", (list_id,)).fetchone()
        return self._row_to_list(row) if row else None

    @_synchronized
    def get_list_by_graph_id(self, graph_list_id: str) -> PlanList | None:
        row = self.conn.execute("SELECT * FROM lists WHERE graph_list_id = ?", (graph_list_id,)).fetchone()
        return self._row_to_list(row) if row else None

    @_synchronized
    def default_list(self) -> PlanList | None:
        row = self.conn.execute(
            "SELECT * FROM lists WHERE wellknown_list_name = ? ORDER BY id", (DEFAULT_LIST,)
        ).fetchone()
        return self._row_to_list(row) if row else None

    @_synchronized
    def all_lists(self) -> list[PlanList]:
        rows = self.conn.execute("SELECT * FROM lists ORDER BY id").fetchall()
        return [self._row_to_list(r) for r in rows]

    @_synchronized
    def set_list_graph_id(self, list_id: int, graph_list_id: str) -> None:
        self.conn.execute("UPDATE lists SET graph_list_id = ? WHERE id = ?", (graph_list_id, list_id))
        self.conn.commit()

    @_synchronized
    def rename_list(self, list_id: int, name: str) -> None:
        self.conn.execute("UPDATE lists SET name = ? WHERE id = ?", (name, list_id))
        self.conn.commit()

    @_synchronized
    def update_list_from_remote(self, list_id: int, name: str, wellknown_list_name: str | None) -> None:
        self.conn.execute(
            "UPDATE lists SET name = ?, wellknown_list_name = ? WHERE id = ?", (name, wellknown_list_name, list_id)
        )
        self.conn.commit()

    @_synchronized
    def delete_list(self, list_id: int) -> None:
        """Remove a list and everything in it locally (steps cascade from their tasks)."""
        self.conn.execute("DELETE FROM tasks WHERE list_id = ?", (list_id,))
        self.conn.execute("DELETE FROM lists WHERE id = ?", (list_id,))
        self.conn.commit()

    @_synchronized
    def incomplete_counts(self) -> dict[int, int]:
        rows = self.conn.execute(
            "SELECT list_id, COUNT(*) AS n FROM tasks WHERE status != 'completed' GROUP BY list_id"
        ).fetchall()
        return {r["list_id"]: r["n"] for r in rows}

    @_synchronized
    def smart_counts(self) -> dict[str, int]:
        row = self.conn.execute(
            """SELECT
                 SUM(CASE WHEN importance = 'high' AND status != 'completed' THEN 1 ELSE 0 END) AS important,
                 SUM(CASE WHEN due_date IS NOT NULL AND status != 'completed' THEN 1 ELSE 0 END) AS planned
               FROM tasks"""
        ).fetchone()
        return {"important": row["important"] or 0, "planned": row["planned"] or 0}

    # -- Tasks -----------------------------------------------------------------------

    _SELECT = """
        SELECT tasks.*, lists.name AS list_name,
               (SELECT COUNT(*) FROM steps WHERE steps.task_id = tasks.id) AS step_count,
               (SELECT COUNT(*) FROM steps WHERE steps.task_id = tasks.id AND steps.is_checked = 1) AS steps_done
        FROM tasks JOIN lists ON tasks.list_id = lists.id
    """
    _ORDER = " ORDER BY tasks.created_at DESC, tasks.id DESC"

    def _row_to_item(self, row: sqlite3.Row) -> PlanItem:
        return PlanItem(
            id=row["id"],
            local_uid=row["local_uid"],
            list_id=row["list_id"],
            list_name=row["list_name"],
            title=row["title"],
            notes=row["notes"],
            status=row["status"],
            due_date=row["due_date"],
            graph_task_id=row["graph_task_id"],
            etag=row["etag"],
            sync_status=row["sync_status"],
            last_error=row["last_error"],
            importance=row["importance"],
            created_at=row["created_at"],
            completed_at=row["completed_at"],
            step_count=row["step_count"],
            steps_done=row["steps_done"],
        )

    def _query_tasks(self, where: str = "", params: tuple = ()) -> list[PlanItem]:
        sql = self._SELECT + (f" WHERE {where}" if where else "") + self._ORDER
        return [self._row_to_item(r) for r in self.conn.execute(sql, params).fetchall()]

    @_synchronized
    def all_tasks(self, list_name: str | None = None) -> list[PlanItem]:
        if list_name:
            return self._query_tasks("lists.name = ? COLLATE NOCASE", (list_name,))
        return self._query_tasks()

    @_synchronized
    def all_tasks_for_list(self, list_id: int) -> list[PlanItem]:
        return self._query_tasks("tasks.list_id = ?", (list_id,))

    @_synchronized
    def incomplete_tasks(self) -> list[PlanItem]:
        return self._query_tasks("tasks.status != 'completed'")

    @_synchronized
    def important_tasks(self) -> list[PlanItem]:
        return self._query_tasks("tasks.importance = 'high'")

    @_synchronized
    def planned_tasks(self) -> list[PlanItem]:
        return self._query_tasks("tasks.due_date IS NOT NULL")

    @_synchronized
    def search_tasks(self, query: str) -> list[PlanItem]:
        pattern = f"%{_escape_like(query.strip())}%"
        return self._query_tasks(
            "(tasks.title LIKE ? ESCAPE '\\' OR tasks.notes LIKE ? ESCAPE '\\')", (pattern, pattern)
        )

    @_synchronized
    def unsynced_tasks(self) -> list[PlanItem]:
        return self._query_tasks("tasks.sync_status IN ('pending', 'error')")

    @_synchronized
    def get_task(self, local_uid: str) -> PlanItem | None:
        row = self.conn.execute(self._SELECT + " WHERE tasks.local_uid = ?", (local_uid,)).fetchone()
        return self._row_to_item(row) if row else None

    @_synchronized
    def get_task_by_graph_id(self, graph_task_id: str) -> PlanItem | None:
        row = self.conn.execute(self._SELECT + " WHERE tasks.graph_task_id = ?", (graph_task_id,)).fetchone()
        return self._row_to_item(row) if row else None

    @_synchronized
    def create_task(
        self,
        list_name: str | None = None,
        title: str = "",
        notes: str | None = None,
        due_date: str | None = None,
        importance: str = "normal",
        *,
        list_id: int | None = None,
    ) -> PlanItem:
        plan_list = self.get_list_by_id(list_id) if list_id is not None else self.get_list(list_name or "")
        if plan_list is None:
            raise ListNotFoundError(list_name if list_id is None else list_id)
        if importance not in VALID_IMPORTANCE:
            importance = "normal"

        local_uid = _new_uid()
        now = _now()
        self.conn.execute(
            """INSERT INTO tasks (local_uid, list_id, title, notes, status, importance, due_date,
                                   sync_status, local_updated_at, created_at)
               VALUES (?, ?, ?, ?, 'notStarted', ?, ?, 'pending', ?, ?)""",
            (local_uid, plan_list.id, title, notes, importance, due_date, now, now),
        )
        self.conn.commit()
        return self.get_task(local_uid)

    @_synchronized
    def insert_remote_task(
        self,
        list_id: int,
        graph_task_id: str,
        title: str,
        notes: str | None,
        status: str,
        due_date: str | None,
        due_timezone: str | None,
        etag: str | None,
        importance: str = "normal",
        created_at: str | None = None,
        completed_at: str | None = None,
    ) -> PlanItem:
        """A task that exists on Microsoft To Do but not yet locally (discovered during a
        pull). Starts out already 'synced' since it came straight from Graph."""
        local_uid = _new_uid()
        now = _now()
        self.conn.execute(
            """INSERT INTO tasks (local_uid, list_id, title, notes, status, importance, due_date, due_timezone,
                                   completed_at, graph_task_id, etag, sync_status, last_synced_at,
                                   local_updated_at, created_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'synced', ?, ?, ?)""",
            (
                local_uid,
                list_id,
                title,
                notes,
                status,
                importance,
                due_date,
                due_timezone,
                completed_at,
                graph_task_id,
                etag,
                now,
                now,
                created_at or now,
            ),
        )
        self.conn.commit()
        return self.get_task(local_uid)

    @_synchronized
    def overwrite_from_remote(
        self,
        local_uid: str,
        title: str,
        notes: str | None,
        status: str,
        due_date: str | None,
        due_timezone: str | None,
        etag: str | None,
        importance: str = "normal",
        created_at: str | None = None,
        completed_at: str | None = None,
    ) -> PlanItem:
        """Remote-wins mirror update during a pull - distinct from record_conflict, which
        only fires when a local edit actively collides with a remote one mid-push. A row with
        unsynced local changes is never overwritten (checked in the same statement, so an
        edit made mid-pull can't be lost)."""
        self.conn.execute(
            """UPDATE tasks SET title = ?, notes = ?, status = ?, importance = ?, due_date = ?, due_timezone = ?,
                                 completed_at = ?, created_at = COALESCE(?, created_at), etag = ?,
                                 sync_status = 'synced', last_error = NULL, last_synced_at = ?
               WHERE local_uid = ? AND sync_status NOT IN ('pending', 'error')""",
            (
                title,
                notes,
                status,
                importance,
                due_date,
                due_timezone,
                completed_at,
                created_at,
                etag,
                _now(),
                local_uid,
            ),
        )
        self.conn.commit()
        return self.get_task(local_uid)

    @_synchronized
    def update_task(
        self,
        local_uid: str,
        title: str | None = None,
        notes: str | None = None,
        due_date: str | None = None,
        importance: str | None = None,
        *,
        clear_due_date: bool = False,
        clear_notes: bool = False,
    ) -> PlanItem:
        """None leaves a field unchanged; clearing notes/due date needs the explicit flag,
        so a missing value can never silently wipe user data."""
        if self.get_task(local_uid) is None:
            raise TaskNotFoundError(local_uid)

        assignments: list[str] = []
        params: list = []
        if title:
            assignments.append("title = ?")
            params.append(title)
        if clear_notes:
            assignments.append("notes = NULL")
        elif notes:
            assignments.append("notes = ?")
            params.append(notes)
        if clear_due_date:
            assignments.append("due_date = NULL")
        elif due_date:
            assignments.append("due_date = ?")
            params.append(due_date)
        if importance in VALID_IMPORTANCE:
            assignments.append("importance = ?")
            params.append(importance)

        if assignments:
            assignments += ["sync_status = 'pending'", "local_updated_at = ?"]
            params += [_now(), local_uid]
            self.conn.execute(f"UPDATE tasks SET {', '.join(assignments)} WHERE local_uid = ?", params)
            self.conn.commit()
        return self.get_task(local_uid)

    @_synchronized
    def complete_task(self, local_uid: str) -> PlanItem:
        return self._set_status(local_uid, "completed", _now())

    @_synchronized
    def reopen_task(self, local_uid: str) -> PlanItem:
        return self._set_status(local_uid, "notStarted", None)

    def _set_status(self, local_uid: str, status: str, completed_at: str | None) -> PlanItem:
        if self.get_task(local_uid) is None:
            raise TaskNotFoundError(local_uid)
        self.conn.execute(
            """UPDATE tasks SET status = ?, completed_at = ?, sync_status = 'pending', local_updated_at = ?
               WHERE local_uid = ?""",
            (status, completed_at, _now(), local_uid),
        )
        self.conn.commit()
        return self.get_task(local_uid)

    @_synchronized
    def move_task(
        self, local_uid: str, target_list_name: str | None = None, *, target_list_id: int | None = None
    ) -> PlanItem:
        if self.get_task(local_uid) is None:
            raise TaskNotFoundError(local_uid)
        if target_list_id is not None:
            target_list = self.get_list_by_id(target_list_id)
        else:
            target_list = self.get_list(target_list_name or "")
        if target_list is None:
            raise ListNotFoundError(target_list_name if target_list_id is None else target_list_id)
        # The task becomes a new remote object in the target list (Graph can't move tasks
        # between lists), so its steps must be re-created there too.
        self.conn.execute(
            "UPDATE steps SET graph_checklist_item_id = NULL, sync_status = 'pending' WHERE task_id = "
            "(SELECT id FROM tasks WHERE local_uid = ?)",
            (local_uid,),
        )
        self.conn.execute(
            """UPDATE tasks SET list_id = ?, graph_task_id = NULL, etag = NULL,
                                 sync_status = 'pending', local_updated_at = ? WHERE local_uid = ?""",
            (target_list.id, _now(), local_uid),
        )
        self.conn.commit()
        return self.get_task(local_uid)

    @_synchronized
    def delete_task(self, local_uid: str) -> None:
        if self.get_task(local_uid) is None:
            raise TaskNotFoundError(local_uid)
        self.conn.execute("DELETE FROM tasks WHERE local_uid = ?", (local_uid,))
        self.conn.commit()

    @_synchronized
    def get_lists_snapshot(self) -> dict[int, tuple[PlanList, list[PlanItem]]]:
        return {plan_list.id: (plan_list, self.all_tasks_for_list(plan_list.id)) for plan_list in self.all_lists()}

    @_synchronized
    def mark_synced(self, local_uid: str, graph_task_id: str, etag: str | None) -> None:
        self.conn.execute(
            """UPDATE tasks SET graph_task_id = ?, etag = ?, sync_status = 'synced',
                                 last_error = NULL, last_synced_at = ? WHERE local_uid = ?""",
            (graph_task_id, etag, _now(), local_uid),
        )
        self.conn.commit()

    @_synchronized
    def mark_sync_error(self, local_uid: str, error_message: str) -> None:
        self.conn.execute(
            "UPDATE tasks SET sync_status = 'error', last_error = ? WHERE local_uid = ?",
            (error_message, local_uid),
        )
        self.conn.commit()

    @_synchronized
    def record_conflict(
        self,
        local_uid: str,
        title: str,
        status: str,
        due_date: str | None,
        etag: str | None,
        message: str,
        notes: str | None = None,
        importance: str = "normal",
    ) -> None:
        """Overwrite local fields with the remote version after a detected edit conflict
        (etag mismatch), keeping the remote value rather than clobbering it."""
        self.conn.execute(
            """UPDATE tasks SET title = ?, status = ?, due_date = ?, notes = ?, importance = ?, etag = ?,
                                 sync_status = 'error', last_error = ? WHERE local_uid = ?""",
            (title, status, due_date, notes, importance, etag, message, local_uid),
        )
        self.conn.commit()

    # -- Steps -----------------------------------------------------------------------

    _SELECT_STEPS = """
        SELECT steps.*, tasks.local_uid AS task_local_uid
        FROM steps JOIN tasks ON steps.task_id = tasks.id
    """

    def _row_to_step(self, row: sqlite3.Row) -> Step:
        return Step(
            id=row["id"],
            local_uid=row["local_uid"],
            task_id=row["task_id"],
            task_local_uid=row["task_local_uid"],
            display_name=row["display_name"],
            is_checked=bool(row["is_checked"]),
            graph_checklist_item_id=row["graph_checklist_item_id"],
            sync_status=row["sync_status"],
            last_error=row["last_error"],
        )

    @_synchronized
    def steps_for_task(self, task_local_uid: str) -> list[Step]:
        rows = self.conn.execute(
            self._SELECT_STEPS + " WHERE tasks.local_uid = ? ORDER BY steps.id", (task_local_uid,)
        ).fetchall()
        return [self._row_to_step(r) for r in rows]

    @_synchronized
    def unsynced_steps(self) -> list[Step]:
        rows = self.conn.execute(
            self._SELECT_STEPS + " WHERE steps.sync_status IN ('pending', 'error') ORDER BY steps.id"
        ).fetchall()
        return [self._row_to_step(r) for r in rows]

    @_synchronized
    def get_step(self, local_uid: str) -> Step | None:
        row = self.conn.execute(self._SELECT_STEPS + " WHERE steps.local_uid = ?", (local_uid,)).fetchone()
        return self._row_to_step(row) if row else None

    @_synchronized
    def get_step_by_graph_id(self, graph_checklist_item_id: str) -> Step | None:
        row = self.conn.execute(
            self._SELECT_STEPS + " WHERE steps.graph_checklist_item_id = ?", (graph_checklist_item_id,)
        ).fetchone()
        return self._row_to_step(row) if row else None

    @_synchronized
    def create_step(self, task_local_uid: str, display_name: str) -> Step:
        task = self.get_task(task_local_uid)
        if task is None:
            raise TaskNotFoundError(task_local_uid)

        local_uid = _new_uid()
        now = _now()
        self.conn.execute(
            """INSERT INTO steps (local_uid, task_id, display_name, is_checked,
                                   sync_status, local_updated_at, created_at)
               VALUES (?, ?, ?, 0, 'pending', ?, ?)""",
            (local_uid, task.id, display_name, now, now),
        )
        self.conn.commit()
        return self.get_step(local_uid)

    @_synchronized
    def insert_remote_step(
        self, task_id: int, graph_checklist_item_id: str, display_name: str, is_checked: bool
    ) -> Step:
        local_uid = _new_uid()
        now = _now()
        self.conn.execute(
            """INSERT INTO steps (local_uid, task_id, display_name, is_checked,
                                   graph_checklist_item_id, sync_status, local_updated_at, created_at)
               VALUES (?, ?, ?, ?, ?, 'synced', ?, ?)""",
            (local_uid, task_id, display_name, int(is_checked), graph_checklist_item_id, now, now),
        )
        self.conn.commit()
        return self.get_step(local_uid)

    @_synchronized
    def overwrite_step_from_remote(self, local_uid: str, display_name: str, is_checked: bool) -> Step:
        self.conn.execute(
            """UPDATE steps SET display_name = ?, is_checked = ?, sync_status = 'synced', last_error = NULL
               WHERE local_uid = ? AND sync_status NOT IN ('pending', 'error')""",
            (display_name, int(is_checked), local_uid),
        )
        self.conn.commit()
        return self.get_step(local_uid)

    @_synchronized
    def complete_step(self, local_uid: str) -> Step:
        return self._set_step_checked(local_uid, True)

    @_synchronized
    def reopen_step(self, local_uid: str) -> Step:
        return self._set_step_checked(local_uid, False)

    def _set_step_checked(self, local_uid: str, is_checked: bool) -> Step:
        if self.get_step(local_uid) is None:
            raise StepNotFoundError(local_uid)
        self.conn.execute(
            "UPDATE steps SET is_checked = ?, sync_status = 'pending', local_updated_at = ? WHERE local_uid = ?",
            (int(is_checked), _now(), local_uid),
        )
        self.conn.commit()
        return self.get_step(local_uid)

    @_synchronized
    def delete_step(self, local_uid: str) -> None:
        if self.get_step(local_uid) is None:
            raise StepNotFoundError(local_uid)
        self.conn.execute("DELETE FROM steps WHERE local_uid = ?", (local_uid,))
        self.conn.commit()

    @_synchronized
    def mark_step_synced(self, local_uid: str, graph_checklist_item_id: str) -> None:
        self.conn.execute(
            """UPDATE steps SET graph_checklist_item_id = ?, sync_status = 'synced', last_error = NULL
               WHERE local_uid = ?""",
            (graph_checklist_item_id, local_uid),
        )
        self.conn.commit()

    @_synchronized
    def mark_step_sync_error(self, local_uid: str, error_message: str) -> None:
        self.conn.execute(
            "UPDATE steps SET sync_status = 'error', last_error = ? WHERE local_uid = ?",
            (error_message, local_uid),
        )
        self.conn.commit()
