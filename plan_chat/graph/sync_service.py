import logging
import threading

from plan_chat.graph.client import GraphClient, GraphConflictError, GraphError, GraphNotFoundError
from plan_chat.graph.mappers import build_task_payload, parse_due_date_time, parse_graph_timestamp, parse_task_notes
from plan_chat.plan.models import PlanItem, PlanList, Step
from plan_chat.plan.store import VALID_IMPORTANCE, PlanStore

logger = logging.getLogger(__name__)

_UNSYNCED = ("pending", "error")


def _remote_task_fields(remote_task: dict) -> dict:
    due = remote_task.get("dueDateTime")
    importance = remote_task.get("importance", "normal")
    return {
        "title": remote_task.get("title", ""),
        "notes": parse_task_notes(remote_task.get("body")),
        "status": remote_task.get("status", "notStarted"),
        "importance": importance if importance in VALID_IMPORTANCE else "normal",
        "due_date": parse_due_date_time(due),
        "due_timezone": (due or {}).get("timeZone"),
        "etag": remote_task.get("@odata.etag"),
        "created_at": parse_graph_timestamp(remote_task.get("createdDateTime")),
        "completed_at": parse_graph_timestamp(remote_task.get("completedDateTime")),
    }


class GraphSyncService:
    def __init__(self, client: GraphClient, plan_store: PlanStore):
        self.client = client
        self.plan_store = plan_store
        # Reentrant since e.g. push_update calls push_task, and pull_all pushes any
        # still-unlinked local list - all from the same thread.
        self._lock = threading.RLock()

    # -- Pull: mirror the user's real Microsoft To Do data into local SQLite -------------

    def pull_all(self) -> None:
        """Pull every real list, task and step from Microsoft To Do into local SQLite,
        reconciling against what's already there. Local rows with unsynced changes are
        left alone so retry_pending() can still push them."""
        with self._lock:
            remote_lists = self.client.list_task_lists()
            remote_list_ids = {r["id"] for r in remote_lists}

            for remote_list in remote_lists:
                plan_list = self._link_remote_list(remote_list)
                self._pull_tasks_for_list(plan_list)

            for plan_list in self.plan_store.all_lists():
                if plan_list.graph_list_id and plan_list.graph_list_id not in remote_list_ids:
                    self.plan_store.delete_list(plan_list.id)  # deleted on another device
                elif not plan_list.graph_list_id:
                    self._push_list(plan_list)

    def _link_remote_list(self, remote_list: dict) -> PlanList:
        graph_list_id = remote_list["id"]
        name = remote_list.get("displayName", "")
        wellknown = remote_list.get("wellknownListName")
        if wellknown == "none":
            wellknown = None

        plan_list = self.plan_store.get_list_by_graph_id(graph_list_id)
        if plan_list is None:
            # An unlinked local list with the same name (created locally before its first
            # sync) gets linked rather than duplicated.
            candidate = self.plan_store.get_list(name)
            if candidate is not None and candidate.graph_list_id is None:
                self.plan_store.set_list_graph_id(candidate.id, graph_list_id)
                plan_list = candidate
            else:
                return self.plan_store.create_list(name, graph_list_id=graph_list_id, wellknown_list_name=wellknown)

        if plan_list.name != name or plan_list.wellknown_list_name != wellknown:
            self.plan_store.update_list_from_remote(plan_list.id, name, wellknown)
        return self.plan_store.get_list_by_id(plan_list.id)

    def _pull_tasks_for_list(self, plan_list: PlanList) -> None:
        remote_tasks = self.client.list_tasks(plan_list.graph_list_id, expand_steps=True)
        remote_ids_seen = set()

        for remote_task in remote_tasks:
            graph_task_id = remote_task["id"]
            remote_ids_seen.add(graph_task_id)
            fields = _remote_task_fields(remote_task)

            local_item = self.plan_store.get_task_by_graph_id(graph_task_id)
            if local_item is None:
                local_item = self.plan_store.insert_remote_task(
                    list_id=plan_list.id, graph_task_id=graph_task_id, **fields
                )
            elif local_item.sync_status not in _UNSYNCED:
                local_item = self.plan_store.overwrite_from_remote(local_item.local_uid, **fields)

            self._reconcile_steps(local_item, remote_task.get("checklistItems", []))

        # A locally-linked task Graph no longer has was deleted on another device/client.
        # Tasks never successfully synced (no graph_task_id) are never touched here - that's
        # what keeps offline-created, not-yet-pushed work safe during a pull.
        for local_item in self.plan_store.all_tasks_for_list(plan_list.id):
            if local_item.graph_task_id and local_item.graph_task_id not in remote_ids_seen:
                self.plan_store.delete_task(local_item.local_uid)

    def _reconcile_steps(self, item: PlanItem, remote_items: list[dict]) -> None:
        remote_ids_seen = set()
        for remote_step in remote_items:
            graph_id = remote_step["id"]
            remote_ids_seen.add(graph_id)
            display_name = remote_step.get("displayName", "")
            is_checked = bool(remote_step.get("isChecked", False))

            local_step = self.plan_store.get_step_by_graph_id(graph_id)
            if local_step is None:
                self.plan_store.insert_remote_step(item.id, graph_id, display_name, is_checked)
            elif local_step.sync_status not in _UNSYNCED:
                self.plan_store.overwrite_step_from_remote(local_step.local_uid, display_name, is_checked)

        for local_step in self.plan_store.steps_for_task(item.local_uid):
            if local_step.graph_checklist_item_id and local_step.graph_checklist_item_id not in remote_ids_seen:
                self.plan_store.delete_step(local_step.local_uid)

    def refresh_task(self, item: PlanItem) -> None:
        """Re-read one task and its steps from Microsoft To Do, so a decision about it (like
        undoing an AI change) sees edits made on other devices since the last pull. As in a
        full pull, a task deleted elsewhere is removed here, and unsynced local edits are
        left for retry_pending() - a task with any is skipped, since its local copy is newer.
        Raises GraphAuthError if sign-in is needed; other failures leave the local copy as is."""
        with self._lock:
            ref = self._task_graph_ref(item)
            if ref is None or item.sync_status in _UNSYNCED:
                return
            try:
                remote = self.client.get_task(*ref)
                remote_steps = self.client.list_checklist_items(*ref)
            except GraphNotFoundError:
                self.plan_store.delete_task(item.local_uid)
                return
            except GraphError as exc:
                logger.warning("Couldn't refresh '%s' from Microsoft To Do: %s", item.title, exc)
                return
            self.plan_store.overwrite_from_remote(item.local_uid, **_remote_task_fields(remote))
            self._reconcile_steps(item, remote_steps)

    def pull_steps_for_task(self, item: PlanItem) -> list[Step]:
        """Refresh one task's Steps on demand (e.g. when it's opened in the detail pane)."""
        with self._lock:
            ref = self._task_graph_ref(item)
            if ref is None:
                return self.plan_store.steps_for_task(item.local_uid)
            try:
                remote_items = self.client.list_checklist_items(*ref)
            except GraphError as exc:
                logger.warning("Failed to pull steps for '%s': %s", item.title, exc)
            else:
                self._reconcile_steps(item, remote_items)
            return self.plan_store.steps_for_task(item.local_uid)

    # -- Push: local -> Microsoft To Do ---------------------------------------------------

    def retry_pending(self) -> int:
        """Re-attempt syncing any task or step left in 'pending' or 'error' state (e.g. from
        an offline session or a transient failure). Returns how many were retried."""
        with self._lock:
            tasks = self.plan_store.unsynced_tasks()
            for item in tasks:
                if item.graph_task_id:
                    self.push_update(item)
                else:
                    self.push_task(item)

            # Steps of a task that was just created above were already pushed with it.
            steps = self.plan_store.unsynced_steps()
            for step in steps:
                if step.graph_checklist_item_id:
                    self.push_step_check(step)
                else:
                    self.push_add_step(step)
            return len(tasks) + len(steps)

    def push_list(self, plan_list: PlanList) -> None:
        with self._lock:
            self._push_list(plan_list)

    def _push_list(self, plan_list: PlanList) -> None:
        try:
            created = self.client.create_task_list(plan_list.name)
        except GraphError as exc:
            logger.warning("Failed to create Microsoft To Do list '%s': %s", plan_list.name, exc)
            return
        self.plan_store.set_list_graph_id(plan_list.id, created["id"])

    def push_rename_list(self, plan_list: PlanList) -> str | None:
        if not plan_list.graph_list_id:
            return None
        with self._lock:
            try:
                self.client.update_task_list(plan_list.graph_list_id, plan_list.name)
                return None
            except GraphError as exc:
                logger.warning("Failed to rename list '%s': %s", plan_list.name, exc)
                return f"Renamed '{plan_list.name}' locally, but couldn't rename it in Microsoft To Do: {exc}"

    def push_delete_list(self, graph_list_id: str | None, name: str) -> str | None:
        if not graph_list_id:
            return None
        with self._lock:
            try:
                self.client.delete_task_list(graph_list_id)
                return None
            except GraphNotFoundError:
                return None
            except GraphError as exc:
                logger.warning("Failed to delete list '%s': %s", name, exc)
                return f"Deleted '{name}' locally, but couldn't delete it in Microsoft To Do: {exc}"

    def _task_graph_ref(self, item: PlanItem) -> tuple[str, str] | None:
        if not item.graph_task_id:
            return None
        plan_list = self.plan_store.get_list_by_id(item.list_id)
        if plan_list is None or not plan_list.graph_list_id:
            return None
        return plan_list.graph_list_id, item.graph_task_id

    def push_task(self, item: PlanItem) -> None:
        """Create a newly-added local task (and any steps it already has) in its Microsoft
        To Do list. Never raises - failures are recorded on sync_status so the UI can show
        them, without blocking the local plan from working offline."""
        with self._lock:
            # Work from what's stored now, not the caller's snapshot of it.
            item = self.plan_store.get_task(item.local_uid)
            if item is None or item.graph_task_id:
                return  # deleted here since, or already created (e.g. by a retry)
            plan_list = self.plan_store.get_list_by_id(item.list_id)
            if plan_list is None or not plan_list.graph_list_id:
                self.plan_store.mark_sync_error(
                    item.local_uid, f"'{item.list_name}' isn't linked to Microsoft To Do yet"
                )
                return

            payload = build_task_payload(
                title=item.title,
                notes=item.notes,
                due_date=item.due_date,
                status=item.status,
                importance=item.importance,
            )
            try:
                created = self.client.create_task(plan_list.graph_list_id, payload)
            except GraphError as exc:
                logger.warning("Failed to sync task '%s' to Microsoft To Do: %s", item.title, exc)
                self.plan_store.mark_sync_error(item.local_uid, str(exc))
                return

            self.plan_store.mark_synced(item.local_uid, created["id"], created.get("@odata.etag"))
            for step in self.plan_store.steps_for_task(item.local_uid):
                if not step.graph_checklist_item_id:
                    self.push_add_step(step)

    def push_update(self, item: PlanItem) -> str | None:
        """Push title/notes/due date/importance/status changes for an already-existing task.
        Returns a human-readable notice if something noteworthy happened (e.g. a conflict)."""
        with self._lock:
            # Push what's stored now rather than the caller's snapshot: an earlier push in
            # the same batch may already have given the task a newer etag.
            item = self.plan_store.get_task(item.local_uid)
            if item is None:
                return None  # deleted here since - that's pushed on its own
            if not item.graph_task_id:
                # Never successfully synced before - nothing to PATCH, just create it now.
                self.push_task(item)
                return None

            plan_list = self.plan_store.get_list_by_id(item.list_id)
            if plan_list is None or not plan_list.graph_list_id:
                self.plan_store.mark_sync_error(
                    item.local_uid, f"'{item.list_name}' isn't linked to Microsoft To Do yet"
                )
                return None

            payload = build_task_payload(
                title=item.title,
                notes=item.notes,
                due_date=item.due_date,
                status=item.status,
                importance=item.importance,
                for_update=True,
            )
            try:
                updated = self.client.update_task(plan_list.graph_list_id, item.graph_task_id, payload, etag=item.etag)
                self.plan_store.mark_synced(item.local_uid, item.graph_task_id, updated.get("@odata.etag"))
                return None
            except GraphConflictError:
                return self._handle_update_conflict(item, plan_list.graph_list_id)
            except GraphError as exc:
                logger.warning("Failed to sync update for '%s': %s", item.title, exc)
                self.plan_store.mark_sync_error(item.local_uid, str(exc))
                return None

    def _handle_update_conflict(self, item: PlanItem, graph_list_id: str) -> str:
        """The task changed on another device since our last sync. Policy: keep the remote
        version (don't clobber someone else's edit), refresh our local copy and etag, and
        tell the user so they can re-apply their change if they still want it."""
        try:
            remote = self.client.get_task(graph_list_id, item.graph_task_id)
        except GraphError as exc:
            self.plan_store.mark_sync_error(
                item.local_uid, f"Conflict detected but couldn't refresh remote state: {exc}"
            )
            return (
                f"'{item.title}' changed on another device and I couldn't refresh it - check Microsoft To Do directly."
            )

        fields = _remote_task_fields(remote)
        self.plan_store.record_conflict(
            item.local_uid,
            title=fields["title"],
            status=fields["status"],
            due_date=fields["due_date"],
            etag=fields["etag"],
            notes=fields["notes"],
            importance=fields["importance"],
            message="Changed on another device since the last sync - your edit wasn't applied.",
        )
        return (
            f"Heads up: '{item.title}' was changed on another device (now '{fields['title']}', {fields['status']}). "
            "I kept that version - say it again if you still want your change applied."
        )

    def push_move(self, item: PlanItem, previous_graph_ref: tuple[str, str] | None) -> str | None:
        """Microsoft Graph has no 'move between lists' operation for tasks, so a move is a
        delete in the old list followed by a create (steps included) in the new one. If the
        create fails, the task stays pending locally and retry_pending() creates it later."""
        with self._lock:
            notice = None
            if previous_graph_ref:
                try:
                    self.client.delete_task(*previous_graph_ref)
                except GraphNotFoundError:
                    pass
                except GraphError as exc:
                    logger.warning("Couldn't remove old copy of '%s' while moving: %s", item.title, exc)
                    notice = f"Moved '{item.title}', but couldn't remove the old copy from Microsoft To Do: {exc}"

            self.push_task(item)
            return notice

    def push_delete(self, previous_graph_ref: tuple[str, str] | None, title: str) -> str | None:
        if not previous_graph_ref:
            return None  # was never synced, nothing remote to remove

        with self._lock:
            try:
                self.client.delete_task(*previous_graph_ref)
                return None
            except GraphNotFoundError:
                return None  # already gone remotely
            except GraphError as exc:
                logger.warning("Couldn't delete '%s' from Microsoft To Do: %s", title, exc)
                return f"Removed '{title}' locally, but couldn't remove it from Microsoft To Do: {exc}"

    # -- Steps -----------------------------------------------------------------------------

    def _step_parent_ref(self, step: Step) -> tuple[str, str] | None:
        task = self.plan_store.get_task(step.task_local_uid)
        ref = self._task_graph_ref(task) if task else None
        if ref is None:
            self.plan_store.mark_step_sync_error(step.local_uid, "parent task isn't synced to Microsoft To Do yet")
        return ref

    def _refresh_parent_task(self, task_local_uid: str) -> None:
        """Changing a task's steps gives the task a new etag on the server. Re-read it so the
        next edit to the task isn't mistaken for a conflict. overwrite_from_remote skips a
        task with unsynced local edits, so those are never lost."""
        item = self.plan_store.get_task(task_local_uid)
        ref = self._task_graph_ref(item) if item else None
        if ref is None:
            return
        try:
            remote = self.client.get_task(*ref)
        except GraphError as exc:
            logger.warning("Couldn't refresh '%s' after a step change: %s", item.title, exc)
            return
        self.plan_store.overwrite_from_remote(item.local_uid, **_remote_task_fields(remote))

    def push_add_step(self, step: Step) -> None:
        with self._lock:
            step = self.plan_store.get_step(step.local_uid)
            if step is None or step.graph_checklist_item_id:
                return  # deleted here since, or already created along with its task
            ref = self._step_parent_ref(step)
            if ref is None:
                return
            try:
                created = self.client.create_checklist_item(*ref, step.display_name, is_checked=step.is_checked)
            except GraphError as exc:
                logger.warning("Failed to sync step '%s': %s", step.display_name, exc)
                self.plan_store.mark_step_sync_error(step.local_uid, str(exc))
                return
            self.plan_store.mark_step_synced(step.local_uid, created["id"])
            self._refresh_parent_task(step.task_local_uid)

    def push_step_check(self, step: Step) -> None:
        """Push a step's checked/unchecked state. No conflict handling is needed or
        possible here - checklistItem has no @odata.etag."""
        with self._lock:
            step = self.plan_store.get_step(step.local_uid)
            if step is None:
                return  # deleted here since
            if not step.graph_checklist_item_id:
                self.push_add_step(step)
                return
            ref = self._step_parent_ref(step)
            if ref is None:
                return
            try:
                self.client.update_checklist_item(*ref, step.graph_checklist_item_id, {"isChecked": step.is_checked})
            except GraphError as exc:
                logger.warning("Failed to sync step '%s': %s", step.display_name, exc)
                self.plan_store.mark_step_sync_error(step.local_uid, str(exc))
                return
            self.plan_store.mark_step_synced(step.local_uid, step.graph_checklist_item_id)
            self._refresh_parent_task(step.task_local_uid)

    def push_delete_step(
        self,
        previous_step_graph_ref: tuple[str, str, str] | None,
        display_name: str,
        task_local_uid: str | None = None,
    ) -> str | None:
        if not previous_step_graph_ref:
            return None  # was never synced, nothing remote to remove

        with self._lock:
            try:
                self.client.delete_checklist_item(*previous_step_graph_ref)
            except GraphNotFoundError:
                pass  # already gone remotely
            except GraphError as exc:
                logger.warning("Couldn't delete step '%s' from Microsoft To Do: %s", display_name, exc)
                return f"Removed step '{display_name}' locally, but couldn't remove it from Microsoft To Do: {exc}"
            if task_local_uid:
                self._refresh_parent_task(task_local_uid)
            return None
