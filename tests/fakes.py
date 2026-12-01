import itertools
import json

from plan_chat.actions.tool_schema import ACTION_FUNCTION_NAME
from plan_chat.graph.client import GraphConflictError, GraphNotFoundError


class FakeGraphClient:
    """In-memory stand-in for GraphClient with the same interface, enough to exercise
    GraphSyncService's logic without any real network/auth dependency."""

    def __init__(self):
        self.lists: dict[str, dict] = {}  # list_id -> {"id", "displayName", "wellknownListName"}
        self.tasks: dict[str, dict[str, dict]] = {}  # list_id -> {task_id -> task dict}
        self.checklist_items: dict[str, dict[str, dict]] = {}  # task_id -> {item_id -> item dict}
        self._ids = itertools.count(1)

    def _new_id(self, prefix: str) -> str:
        return f"{prefix}-{next(self._ids)}"

    def list_task_lists(self) -> list[dict]:
        return list(self.lists.values())

    def create_task_list(self, name: str, wellknown: str = "none") -> dict:
        list_id = self._new_id("list")
        entry = {"id": list_id, "displayName": name, "wellknownListName": wellknown}
        self.lists[list_id] = entry
        self.tasks[list_id] = {}
        return entry

    def update_task_list(self, list_id: str, name: str) -> dict:
        self.lists[list_id]["displayName"] = name
        return self.lists[list_id]

    def delete_task_list(self, list_id: str) -> None:
        if list_id not in self.lists:
            raise GraphNotFoundError(list_id)
        del self.lists[list_id]
        del self.tasks[list_id]

    def list_tasks(self, list_id: str, expand_steps: bool = False) -> list[dict]:
        tasks = []
        for task in self.tasks.get(list_id, {}).values():
            task = dict(task)
            steps = list(self.checklist_items.get(task["id"], {}).values())
            if expand_steps and steps:  # like Graph, the key is omitted when there are none
                task["checklistItems"] = steps
            tasks.append(task)
        return tasks

    def create_task(self, list_id: str, payload: dict) -> dict:
        task_id = self._new_id("task")
        task = {**payload, "id": task_id, "@odata.etag": self._new_id("etag")}
        self.tasks[list_id][task_id] = task
        return task

    def update_task(self, list_id: str, task_id: str, payload: dict, etag: str | None = None) -> dict:
        task = self.tasks[list_id].get(task_id)
        if task is None:
            raise GraphNotFoundError(task_id)
        if etag is not None and task["@odata.etag"] != etag:
            raise GraphConflictError("stale etag")
        task.update(payload)
        task["@odata.etag"] = self._new_id("etag")
        return task

    def get_task(self, list_id: str, task_id: str) -> dict:
        task = self.tasks[list_id].get(task_id)
        if task is None:
            raise GraphNotFoundError(task_id)
        return task

    def delete_task(self, list_id: str, task_id: str) -> None:
        if task_id not in self.tasks.get(list_id, {}):
            raise GraphNotFoundError(task_id)
        del self.tasks[list_id][task_id]
        self.checklist_items.pop(task_id, None)  # like Graph, a task's steps go with it

    def _require_task(self, list_id: str, task_id: str) -> None:
        if task_id not in self.tasks.get(list_id, {}):
            raise GraphNotFoundError(task_id)

    def _bump_task_etag(self, list_id: str, task_id: str) -> None:
        # Like real Graph: changing a task's checklist items gives the task a new etag.
        self.tasks[list_id][task_id]["@odata.etag"] = self._new_id("etag")

    def list_checklist_items(self, list_id: str, task_id: str) -> list[dict]:
        self._require_task(list_id, task_id)
        return list(self.checklist_items.get(task_id, {}).values())

    def create_checklist_item(self, list_id: str, task_id: str, display_name: str, is_checked: bool = False) -> dict:
        self._require_task(list_id, task_id)
        item_id = self._new_id("step")
        item = {"id": item_id, "displayName": display_name, "isChecked": is_checked}
        self.checklist_items.setdefault(task_id, {})[item_id] = item
        self._bump_task_etag(list_id, task_id)
        return item

    def update_checklist_item(self, list_id: str, task_id: str, item_id: str, payload: dict) -> dict:
        self._require_task(list_id, task_id)
        item = self.checklist_items.get(task_id, {}).get(item_id)
        if item is None:
            raise GraphNotFoundError(item_id)
        item.update(payload)
        self._bump_task_etag(list_id, task_id)
        return item

    def delete_checklist_item(self, list_id: str, task_id: str, item_id: str) -> None:
        self._require_task(list_id, task_id)
        if item_id not in self.checklist_items.get(task_id, {}):
            raise GraphNotFoundError(item_id)
        del self.checklist_items[task_id][item_id]
        self._bump_task_etag(list_id, task_id)


class ScriptedAI:
    """Stands in for the AI provider: replies to each chat turn with the next scripted list
    of actions."""

    def __init__(self):
        self.turns: list[list[dict]] = []

    def chat_message(self, messages, tools=None):
        actions = self.turns.pop(0)
        filled = [
            {"list_name": "", "local_id": "", "title": "", "step_local_id": "", "target_list_name": "", **a}
            for a in actions
        ]
        arguments = json.dumps({"actions": filled})
        return {
            "role": "assistant",
            "content": "Done.",
            "tool_calls": [{"type": "function", "function": {"name": ACTION_FUNCTION_NAME, "arguments": arguments}}],
        }

    def chat(self, messages):
        return ""


def ai_turn(orchestrator, ai, *actions: dict) -> int:
    """Run one chat turn where the AI proposes `actions`; returns the turn's message id."""
    ai.turns.append(list(actions))
    orchestrator.handle_user_message("please do it")
    return [m.id for m in orchestrator.history.messages() if m.role == "user"][-1]


def confirm_deletes(orchestrator) -> None:
    """Click Delete on every deletion the AI is waiting on."""
    for reply_id in orchestrator.history.pending_deletes():
        orchestrator.resolve_deletes(reply_id, confirm=True)
