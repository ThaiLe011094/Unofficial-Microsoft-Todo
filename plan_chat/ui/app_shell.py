import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import flet as ft

from plan_chat.account_manager import resolve_active_account, set_active_account
from plan_chat.chat.history import ChatHistoryStore
from plan_chat.chat.orchestrator import ChatOrchestrator
from plan_chat.config import DATA_DIR_OVERRIDDEN, DB_OVERRIDE, LOCAL_DB_PATH
from plan_chat.graph.auth import GraphAuthenticator, GraphAuthError, SignInCancelled
from plan_chat.graph.client import GraphClient
from plan_chat.graph.sync_service import GraphSyncService
from plan_chat.llm.client import LLMClient, create_client
from plan_chat.llm.providers import PROVIDERS, get_provider
from plan_chat.llm.secrets import ApiKeyStore
from plan_chat.plan.store import PlanStore
from plan_chat.settings import THEME_MODES, load_settings, save_settings
from plan_chat.storage.accounts import account_db_path, remove_account_data
from plan_chat.storage.data_dir import move_legacy_data
from plan_chat.storage.db import LockedConnection, get_connection
from plan_chat.ui import background, theme
from plan_chat.ui.ai_settings import open_ai_settings_dialog
from plan_chat.ui.chat_panel import build_chat_panel
from plan_chat.ui.controller import AppController, show_toast
from plan_chat.ui.dialogs import close_dialog
from plan_chat.ui.list_sidebar import build_list_sidebar
from plan_chat.ui.sign_in import build_sign_in_screen, device_code_dialog
from plan_chat.ui.task_detail import build_task_detail
from plan_chat.ui.task_list import build_task_list
from plan_chat.ui.top_bar import build_top_bar

logger = logging.getLogger(__name__)


@dataclass
class Session:
    """Everything that belongs to one signed-in account's window contents."""

    account_id: str | None
    conn: LockedConnection
    orchestrator: ChatOrchestrator
    controller: AppController
    graph_client: GraphClient | None

    def close(self) -> None:
        self.controller.close()
        self.orchestrator.llm.close()
        if self.graph_client is not None:
            self.graph_client.close()
        self.conn.close()


def configure_page(page: ft.Page) -> None:
    page.title = "Plan Chat"
    page.padding = 0
    page.spacing = 0
    page.window.width = 1440
    page.window.height = 900
    page.window.min_width = 960
    page.window.min_height = 600


def build_main_view(controller: AppController) -> ft.Control:
    return ft.Column(
        [
            build_top_bar(controller),
            ft.Row(
                [
                    build_list_sidebar(controller),
                    build_task_list(controller),
                    build_task_detail(controller),
                    build_chat_panel(controller),
                ],
                spacing=0,
                expand=True,
                vertical_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
        ],
        spacing=0,
        expand=True,
    )


class App:
    """Owns what outlives a single account: settings (theme, active account), the shared
    Microsoft sign-in, and which account's session is on screen."""

    def __init__(
        self,
        page: ft.Page,
        *,
        enable_sync: bool = True,
        wrap_root: Callable[[ft.Control], ft.Control] | None = None,
    ):
        self.page = page
        self.enable_sync = enable_sync
        self._wrap_root = wrap_root or (lambda root: root)
        if not DATA_DIR_OVERRIDDEN:
            move_legacy_data()  # before anything reads or writes the data folder
        self.settings = load_settings()
        self.key_store = ApiKeyStore()
        self.session: Session | None = None
        self._signing_in = False
        try:
            self.authenticator: GraphAuthenticator | None = GraphAuthenticator()
        except GraphAuthError as exc:
            logger.warning("Microsoft sign-in unavailable: %s", exc)
            self.authenticator = None
        # Flet services register with the page they're created under.
        self._clipboard = ft.Clipboard()
        self._url_launcher = ft.UrlLauncher()

    # -- Startup and sessions ----------------------------------------------------------

    def start(self) -> None:
        configure_page(self.page)
        theme.apply_theme(self.page, self.settings.theme_mode)
        self.page.on_platform_brightness_change = self._on_platform_brightness_change
        if self.authenticator is None:
            self._open_session(None)
            return
        account_id = resolve_active_account(self.settings, self.authenticator)
        if account_id:
            self._open_session(account_id)
        else:
            self._show_sign_in_screen()

    def _on_platform_brightness_change(self, e: ft.Event) -> None:
        # The content follows the OS by itself in "system" mode; the title bar is set
        # explicitly (see theme.window_brightness), so it has to be told. Flet also sends
        # this when the window is restored, not only when the OS setting changes.
        if self.settings.theme_mode == "system":
            os_brightness = theme.reported_brightness(e) or self.page.platform_brightness
            self.page.window.brightness = theme.window_brightness("system", os_brightness)
            self.page.update()

    def _show(self, root: ft.Control) -> None:
        self.page.controls.clear()
        self.page.add(self._wrap_root(root))

    def _close_session(self) -> None:
        if self.session is not None:
            self.session.close()
            self.session = None

    def _open_session(self, account_id: str | None) -> None:
        self._close_session()
        if account_id is not None:
            set_active_account(self.settings, account_id)
            db_path: Path | str = account_db_path(account_id)
        else:
            db_path = DB_OVERRIDE or LOCAL_DB_PATH

        conn = get_connection(db_path)
        store = PlanStore(conn)
        graph_client = sync = None
        if account_id is not None and self.enable_sync:
            graph_client = GraphClient(self.authenticator.for_account(account_id))
            sync = GraphSyncService(graph_client, store)
        orchestrator = ChatOrchestrator(self._make_llm_client(), store, ChatHistoryStore(conn), graph_sync=sync)
        controller = AppController(self.page, orchestrator, shell=self)
        self.session = Session(account_id, conn, orchestrator, controller, graph_client)

        self._show(build_main_view(controller))
        controller.refresh()
        if sync is not None:
            controller.sync_now()
            controller.start_auto_sync()

    def _show_sign_in_screen(self) -> None:
        self._close_session()
        self._show(build_sign_in_screen(on_sign_in=self.add_account))

    # -- AI planner ------------------------------------------------------------------

    def _make_llm_client(self) -> LLMClient:
        provider = get_provider(self.settings.ai_provider)
        base_url = (self.settings.lmstudio_url or None) if provider.is_local else None
        # The key is looked up per request (in a worker thread), so changing it takes
        # effect immediately and a keyring lookup never blocks the window.
        return create_client(
            provider, self.settings.ai_model(provider.id), lambda: self.key_store.get(provider), base_url
        )

    def ai_label(self) -> str:
        provider = get_provider(self.settings.ai_provider)
        model = self.settings.ai_model(provider.id)
        return f"{provider.short_name} · {model}" if model else provider.short_name

    def open_ai_settings(self) -> None:
        def launch(url: str) -> None:
            if url:
                self.page.run_task(self._url_launcher.launch_url, url)

        open_ai_settings_dialog(
            self.page, self.settings, self.key_store, on_saved=self._apply_ai_settings, launch_url=launch
        )

    def _apply_ai_settings(self, provider_id: str, model: str, lmstudio_url: str) -> None:
        if provider_id not in PROVIDERS:
            return
        self.settings.ai_provider = provider_id
        if model:
            self.settings.ai_models[provider_id] = model
        else:
            self.settings.ai_models.pop(provider_id, None)
        if PROVIDERS[provider_id].is_local:
            self.settings.lmstudio_url = lmstudio_url
        save_settings(self.settings)
        if self.session is not None:
            self.session.orchestrator.set_llm(self._make_llm_client())
            self.session.controller.refresh()
        show_toast(self.page, f"AI planner now uses {self.ai_label()}")

    # -- Appearance --------------------------------------------------------------------

    @property
    def theme_mode(self) -> str:
        return self.settings.theme_mode

    def set_theme_mode(self, mode: str) -> None:
        if mode not in THEME_MODES or mode == self.settings.theme_mode:
            return
        self.settings.theme_mode = mode
        save_settings(self.settings)
        theme.apply_theme(self.page, mode)
        if self.session is not None:
            self.session.controller.refresh()  # also updates the menu's checkmark
        else:
            self.page.update()

    # -- Accounts ----------------------------------------------------------------------

    def _username(self, account_id: str) -> str:
        label = self.authenticator.account_label(account_id) if self.authenticator else None
        return label[1] if label else "that account"

    def active_account_label(self) -> tuple[str, str] | None:
        if self.authenticator is None or self.session is None or self.session.account_id is None:
            return None
        return self.authenticator.account_label(self.session.account_id)

    def other_accounts(self) -> list[tuple[str, str]]:
        if self.authenticator is None:
            return []
        current = self.session.account_id if self.session else None
        return [
            (a["home_account_id"], a.get("username") or "")
            for a in self.authenticator.accounts()
            if a["home_account_id"] != current
        ]

    def switch_account(self, account_id: str) -> None:
        if self.session is not None and self.session.account_id == account_id:
            return
        self._open_session(account_id)
        show_toast(self.page, f"Switched to {self._username(account_id)}")

    def add_account(self) -> None:
        def signed_in(account_id: str) -> None:
            self._open_session(account_id)
            show_toast(self.page, f"Signed in as {self._username(account_id)}")

        self._run_sign_in(signed_in)

    def reauthenticate(self) -> None:
        session = self.session
        if session is None or session.account_id is None:
            return

        def signed_in(account_id: str) -> None:
            if self.session is not session:
                return
            if account_id == session.account_id:
                session.controller.sync_now()
            else:
                # Never quietly turn this window into a different account.
                session.controller.refresh()
                show_toast(self.page, f"You signed in as {self._username(account_id)}. Use Switch account to open it.")

        self._run_sign_in(signed_in, heading="Sign in again")

    def _run_sign_in(self, on_success: Callable[[str], None], heading: str = "Sign in to Microsoft To Do") -> None:
        if self.authenticator is None or self._signing_in:
            return
        self._signing_in = True
        auth = self.authenticator
        state: dict = {"dialog": None}

        def started(flow: dict) -> None:
            def cancel() -> None:
                auth.cancel_sign_in(flow)  # polling stops within a few seconds
                close_dialog(dialog)

            dialog = device_code_dialog(
                flow,
                heading=heading,
                on_open_page=lambda: self.page.run_task(self._url_launcher.launch_url, flow["verification_uri"]),
                on_copy_code=lambda: self._copy_code(flow["user_code"]),
                on_cancel=cancel,
            )
            state["dialog"] = dialog
            self.page.show_dialog(dialog)
            background.run_in_background(
                self.page, lambda: auth.finish_sign_in(flow), on_done=finished, on_error=failed
            )

        def finished(account_id: str) -> None:
            self._signing_in = False
            close_dialog(state["dialog"])
            on_success(account_id)

        def failed(exc: Exception) -> None:
            self._signing_in = False
            if state["dialog"] is not None:
                close_dialog(state["dialog"])
            if not isinstance(exc, SignInCancelled):
                show_toast(self.page, f"Sign-in didn't complete: {exc}", error=True)

        background.run_in_background(self.page, auth.start_sign_in, on_done=started, on_error=failed)

    def _copy_code(self, code: str) -> None:
        self.page.run_task(self._clipboard.set, code)
        show_toast(self.page, "Code copied")

    def request_sign_out(self) -> None:
        session = self.session
        if session is None or session.account_id is None or self.authenticator is None:
            return
        username = self._username(session.account_id)
        store = session.orchestrator.plan_store
        unsynced = len(store.unsynced_tasks()) + len(store.unsynced_steps())
        remove_data = ft.Checkbox(label="Also remove this account's tasks and chat history from this computer")

        lines: list[ft.Control] = [ft.Text("Your tasks stay safe in Microsoft To Do.")]
        if unsynced:
            lines.append(
                ft.Text(
                    f"{unsynced} change{'s' if unsynced != 1 else ''} made here haven't synced yet. They're kept and "
                    "sync when you sign back in - unless you remove this account's data below.",
                    color=theme.DANGER,
                )
            )
        lines.append(remove_data)

        def sign_out(e: ft.ControlEvent) -> None:
            close_dialog(dialog)
            self._sign_out(session.account_id, username, bool(remove_data.value))

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text(f"Sign out of {username}?"),
            content=ft.Column(lines, tight=True, spacing=10, width=420),
            actions=[
                ft.TextButton("Cancel", on_click=lambda e: close_dialog(dialog)),
                ft.FilledButton("Sign out", on_click=sign_out),
            ],
        )
        self.page.show_dialog(dialog)

    def _sign_out(self, account_id: str, username: str, remove_data: bool) -> None:
        self._close_session()
        self.authenticator.sign_out(account_id)
        if remove_data:
            remove_account_data(account_id)

        remaining = self.authenticator.accounts()
        if remaining:
            self._open_session(remaining[0]["home_account_id"])
        else:
            set_active_account(self.settings, None)
            self._show_sign_in_screen()
        show_toast(self.page, f"Signed out of {username}")


def main(page: ft.Page) -> None:
    App(page).start()
