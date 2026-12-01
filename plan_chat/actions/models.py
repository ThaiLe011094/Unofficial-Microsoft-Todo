from dataclasses import dataclass
from enum import StrEnum

from plan_chat.plan.models import PlanItem, Step


class ActionType(StrEnum):
    CREATE_TASK = "create_task"
    UPDATE_TASK = "update_task"
    COMPLETE_TASK = "complete_task"
    REOPEN_TASK = "reopen_task"
    MOVE_TASK = "move_task"
    DELETE_TASK = "delete_task"
    ADD_STEP = "add_step"
    COMPLETE_STEP = "complete_step"
    REOPEN_STEP = "reopen_step"
    DELETE_STEP = "delete_step"


TASK_REFERENCE_TYPES = (
    ActionType.UPDATE_TASK,
    ActionType.COMPLETE_TASK,
    ActionType.REOPEN_TASK,
    ActionType.MOVE_TASK,
    ActionType.DELETE_TASK,
)
STEP_REFERENCE_TYPES = (ActionType.COMPLETE_STEP, ActionType.REOPEN_STEP, ActionType.DELETE_STEP)


@dataclass
class ProposedAction:
    type: ActionType
    list_name: str | None = None
    local_id: str | None = None  # the task, or for step actions the step's parent task
    title: str | None = None  # the task title, or for add_step the step's text
    notes: str | None = None
    due_date: str | None = None
    target_list_name: str | None = None
    step_local_id: str | None = None
    importance: str | None = None
    # UI-only (never produced by the model): the exact list a task is created in or moved
    # to, since list names aren't unique; and explicit clears, so an empty value coming
    # from the model can never wipe data.
    list_id: int | None = None
    target_list_id: int | None = None
    clear_due_date: bool = False
    clear_notes: bool = False


@dataclass
class ActionResult:
    action: ProposedAction
    success: bool
    message: str
    task_local_uid: str | None = None
    item: PlanItem | None = None  # task after the action (for delete_task: as it was before)
    # For move/delete: the Microsoft To Do (list_id, task_id) that's now orphaned/removed.
    previous_graph_ref: tuple[str, str] | None = None
    step: Step | None = None  # step after the action (for delete_step: as it was before)
    # For delete_step: the (list_id, task_id, checklist_item_id) to remove remotely.
    previous_step_graph_ref: tuple[str, str, str] | None = None
