ACTION_FUNCTION_NAME = "propose_plan_actions"

_ACTION_ITEM_SCHEMA = {
    "type": "object",
    "properties": {
        "type": {
            "type": "string",
            "enum": [
                "create_task",
                "update_task",
                "complete_task",
                "reopen_task",
                "move_task",
                "delete_task",
                "add_step",
                "complete_step",
                "reopen_step",
                "delete_step",
            ],
        },
        "list_name": {
            "type": "string",
            "description": (
                "Which list this task belongs to - copy the exact existing list name from the plan snapshot. "
                "For move_task, the task's *current* list. Required (non-empty) for create_task/move_task. "
                "Use an empty string otherwise."
            ),
        },
        "local_id": {
            "type": "string",
            "description": (
                "The local_id of an existing task, taken from the plan snapshot. Required (non-empty) for "
                "update_task/complete_task/reopen_task/move_task/delete_task, and for all step actions it is "
                "the local_id of the step's parent task. Never invent one. Use an empty string for create_task."
            ),
        },
        "title": {
            "type": "string",
            "description": (
                "For create_task: the task's title. For add_step: the step's text. For update_task: a new "
                "title, or an empty string to keep the current one. Required (non-empty) for create_task and "
                "add_step. Use an empty string otherwise."
            ),
        },
        "step_local_id": {
            "type": "string",
            "description": (
                "The local_id of an existing step, taken from the task's steps in the snapshot. Required "
                "(non-empty) for complete_step/reopen_step/delete_step. Never invent one. Use an empty string "
                "otherwise, including for add_step (the step doesn't exist yet)."
            ),
        },
        "notes": {"type": "string", "description": "Optional notes for create_task/update_task."},
        "due_date": {
            "type": "string",
            "description": (
                "Absolute date in YYYY-MM-DD format for create_task/update_task. Resolve relative terms like "
                "'tomorrow' yourself using today's date given in context."
            ),
        },
        "importance": {
            "type": "string",
            "description": (
                "Optional for create_task/update_task: 'high' to mark the task important, 'normal' to unmark it."
            ),
        },
        "target_list_name": {
            "type": "string",
            "description": (
                "The existing list to move the task into - copy the exact name from the plan snapshot. "
                "Required (non-empty) for move_task. Use an empty string otherwise."
            ),
        },
    },
    "required": ["type", "list_name", "local_id", "title", "step_local_id", "target_list_name"],
}

ACTION_TOOL_SCHEMA = [
    {
        "type": "function",
        "function": {
            "name": ACTION_FUNCTION_NAME,
            "description": (
                "Apply one or more changes to the user's Microsoft To Do lists, tasks and steps. Call this "
                "only when the user asks to add, change, complete, reopen, move, or remove a task or step."
            ),
            "parameters": {
                "type": "object",
                "properties": {"actions": {"type": "array", "items": _ACTION_ITEM_SCHEMA}},
                "required": ["actions"],
            },
        },
    }
]
