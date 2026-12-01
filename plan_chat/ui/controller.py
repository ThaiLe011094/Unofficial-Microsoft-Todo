import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Protocol

import flet as ft

from plan_chat.actions.models import ActionResult, ActionType, ProposedAction
from plan_chat.chat.orchestrator import ChatOrchestrator
from plan_chat.chat.rewind import UndoRecord
from plan_chat.graph.auth import SignInRequired
from plan_chat.plan.models import PlanItem, PlanList, Step
from plan_chat.ui import background, theme

logger = logging.getLogger(__name__)

AUTO_SYNC_SECONDS = 300


class Shell(Protocol):
    """App-level actions the account's UI can trigger (accounts, appearance)."""

    theme_mode: str

    def set_theme_mode(self, mode: str) -> None: ...
    def active_account_label(self) -> tuple[str, str] | None: ...
    def other_accounts(self) -> list[tuple[str, str]]: ...
    def switch_account(self, account_id: str) -> None: ...
    def add_account(self) -> None: ...
    def reauthenticate(self) -> None: ...
    def request_sign_out(self) -> None: ...
    def ai_label(self) -> str: ...
    def open_ai_settings(self) -> None: ...


@dataclass(frozen=True)
class View:
    kind: str  # "list" | "important" | "planned" | "search"
    list_id: int | None = None
    query: str = ""


IMPORTANT = View("important")
PLANNED = View("planned")


def show_toast(page: ft.Page, message: str, *, error: bool = False) -> None:
    page.show_dialog(
        ft.SnackBar(
            ft.Text(message, color=theme.ON_DANGER if error else theme.ON_TOAST),
            bgcolor=theme.DANGER if error else theme.TOAST_BG,
            duration=6000 if error else 3500,
        )
    )


class AppController:
    """Single source of UI state. Components subscribe a refresh callback; every mutation
    goes through here. Blocking work (SQLite pulls, Microsoft Graph, LM Studio) runs in a
    worker thread via asyncio.to_thread, and controls are only touched back on the event
    loop thread - Flet doesn't support updating the UI from other threads."""

    def __init__(self, page: ft.Page, orchestrator: ChatOrchestrator, shell: Shell):
        self.page = page
        self.orchestrator = orchestrator
        self.store = orchestrator.plan_store
        self.shell = shell
        # Set when the user switches or signs out of this account: late background
        # results for it are then dropped instead of touching the new account's screen.
        self.closed = False
        self._auto_sync_task = None
        self.view = View("list")
        self._view_before_search: View | None = None
        self.selected_task_uid: str | None = None
        self.chat_visible = True
        self.sidebar_visible = True
        self.sync_state = "offline" if orchestrator.graph_sync is None else "idle"
        self.sync_detail = ""
        self.last_synced_at: datetime | None = None
        self._sync_running = False
        self._listeners: list[Callable[[], None]] = []
        self._chat_send: Callable[[str], None] | None = None

    # -- Plumbing --------------------------------------------------------------------

    def subscribe(self, refresh: Callable[[], None]) -> None:
        self._listeners.append(refresh)

    def refresh(self) -> None:
        if self.closed:
            return
        self._ensure_valid_view()
        for listener in self._listeners:
            listener()
        self.page.update()

    def close(self) -> None:
        self.closed = True
        if self._auto_sync_task is not None:
            self._auto_sync_task.cancel()

    def run_in_background(
        self,
        work: Callable[[], Any],
        on_done: Callable[[Any], None] | None = None,
        on_error: Callable[[Exception], None] | None = None,
    ) -> None:
        def done(result: Any) -> None:
            if self.closed:
                return
            if on_done is not None:
                on_done(result)
            self.refresh()

        def failed(exc: Exception) -> None:
            if self.closed:
                return
            if on_error is not None:
                logger.warning("Background work failed: %s", exc)
                on_error(exc)
            else:
                logger.error("Background work failed", exc_info=exc)
                self.notify(f"Something went wrong: {exc}", error=True)
            self.refresh()

        background.run_in_background(self.page, work, on_done=done, on_error=failed)

    def notify(self, message: str, *, error: bool = False) -> None:
        if not self.closed:
            show_toast(self.page, message, error=error)

    def _show_notices(self, notices: list[str]) -> None:
        for notice in notices:
            self.notify(notice, error=True)

    def account_label(self) -> tuple[str, str] | None:
        return self.shell.active_account_label()

    # -- Views -----------------------------------------------------------------------

    def _ensure_valid_view(self) -> None:
        if self.view.kind == "list" and (self.view.list_id is None or not self.store.get_list_by_id(self.view.list_id)):
            fallback = self.store.default_list() or next(iter(self.store.all_lists()), None)
            self.view = View("list", list_id=fallback.id if fallback else None)
            self.orchestrator.current_list_id = self.view.list_id
        if self.selected_task_uid and self.store.get_task(self.selected_task_uid) is None:
            self._set_selected(None)

    def select_view(self, view: View) -> None:
        self.view = view
        self._view_before_search = None
        self.orchestrator.current_list_id = view.list_id
        self._set_selected(None)
        self.refresh()

    def search(self, query: str) -> None:
        if query.strip():
            if self.view.kind != "search":
                self._view_before_search = self.view
            self.view = View("search", query=query)
        elif self.view.kind == "search":
            self.view = self._view_before_search or View("list")
            self._view_before_search = None
        self.refresh()

    def current_list(self) -> PlanList | None:
        return self.store.get_list_by_id(self.view.list_id) if self.view.list_id else None

    def view_tasks(self) -> list[PlanItem]:
        if self.view.kind == "important":
            return self.store.important_tasks()
        if self.view.kind == "planned":
            return self.store.planned_tasks()
        if self.view.kind == "search":
            return self.store.search_tasks(self.view.query)
        return self.store.all_tasks_for_list(self.view.list_id) if self.view.list_id else []

    def can_add_tasks(self) -> bool:
        if self.view.kind == "search":
            return False
        if self.view.kind == "list":
            plan_list = self.current_list()
            return plan_list is not None and plan_list.wellknown_list_name != "flaggedEmails"
        return self.store.default_list() is not None

    # -- Task selection & mutations ---------------------------------------------------

    def selected_task(self) -> PlanItem | None:
        return self.store.get_task(self.selected_task_uid) if self.selected_task_uid else None

    def _set_selected(self, local_uid: str | None) -> None:
        self.selected_task_uid = local_uid
        self.orchestrator.focused_task_local_uid = local_uid

    def select_task(self, local_uid: str | None) -> None:
        self._set_selected(local_uid)
        self.refresh()
        item = self.selected_task()
        sync = self.orchestrator.graph_sync
        if item is not None and sync is not None and item.graph_task_id:
            # Steps came in with the last full pull; refresh them in case they changed elsewhere.
            self.run_in_background(lambda: sync.pull_steps_for_task(item))

    def perform(self, actions: list[ProposedAction]) -> list[ActionResult]:
        """Apply UI-driven actions locally right away (instant feedback), then push them
        to Microsoft To Do in the background."""
        results, notices = self.orchestrator.apply_local(actions)
        self._show_notices(notices)
        self.refresh()
        succeeded = [r for r in results if r.success]
        if succeeded and self.orchestrator.graph_sync is not None:
            self.run_in_background(lambda: self.orchestrator.sync_results(succeeded), on_done=self._show_notices)
        return results

    def add_task(self, title: str) -> None:
        title = title.strip()
        if not title or not self.can_add_tasks():
            return
        if self.view.kind == "list":
            action = ProposedAction(type=ActionType.CREATE_TASK, title=title, list_id=self.view.list_id)
        else:
            # Like the real app, smart views add to the default "Tasks" list.
            action = ProposedAction(
                type=ActionType.CREATE_TASK,
                title=title,
                list_id=self.store.default_list().id,
                importance="high" if self.view.kind == "important" else None,
                due_date=date.today().isoformat() if self.view.kind == "planned" else None,
            )
        self.perform([action])

    def toggle_completed(self, item: PlanItem) -> None:
        kind = ActionType.REOPEN_TASK if item.is_completed else ActionType.COMPLETE_TASK
        self.perform([ProposedAction(type=kind, local_id=item.local_uid)])

    def toggle_important(self, item: PlanItem) -> None:
        importance = "normal" if item.is_important else "high"
        self.perform([ProposedAction(type=ActionType.UPDATE_TASK, local_id=item.local_uid, importance=importance)])

    def rename_task(self, item: PlanItem, title: str) -> None:
        title = title.strip()
        if title and title != item.title:
            self.perform([ProposedAction(type=ActionType.UPDATE_TASK, local_id=item.local_uid, title=title)])

    def set_notes(self, item: PlanItem, notes: str) -> None:
        notes = notes.strip()
        if notes == (item.notes or ""):
            return
        if notes:
            action = ProposedAction(type=ActionType.UPDATE_TASK, local_id=item.local_uid, notes=notes)
        else:
            action = ProposedAction(type=ActionType.UPDATE_TASK, local_id=item.local_uid, clear_notes=True)
        self.perform([action])

    def set_due_date(self, item: PlanItem, iso_date: str | None) -> None:
        if iso_date == item.due_date:
            return
        if iso_date:
            action = ProposedAction(type=ActionType.UPDATE_TASK, local_id=item.local_uid, due_date=iso_date)
        else:
            action = ProposedAction(type=ActionType.UPDATE_TASK, local_id=item.local_uid, clear_due_date=True)
        self.perform([action])

    def delete_task(self, item: PlanItem) -> None:
        if self.selected_task_uid == item.local_uid:
            self._set_selected(None)
        self.perform([ProposedAction(type=ActionType.DELETE_TASK, local_id=item.local_uid)])

    def steps_for(self, item: PlanItem) -> list[Step]:
        return self.store.steps_for_task(item.local_uid)

    def add_step(self, item: PlanItem, text: str) -> None:
        if text.strip():
            self.perform([ProposedAction(type=ActionType.ADD_STEP, local_id=item.local_uid, title=text.strip())])

    def toggle_step(self, step: Step) -> None:
        kind = ActionType.REOPEN_STEP if step.is_checked else ActionType.COMPLETE_STEP
        self.perform([ProposedAction(type=kind, local_id=step.task_local_uid, step_local_id=step.local_uid)])

    def delete_step(self, step: Step) -> None:
        self.perform(
            [ProposedAction(type=ActionType.DELETE_STEP, local_id=step.task_local_uid, step_local_id=step.local_uid)]
        )

    # -- Lists -----------------------------------------------------------------------

    def create_list(self, name: str) -> None:
        name = name.strip()
        if not name:
            return
        plan_list = self.store.create_list(name)
        self.select_view(View("list", list_id=plan_list.id))
        sync = self.orchestrator.graph_sync
        if sync is not None:
            self.run_in_background(lambda: sync.push_list(plan_list))

    def rename_list(self, plan_list: PlanList, name: str) -> None:
        name = name.strip()
        if not name or name == plan_list.name or plan_list.is_builtin:
            return
        self.store.rename_list(plan_list.id, name)
        self.refresh()
        sync = self.orchestrator.graph_sync
        if sync is not None:
            renamed = self.store.get_list_by_id(plan_list.id)
            self.run_in_background(
                lambda: sync.push_rename_list(renamed), on_done=lambda n: self._show_notices([n] if n else [])
            )

    def delete_list(self, plan_list: PlanList) -> None:
        if plan_list.is_builtin:
            return
        self.store.delete_list(plan_list.id)
        self.select_view(View("list"))
        sync = self.orchestrator.graph_sync
        if sync is not None:
            self.run_in_background(
                lambda: sync.push_delete_list(plan_list.graph_list_id, plan_list.name),
                on_done=lambda n: self._show_notices([n] if n else []),
            )

    # -- Chat ------------------------------------------------------------------------

    def register_chat(self, send: Callable[[str], None]) -> None:
        self._chat_send = send

    def toggle_chat(self) -> None:
        self.chat_visible = not self.chat_visible
        self.refresh()

    def toggle_sidebar(self) -> None:
        self.sidebar_visible = not self.sidebar_visible
        self.refresh()

    def undo_ai_changes(self, records: list[UndoRecord], then: Callable[[bool], None]) -> None:
        """Reverse task changes the AI made (newest first) in the background, keeping
        anything changed since - here, or in Microsoft To Do, which the affected tasks are
        re-read from first. Calls then(succeeded) on the UI thread once it's synced."""

        def done(outcome: tuple[int, list[str], list[str]]) -> None:
            undone, kept, notices = outcome
            summary = [f"Undid {undone} change{'s' if undone != 1 else ''} the AI had made."] if undone else []
            if kept:
                summary.append(" ".join(kept[:3]) + (f" (+{len(kept) - 3} more)" if len(kept) > 3 else ""))
            if summary:
                self.notify(" ".join(summary))
            self._show_notices(notices)
            then(True)

        def failed(exc: Exception) -> None:
            self.notify(f"Couldn't undo the AI's changes: {exc}", error=True)
            then(False)

        self.run_in_background(lambda: self.orchestrator.undo_changes(records), on_done=done, on_error=failed)

    def resolve_ai_deletes(self, reply_id: int, confirm: bool, then: Callable[[], None]) -> None:
        """Apply (confirm) or drop the deletions an AI reply is waiting on - in the background,
        since confirming syncs - then call then() on the UI thread."""

        def failed(exc: Exception) -> None:
            self.notify(f"Couldn't do that: {exc}", error=True)
            then()

        self.run_in_background(
            lambda: self.orchestrator.resolve_deletes(reply_id, confirm), on_done=lambda _: then(), on_error=failed
        )

    def ask_ai_to_plan(self, item: PlanItem) -> None:
        self._set_selected(item.local_uid)
        self.chat_visible = True
        self.refresh()
        if self._chat_send is not None:
            self._chat_send(f'Help me break down "{item.title}" into clear, actionable steps.')

    # -- Sync ------------------------------------------------------------------------

    def sync_now(self) -> None:
        sync = self.orchestrator.graph_sync
        if sync is None or self._sync_running or self.closed:
            return
        self._sync_running = True
        self.sync_state = "syncing"
        self.refresh()

        def work() -> int:
            sync.pull_all()
            return sync.retry_pending()

        def done(_retried: int) -> None:
            self._sync_running = False
            self.sync_state = "idle"
            self.sync_detail = ""
            self.last_synced_at = datetime.now()

        def failed(exc: Exception) -> None:
            self._sync_running = False
            self.sync_state = "signin" if isinstance(exc, SignInRequired) else "error"
            self.sync_detail = str(exc)

        self.run_in_background(work, on_done=done, on_error=failed)

    def sync_or_sign_in(self) -> None:
        if self.sync_state == "signin":
            self.shell.reauthenticate()
        else:
            self.sync_now()

    def start_auto_sync(self) -> None:
        async def loop() -> None:
            while not self.closed:
                await asyncio.sleep(AUTO_SYNC_SECONDS)
                self.sync_now()

        self._auto_sync_task = self.page.run_task(loop)

    def sync_label(self) -> str:
        if self.sync_state == "offline":
            return "Local only"
        if self.sync_state == "syncing":
            return "Syncing…"
        if self.sync_state == "error":
            return "Sync failed"
        if self.sync_state == "signin":
            return "Sign-in expired"
        if self.last_synced_at is None:
            return "Not synced yet"
        if datetime.now() - self.last_synced_at < timedelta(minutes=1):
            return "Synced just now"
        return f"Synced {self.last_synced_at:%H:%M}"
