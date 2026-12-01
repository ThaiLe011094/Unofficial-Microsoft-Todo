"""Undo records for changes the AI planner makes, so editing an earlier chat message can
offer to reverse what the replies being replaced did.

Nothing changed since the AI's edit is overwritten - it's kept and reported instead:
- every reversal first checks the item still looks exactly as the AI left it, and
- a task is only deleted or moved back if Microsoft To Do still has the version of it the
  AI's last change left (its etag). That also catches edits this app doesn't show, like a
  reminder, a repeat or a file added on another device."""

from dataclasses import dataclass

from plan_chat.actions.models import ActionResult, ActionType, ProposedAction
from plan_chat.plan.models import PlanItem, Step
from plan_chat.plan.store import PlanStore


@dataclass
class UndoRecord:
    description: str  # what the AI did, e.g. "Added step 'Book flight' to 'Plan trip'"
    undo: dict

    @property
    def task_local_uid(self) -> str | None:
        """The existing task this reversal touches (a step's parent for step changes)."""
        return self.undo.get("local_uid") or self.undo.get("task_local_uid")


@dataclass
class Snapshot:
    """State captured right before one action is applied."""

    task: PlanItem | None = None
    task_steps: list[Step] | None = None
    step: Step | None = None


def _task_state(item: PlanItem) -> dict:
    return {
        "title": item.title,
        "notes": item.notes,
        "due_date": item.due_date,
        "importance": item.importance,
        "status": item.status,
        "step_count": item.step_count,
    }


def snapshot_before(action: ProposedAction, store: PlanStore) -> Snapshot:
    if action.type in (ActionType.COMPLETE_STEP, ActionType.REOPEN_STEP, ActionType.DELETE_STEP):
        return Snapshot(step=store.get_step(action.step_local_id))
    if action.type in (ActionType.CREATE_TASK, ActionType.ADD_STEP) or not action.local_id:
        return Snapshot()
    task = store.get_task(action.local_id)
    steps = store.steps_for_task(action.local_id) if action.type == ActionType.DELETE_TASK else None
    return Snapshot(task=task, task_steps=steps)


def build_undo_record(action: ProposedAction, result: ActionResult, before: Snapshot) -> UndoRecord | None:
    """The reversal of one successfully applied action, or None if it changed nothing."""
    kind = action.type
    after = result.item

    if kind == ActionType.CREATE_TASK:
        undo = {"op": "delete_task", "local_uid": after.local_uid, "expect": _task_state(after)}

    elif kind == ActionType.UPDATE_TASK:
        fields, expect = {}, {}
        for name in ("title", "notes", "due_date", "importance"):
            old, new = getattr(before.task, name), getattr(after, name)
            if old != new:
                fields[name], expect[name] = old, new
        if not fields:
            return None
        undo = {"op": "restore_fields", "local_uid": after.local_uid, "fields": fields, "expect": expect}

    elif kind in (ActionType.COMPLETE_TASK, ActionType.REOPEN_TASK):
        if before.task.status == after.status:
            return None
        undo = {
            "op": "set_status",
            "local_uid": after.local_uid,
            "status": before.task.status,
            "expect_status": after.status,
        }

    elif kind == ActionType.MOVE_TASK:
        if before.task.list_id == after.list_id:
            return None
        undo = {
            "op": "move",
            "local_uid": after.local_uid,
            "list_id": before.task.list_id,
            "expect_list_id": after.list_id,
        }

    elif kind == ActionType.DELETE_TASK:
        task = before.task
        undo = {
            "op": "recreate_task",
            "list_id": task.list_id,
            "title": task.title,
            "notes": task.notes,
            "due_date": task.due_date,
            "importance": task.importance,
            "completed": task.is_completed,
            "steps": [{"display_name": s.display_name, "is_checked": s.is_checked} for s in before.task_steps or []],
        }

    elif kind == ActionType.ADD_STEP:
        step = result.step
        undo = {
            "op": "delete_step",
            "step_local_uid": step.local_uid,
            "task_local_uid": step.task_local_uid,
            "expect": {"display_name": step.display_name, "is_checked": step.is_checked},
        }

    elif kind in (ActionType.COMPLETE_STEP, ActionType.REOPEN_STEP):
        if before.step.is_checked == result.step.is_checked:
            return None
        undo = {
            "op": "set_step_checked",
            "step_local_uid": result.step.local_uid,
            "task_local_uid": result.step.task_local_uid,
            "is_checked": before.step.is_checked,
            "expect_checked": result.step.is_checked,
        }

    elif kind == ActionType.DELETE_STEP:
        step = before.step
        undo = {
            "op": "recreate_step",
            "task_local_uid": step.task_local_uid,
            "display_name": step.display_name,
            "is_checked": step.is_checked,
        }

    else:
        return None
    return UndoRecord(result.message, undo)


def stamp_versions(records: list[UndoRecord], store: PlanStore) -> None:
    """Note the Microsoft To Do version (etag) of each record's task once the AI's changes
    have synced. A task that isn't synced gets none - then only the field checks apply,
    which is all that's needed while the only copy is the local one."""
    for record in records:
        uid = record.task_local_uid
        task = store.get_task(uid) if uid else None
        synced = task is not None and task.graph_task_id and task.sync_status == "synced"
        record.undo["version"] = task.etag if synced else None


def affected_tasks(records: list[UndoRecord]) -> list[str]:
    """Local ids of the existing tasks the records' reversals touch, without repeats."""
    return list(dict.fromkeys(r.task_local_uid for r in records if r.task_local_uid))


class _Undoer:
    def __init__(self, store: PlanStore, apply_local, records: list[UndoRecord]):
        self.store = store
        self._apply_local = apply_local
        self.results: list[ActionResult] = []
        self.kept: list[str] = []
        # Tasks Microsoft To Do has a newer version of than the AI's last change to them left
        # (the newest record's stamp wins), so something changed them since - maybe in a way
        # this app doesn't show. Decided before anything is undone: undoing changes the local
        # copy, and moving a task back even clears its etag.
        versions = {r.task_local_uid: r.undo.get("version") for r in records if r.task_local_uid}
        self.changed_elsewhere = {
            uid
            for uid, version in versions.items()
            if version is not None and (task := store.get_task(uid)) is not None and task.etag != version
        }

    def run(self, *actions: ProposedAction) -> list[ActionResult]:
        results, notices = self._apply_local(list(actions))
        self.results += results
        self.kept += notices
        return results

    def run_one(self, action: ProposedAction) -> ActionResult | None:
        """The action's result if it was applied, else None (rejected or failed)."""
        results = self.run(action)
        return results[0] if results and results[0].success else None

    def apply(self, record: UndoRecord) -> bool:
        undo = record.undo
        handler = getattr(self, f"_{undo['op']}")
        return handler(undo, record.description)

    def _keep(self, reason: str) -> bool:
        self.kept.append(reason)
        return False

    def _delete_task(self, undo: dict, description: str) -> bool:
        task = self.store.get_task(undo["local_uid"])
        if task is None:
            return False  # already gone
        if _task_state(task) != undo["expect"] or task.local_uid in self.changed_elsewhere:
            return self._keep(f"Kept '{task.title}' - it changed after the AI created it.")
        return self.run_one(ProposedAction(type=ActionType.DELETE_TASK, local_id=task.local_uid)) is not None

    def _restore_fields(self, undo: dict, description: str) -> bool:
        task = self.store.get_task(undo["local_uid"])
        if task is None:
            return self._keep(f'Couldn\'t undo "{description}" - that task no longer exists.')
        unchanged = {k: v for k, v in undo["fields"].items() if getattr(task, k) == undo["expect"][k]}
        if len(unchanged) < len(undo["fields"]):
            self.kept.append(f"Kept your later edits to '{task.title}'.")
        if not unchanged:
            return False
        action = ProposedAction(type=ActionType.UPDATE_TASK, local_id=task.local_uid)
        if "title" in unchanged:
            action.title = unchanged["title"]
        if "notes" in unchanged:
            action.notes, action.clear_notes = unchanged["notes"], unchanged["notes"] is None
        if "due_date" in unchanged:
            action.due_date, action.clear_due_date = unchanged["due_date"], unchanged["due_date"] is None
        if "importance" in unchanged:
            action.importance = unchanged["importance"]
        return self.run_one(action) is not None

    def _set_status(self, undo: dict, description: str) -> bool:
        task = self.store.get_task(undo["local_uid"])
        if task is None or task.status != undo["expect_status"]:
            return self._keep(f"Kept '{task.title}' as it is now - it changed after the AI's edit.") if task else False
        kind = ActionType.COMPLETE_TASK if undo["status"] == "completed" else ActionType.REOPEN_TASK
        return self.run_one(ProposedAction(type=kind, local_id=task.local_uid)) is not None

    def _move(self, undo: dict, description: str) -> bool:
        task = self.store.get_task(undo["local_uid"])
        if task is None or task.list_id != undo["expect_list_id"]:
            return (
                self._keep(f"Kept '{task.title}' where it is - it moved again after the AI's edit.") if task else False
            )
        if task.local_uid in self.changed_elsewhere:
            return self._keep(f"Kept '{task.title}' where it is - it changed after the AI moved it.")
        if self.store.get_list_by_id(undo["list_id"]) is None:
            return self._keep(f"Couldn't move '{task.title}' back - its original list is gone.")
        return (
            self.run_one(
                ProposedAction(type=ActionType.MOVE_TASK, local_id=task.local_uid, target_list_id=undo["list_id"])
            )
            is not None
        )

    def _recreate_task(self, undo: dict, description: str) -> bool:
        plan_list = self.store.get_list_by_id(undo["list_id"]) or self.store.default_list()
        if plan_list is None:
            return self._keep(f"Couldn't bring back '{undo['title']}' - its list is gone.")
        created = self.run_one(
            ProposedAction(
                type=ActionType.CREATE_TASK,
                list_id=plan_list.id,
                title=undo["title"],
                notes=undo["notes"],
                due_date=undo["due_date"],
                importance=undo["importance"],
            )
        )
        if created is None:
            return False
        uid = created.item.local_uid
        for step in undo["steps"]:
            added = self.run_one(ProposedAction(type=ActionType.ADD_STEP, local_id=uid, title=step["display_name"]))
            if added and step["is_checked"]:
                self.run(
                    ProposedAction(type=ActionType.COMPLETE_STEP, local_id=uid, step_local_id=added.step.local_uid)
                )
        if undo["completed"]:
            self.run(ProposedAction(type=ActionType.COMPLETE_TASK, local_id=uid))
        return True

    def _delete_step(self, undo: dict, description: str) -> bool:
        step = self.store.get_step(undo["step_local_uid"])
        if step is None:
            return False
        if {"display_name": step.display_name, "is_checked": step.is_checked} != undo["expect"]:
            return self._keep(f"Kept step '{step.display_name}' - it changed after the AI added it.")
        return (
            self.run_one(
                ProposedAction(type=ActionType.DELETE_STEP, local_id=step.task_local_uid, step_local_id=step.local_uid)
            )
            is not None
        )

    def _set_step_checked(self, undo: dict, description: str) -> bool:
        step = self.store.get_step(undo["step_local_uid"])
        if step is None or step.is_checked != undo["expect_checked"]:
            return self._keep(f"Kept step '{step.display_name}' as it is now.") if step else False
        kind = ActionType.COMPLETE_STEP if undo["is_checked"] else ActionType.REOPEN_STEP
        return (
            self.run_one(ProposedAction(type=kind, local_id=step.task_local_uid, step_local_id=step.local_uid))
            is not None
        )

    def _recreate_step(self, undo: dict, description: str) -> bool:
        task = self.store.get_task(undo["task_local_uid"])
        if task is None:
            return self._keep(f"Couldn't bring back step '{undo['display_name']}' - its task is gone.")
        added = self.run_one(
            ProposedAction(type=ActionType.ADD_STEP, local_id=task.local_uid, title=undo["display_name"])
        )
        if added and undo["is_checked"]:
            self.run(
                ProposedAction(
                    type=ActionType.COMPLETE_STEP, local_id=task.local_uid, step_local_id=added.step.local_uid
                )
            )
        return added is not None


def apply_undo(records: list[UndoRecord], store: PlanStore, apply_local) -> tuple[int, list[ActionResult], list[str]]:
    """Reverse records newest-first. apply_local(actions) -> (results, notices) is the
    orchestrator's validated local apply. Returns (number undone, results to sync, notes)."""
    undoer = _Undoer(store, apply_local, records)
    undone = sum(1 for record in reversed(records) if undoer.apply(record))
    return undone, undoer.results, undoer.kept
