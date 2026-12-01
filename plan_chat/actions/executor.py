from plan_chat.actions.models import ActionResult, ActionType, ProposedAction
from plan_chat.plan.models import PlanItem, Step
from plan_chat.plan.store import ListNotFoundError, PlanStore, StepNotFoundError, TaskNotFoundError


def _graph_ref(plan_store: PlanStore, item: PlanItem) -> tuple[str, str] | None:
    """The (graph_list_id, graph_task_id) an already-synced task currently lives at, or
    None if it was never successfully synced to Microsoft To Do."""
    if not item.graph_task_id:
        return None
    plan_list = plan_store.get_list_by_id(item.list_id)
    if plan_list is None or not plan_list.graph_list_id:
        return None
    return plan_list.graph_list_id, item.graph_task_id


def _step_graph_ref(plan_store: PlanStore, step: Step) -> tuple[str, str, str] | None:
    if not step.graph_checklist_item_id:
        return None
    task = plan_store.get_task(step.task_local_uid)
    ref = _graph_ref(plan_store, task) if task else None
    return (*ref, step.graph_checklist_item_id) if ref else None


def _describe_update(action: ProposedAction, item: PlanItem) -> str:
    changes = []
    if action.title:
        changes.append("renamed")
    if action.due_date:
        changes.append(f"due {action.due_date}")
    elif action.clear_due_date:
        changes.append("due date removed")
    if action.notes or action.clear_notes:
        changes.append("notes updated")
    if action.importance == "high":
        changes.append("marked important")
    elif action.importance in ("normal", "low"):
        changes.append("no longer important")
    return f"Updated '{item.title}' ({', '.join(changes)})"


def _apply_one(action: ProposedAction, plan_store: PlanStore) -> ActionResult:
    kind = action.type

    if kind == ActionType.CREATE_TASK:
        item = plan_store.create_task(
            action.list_name,
            action.title,
            action.notes,
            action.due_date,
            action.importance or "normal",
            list_id=action.list_id,
        )
        return ActionResult(action, True, f"Added '{item.title}' to {item.list_name}", item.local_uid, item=item)

    if kind == ActionType.UPDATE_TASK:
        item = plan_store.update_task(
            action.local_id,
            title=action.title or None,
            notes=action.notes or None,
            due_date=action.due_date,
            importance=action.importance,
            clear_due_date=action.clear_due_date,
            clear_notes=action.clear_notes,
        )
        return ActionResult(action, True, _describe_update(action, item), item.local_uid, item=item)

    if kind == ActionType.COMPLETE_TASK:
        item = plan_store.complete_task(action.local_id)
        return ActionResult(action, True, f"Marked '{item.title}' done", item.local_uid, item=item)

    if kind == ActionType.REOPEN_TASK:
        item = plan_store.reopen_task(action.local_id)
        return ActionResult(action, True, f"Reopened '{item.title}'", item.local_uid, item=item)

    if kind == ActionType.MOVE_TASK:
        previous_ref = _graph_ref(plan_store, plan_store.get_task(action.local_id))
        item = plan_store.move_task(action.local_id, action.target_list_name, target_list_id=action.target_list_id)
        return ActionResult(
            action,
            True,
            f"Moved '{item.title}' to {item.list_name}",
            item.local_uid,
            item=item,
            previous_graph_ref=previous_ref,
        )

    if kind == ActionType.DELETE_TASK:
        old_item = plan_store.get_task(action.local_id)
        previous_ref = _graph_ref(plan_store, old_item)
        plan_store.delete_task(action.local_id)
        return ActionResult(
            action,
            True,
            f"Removed '{old_item.title}'",
            old_item.local_uid,
            item=old_item,
            previous_graph_ref=previous_ref,
        )

    if kind == ActionType.ADD_STEP:
        step = plan_store.create_step(action.local_id, action.title)
        task = plan_store.get_task(action.local_id)
        return ActionResult(
            action, True, f"Added step '{step.display_name}' to '{task.title}'", task.local_uid, item=task, step=step
        )

    if kind in (ActionType.COMPLETE_STEP, ActionType.REOPEN_STEP):
        if kind == ActionType.COMPLETE_STEP:
            step, verb = plan_store.complete_step(action.step_local_id), "Checked off"
        else:
            step, verb = plan_store.reopen_step(action.step_local_id), "Unchecked"
        return ActionResult(action, True, f"{verb} step '{step.display_name}'", step.task_local_uid, step=step)

    if kind == ActionType.DELETE_STEP:
        old_step = plan_store.get_step(action.step_local_id)
        previous_ref = _step_graph_ref(plan_store, old_step)
        plan_store.delete_step(action.step_local_id)
        return ActionResult(
            action,
            True,
            f"Removed step '{old_step.display_name}'",
            old_step.task_local_uid,
            step=old_step,
            previous_step_graph_ref=previous_ref,
        )

    return ActionResult(action, False, f"Unsupported action type '{kind}'")


def apply(actions: list[ProposedAction], plan_store: PlanStore) -> list[ActionResult]:
    results: list[ActionResult] = []
    for action in actions:
        try:
            results.append(_apply_one(action, plan_store))
        except (TaskNotFoundError, ListNotFoundError, StepNotFoundError) as exc:
            results.append(ActionResult(action, False, f"Couldn't apply {action.type.value}: {exc}"))
    return results
