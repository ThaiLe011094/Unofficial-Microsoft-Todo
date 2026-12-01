from plan_chat.actions import confirmations, executor, extractor, validator
from plan_chat.actions.models import ActionResult, ActionType, ProposedAction
from plan_chat.actions.tool_schema import ACTION_TOOL_SCHEMA
from plan_chat.chat import rewind as rewind_mod
from plan_chat.chat.history import ChatHistoryStore
from plan_chat.chat.rewind import UndoRecord
from plan_chat.graph.auth import GraphAuthError
from plan_chat.graph.sync_service import GraphSyncService
from plan_chat.llm.client import LLMClient
from plan_chat.llm.prompts import build_system_prompt
from plan_chat.plan.store import PlanStore

_REPAIR_INSTRUCTION = (
    "Reformat the following as a valid JSON array of action objects matching the "
    "propose_plan_actions schema. Output only the JSON array, nothing else."
)
_HISTORY_TURNS = 20
_STEP_ACTIONS = {ActionType.ADD_STEP, ActionType.COMPLETE_STEP, ActionType.REOPEN_STEP, ActionType.DELETE_STEP}
# Deleting waits for the user's OK: task text the AI reads isn't all the user's own (flagged
# emails are written by whoever sent them), so it mustn't be able to delete things unasked.
_NEEDS_CONFIRMATION = {ActionType.DELETE_TASK, ActionType.DELETE_STEP}


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


class ChatOrchestrator:
    def __init__(
        self,
        llm: LLMClient,
        plan_store: PlanStore,
        history: ChatHistoryStore,
        graph_sync: GraphSyncService | None = None,
    ):
        self.llm = llm
        self.plan_store = plan_store
        self.history = history
        self.graph_sync = graph_sync
        # What the user is looking at in the UI, so "this task" resolves without guessing.
        self.current_list_id: int | None = None
        self.focused_task_local_uid: str | None = None

    def _repair(self, raw_block: str) -> str:
        return self.llm.chat(
            [
                {"role": "system", "content": _REPAIR_INSTRUCTION},
                {"role": "user", "content": raw_block},
            ]
        )

    def _sync_one(self, result: ActionResult) -> str | None:
        sync = self.graph_sync
        kind = result.action.type
        if kind == ActionType.CREATE_TASK:
            sync.push_task(result.item)
        elif kind in (ActionType.UPDATE_TASK, ActionType.COMPLETE_TASK, ActionType.REOPEN_TASK):
            return sync.push_update(result.item)
        elif kind == ActionType.MOVE_TASK:
            return sync.push_move(result.item, result.previous_graph_ref)
        elif kind == ActionType.DELETE_TASK:
            return sync.push_delete(result.previous_graph_ref, result.item.title)
        elif kind == ActionType.ADD_STEP:
            sync.push_add_step(result.step)
        elif kind in (ActionType.COMPLETE_STEP, ActionType.REOPEN_STEP):
            sync.push_step_check(result.step)
        elif kind == ActionType.DELETE_STEP:
            return sync.push_delete_step(
                result.previous_step_graph_ref, result.step.display_name, result.step.task_local_uid
            )
        return None

    def sync_results(self, results: list[ActionResult]) -> list[str]:
        """Push each successful action to Microsoft To Do. Returns notices worth surfacing
        to the user (e.g. an edit conflict) - other sync failures are already recorded on
        the task's sync_status for the UI to show."""
        if self.graph_sync is None:
            return []
        # Task changes first: a step change gives its task a new etag on the server, which
        # isn't picked up while the task has an unpushed edit - so pushing that edit after
        # it would look like a conflict with another device. (A task's create still comes
        # before its steps, and pushes skip anything already done, so the order is safe.)
        ordered = sorted((r for r in results if r.success), key=lambda r: r.action.type in _STEP_ACTIONS)
        notices = []
        for result in ordered:
            try:
                notice = self._sync_one(result)
            except GraphAuthError as exc:
                # The rest would fail the same way; they stay pending and sync after sign-in.
                notices.append(f"{exc} Your changes are saved here and will sync after that.")
                break
            if notice:
                notices.append(notice)
        return notices

    def apply_local(self, actions: list[ProposedAction]) -> tuple[list[ActionResult], list[str]]:
        """Validate and apply actions to the local store only (fast, no network)."""
        valid_actions, rejected = validator.validate(actions, self.plan_store)
        results = executor.apply(valid_actions, self.plan_store)
        notices = [f"Couldn't do that: {reason}" for _, reason in rejected]
        notices += [r.message for r in results if not r.success]
        return results, notices

    def apply_actions(self, actions: list[ProposedAction]) -> tuple[list[ActionResult], list[str]]:
        """Apply locally, then sync - for callers that don't need instant UI feedback."""
        results, notices = self.apply_local(actions)
        return results, notices + self.sync_results(results)

    def build_system_prompt(self) -> str:
        focused = self.plan_store.get_task(self.focused_task_local_uid) if self.focused_task_local_uid else None
        current_list = self.plan_store.get_list_by_id(self.current_list_id) if self.current_list_id else None
        return build_system_prompt(
            lists=self.plan_store.all_lists(),
            open_tasks=self.plan_store.incomplete_tasks(),
            focused_task=focused,
            focused_steps=self.plan_store.steps_for_task(focused.local_uid) if focused else None,
            current_list=current_list,
        )

    def reset_conversation(self) -> None:
        self.history.clear()

    def set_llm(self, llm: LLMClient) -> None:
        """Switch AI provider/model. The old client isn't closed here: a reply it's still
        producing should finish rather than fail; its connections are released with it."""
        self.llm = llm

    def changes_since(self, message_id: int) -> list[UndoRecord]:
        """What the AI changed in the turn starting at message_id and every later turn."""
        return self.history.actions_from(message_id)

    def rewind(self, message_id: int) -> None:
        """Drop message_id and everything after it from the conversation."""
        self.history.truncate_from(message_id)

    def undo_changes(self, records: list[UndoRecord]) -> tuple[int, list[str], list[str]]:
        """Reverse the AI changes in records, newest first, and sync that. The affected
        tasks are re-read from Microsoft To Do first, so edits made on other devices since
        are seen - and kept - rather than overwritten. Blocking (network); returns (how many
        were undone, what was kept and why, sync notices)."""
        self._refresh_from_remote(rewind_mod.affected_tasks(records))
        # Check and apply as one step (local only, so quick): an edit made in the task pane
        # meanwhile can't slip in between a check and the change it allows.
        with self.plan_store.conn.lock:
            undone, results, kept = rewind_mod.apply_undo(records, self.plan_store, self.apply_local)
        return undone, kept, self.sync_results(results)

    def _refresh_from_remote(self, task_uids: list[str]) -> None:
        if self.graph_sync is None:
            return
        for uid in task_uids:
            item = self.plan_store.get_task(uid)
            if item is None:
                continue
            try:
                self.graph_sync.refresh_task(item)
            except GraphAuthError:
                # Signed out: nothing more can be read. The version checks still cover
                # whatever was last synced, and the undo itself syncs after sign-in.
                return

    def _apply_recording_undo(self, actions: list[ProposedAction]) -> tuple[list[ActionResult], list[UndoRecord]]:
        """Apply the AI's actions one at a time, recording how to reverse each from the
        state right before it, so a later edit of this turn's message can offer to undo them."""
        results, records = [], []
        for action in actions:
            before = rewind_mod.snapshot_before(action, self.plan_store)
            [result] = executor.apply([action], self.plan_store)
            results.append(result)
            if result.success and (record := rewind_mod.build_undo_record(action, result, before)):
                records.append(record)
        return results, records

    def _describe_delete(self, action: ProposedAction) -> str:
        if action.type == ActionType.DELETE_STEP:
            step = self.plan_store.get_step(action.step_local_id)
            task = self.plan_store.get_task(step.task_local_uid) if step else None
            return f"step '{step.display_name}' from '{task.title}'" if step and task else "a step"
        task = self.plan_store.get_task(action.local_id)
        return f"'{task.title}' ({task.list_name})" if task else "a task"

    def resolve_deletes(self, reply_id: int, confirm: bool) -> str:
        """Apply (confirm) or drop the deletions an AI reply proposed, and note the outcome at
        the end of that reply. Blocking when confirming (it syncs). Returns the outcome."""
        pending = self.history.pending_deletes().get(reply_id)
        if pending is None:
            return ""
        if not confirm:
            outcome = f"Kept {_join(pending.descriptions)} - nothing was deleted."
        else:
            # Checked again: the task or step may have changed or gone since the AI asked.
            valid, rejected = validator.validate(pending.actions, self.plan_store)
            results, records = self._apply_recording_undo(valid)
            try:
                notices = self.sync_results(results)
            finally:
                rewind_mod.stamp_versions(records, self.plan_store)
                self.history.log_actions(pending.turn_id, records)  # so editing that message can undo them
            outcome = "\n\n".join(p for p in (confirmations.build(results, rejected), *notices) if p)
        self.history.resolve_pending(reply_id, outcome or "Nothing was deleted.")
        return outcome

    def handle_user_message(self, text: str) -> tuple[str, list[ActionResult]]:
        """Raises LLMError if the AI provider can't be reached, so callers can show it as an
        error rather than as something the assistant said. Deletions the AI proposes aren't
        applied here: they wait on the reply for the user's OK (see resolve_deletes)."""
        for reply_id in self.history.pending_deletes():
            self.resolve_deletes(reply_id, confirm=False)  # the user moved on without answering
        turn_id = self.history.append("user", text)
        messages = [{"role": "system", "content": self.build_system_prompt()}] + self.history.recent(_HISTORY_TURNS)
        message = self.llm.chat_message(messages, tools=ACTION_TOOL_SCHEMA)

        actions, display_content = extractor.extract(message, repair_fn=self._repair)
        valid_actions, rejected = validator.validate(actions, self.plan_store)
        to_confirm = [a for a in valid_actions if a.type in _NEEDS_CONFIRMATION]
        results, records = self._apply_recording_undo([a for a in valid_actions if a.type not in _NEEDS_CONFIRMATION])
        try:
            notices = self.sync_results(results)
        finally:
            # After syncing, so each record knows its task's version in Microsoft To Do.
            rewind_mod.stamp_versions(records, self.plan_store)
            self.history.log_actions(turn_id, records)

        confirmation = confirmations.build(results, rejected)
        deletes = [(a, self._describe_delete(a)) for a in to_confirm]
        asking = f"Waiting for your OK to delete {_join([d for _, d in deletes])}." if deletes else ""
        parts = [part for part in (display_content, confirmation, *notices, asking) if part]
        full_reply = "\n\n".join(parts) if parts else "Okay."

        reply_id = self.history.append("assistant", full_reply)
        if deletes:
            self.history.add_pending_deletes(reply_id, turn_id, deletes)
        return full_reply, results
