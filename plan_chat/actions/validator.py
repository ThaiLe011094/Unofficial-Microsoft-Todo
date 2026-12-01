import re

from plan_chat.actions.models import STEP_REFERENCE_TYPES, TASK_REFERENCE_TYPES, ActionType, ProposedAction
from plan_chat.plan.store import VALID_IMPORTANCE, PlanStore

_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _normalize(action: ProposedAction) -> None:
    """Drop values that aren't usable rather than failing the whole action."""
    if action.due_date and not _DATE_RE.match(action.due_date):
        action.due_date = None
    if action.importance:
        action.importance = action.importance.strip().lower()
        if action.importance not in VALID_IMPORTANCE:
            action.importance = None


def _list_exists(name: str | None, list_id: int | None, plan_store: PlanStore) -> bool:
    if list_id is not None:
        return plan_store.get_list_by_id(list_id) is not None
    return bool(name) and plan_store.get_list(name) is not None


def _has_update(action: ProposedAction) -> bool:
    return bool(
        action.title
        or action.notes
        or action.due_date
        or action.importance
        or action.clear_due_date
        or action.clear_notes
    )


def _reject_reason(action: ProposedAction, plan_store: PlanStore) -> str | None:
    if action.type == ActionType.CREATE_TASK:
        if not action.title:
            return "create_task is missing a title"
        if not _list_exists(action.list_name, action.list_id, plan_store):
            return f"'{action.list_name}' isn't one of your existing lists"
        return None

    if action.type in TASK_REFERENCE_TYPES:
        if not action.local_id:
            return f"{action.type.value} is missing a task reference"
        if plan_store.get_task(action.local_id) is None:
            return f"couldn't find a task with id '{action.local_id}'"
        if action.type == ActionType.MOVE_TASK and not _list_exists(
            action.target_list_name, action.target_list_id, plan_store
        ):
            return f"move_task has no valid target list ('{action.target_list_name}')"
        if action.type == ActionType.UPDATE_TASK and not _has_update(action):
            return "update_task didn't say what to change"
        return None

    if action.type == ActionType.ADD_STEP:
        if not action.local_id or plan_store.get_task(action.local_id) is None:
            return f"add_step needs the local_id of an existing task (got '{action.local_id}')"
        if not action.title:
            return "add_step is missing the step's text"
        return None

    if action.type in STEP_REFERENCE_TYPES:
        if not action.step_local_id:
            return f"{action.type.value} is missing a step reference"
        step = plan_store.get_step(action.step_local_id)
        if step is None:
            return f"couldn't find a step with id '{action.step_local_id}'"
        if action.local_id and action.local_id != step.task_local_uid:
            return "that step doesn't belong to that task"
        return None

    return f"unsupported action type '{action.type}'"


def validate(
    actions: list[ProposedAction], plan_store: PlanStore
) -> tuple[list[ProposedAction], list[tuple[ProposedAction, str]]]:
    valid: list[ProposedAction] = []
    rejected: list[tuple[ProposedAction, str]] = []

    for action in actions:
        _normalize(action)
        reason = _reject_reason(action, plan_store)
        if reason:
            rejected.append((action, reason))
        else:
            valid.append(action)

    return valid, rejected
