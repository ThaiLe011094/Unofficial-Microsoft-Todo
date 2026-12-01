"""Render the app with made-up demo data and save PNG screenshots, in light and dark - for
the README, and for checking the layout after UI changes.

It runs in a throwaway data folder, so it never reads or changes your real tasks, settings,
sign-in or API keys, and it makes no Microsoft To Do or AI calls. The account shown is made
up too. A window opens briefly while it captures. Set PLAN_CHAT_DB to render a specific
database (for example a copy of your own) instead of the demo one.

Usage:
    uv run python -m scripts.capture_ui OUTPUT_DIR
"""

import os
import shutil
import sys
import tempfile
from pathlib import Path

# Set up the sandbox before anything from plan_chat is imported: it reads these at import.
_SANDBOX = Path(tempfile.mkdtemp(prefix="plan-chat-capture-"))
os.environ["PLAN_CHAT_DATA_DIR"] = str(_SANDBOX)
_USE_DEMO_DATA = not os.environ.get("PLAN_CHAT_DB")
if _USE_DEMO_DATA:
    os.environ["PLAN_CHAT_DB"] = str(_SANDBOX / "demo.db")

import asyncio  # noqa: E402
from datetime import datetime  # noqa: E402

import flet as ft  # noqa: E402

from plan_chat.graph.auth import GraphAuthError  # noqa: E402
from plan_chat.llm.secrets import ApiKeyStore  # noqa: E402
from plan_chat.settings import AppSettings  # noqa: E402
from plan_chat.ui import app_shell, theme  # noqa: E402
from plan_chat.ui.ai_settings import build_ai_settings_dialog  # noqa: E402
from plan_chat.ui.controller import View  # noqa: E402
from plan_chat.ui.sign_in import build_sign_in_screen, device_code_dialog  # noqa: E402
from scripts.demo_data import build_demo_db  # noqa: E402

_SAMPLE_FLOW = {"user_code": "ABCD1234", "verification_uri": "https://login.microsoft.com/device"}
_DEMO_ACCOUNT = ("Alex Doe", "alex@example.com")
_OPEN_TASK = "Prepare quarterly report"


class _NoMicrosoftSignIn:
    def __init__(self, *args, **kwargs):
        raise GraphAuthError("screenshots run without Microsoft sign-in")


# Local mode on the demo database, showing a made-up account as if signed in and synced.
app_shell.GraphAuthenticator = _NoMicrosoftSignIn
app_shell.App.active_account_label = lambda self: _DEMO_ACCOUNT


async def main(page: ft.Page) -> None:
    out_dir = Path(sys.argv[1])
    out_dir.mkdir(parents=True, exist_ok=True)
    shot_holder: dict[str, ft.Screenshot] = {}

    def wrap(root: ft.Control) -> ft.Control:
        shot_holder["shot"] = ft.Screenshot(root, expand=True)
        return shot_holder["shot"]

    async def capture(name: str) -> None:
        await asyncio.sleep(1.5)
        (out_dir / f"{name}.png").write_bytes(await shot_holder["shot"].capture())

    app = app_shell.App(page, enable_sync=False, wrap_root=wrap)
    app.start()
    controller = app.session.controller
    controller.sync_state, controller.last_synced_at = "idle", datetime.now()

    for mode in ("light", "dark"):
        theme.apply_theme(page, mode)
        default = controller.store.default_list()
        controller.select_view(View("list", list_id=default.id if default else None))
        controller.select_task(None)
        await capture(f"{mode}-list")

        tasks = [t for t in controller.view_tasks() if not t.is_completed]
        if tasks:
            task = next((t for t in tasks if t.title == _OPEN_TASK), max(tasks, key=lambda t: t.step_count))
            controller.select_task(task.local_uid)
            await capture(f"{mode}-task-and-planner")
            controller.select_task(None)

    # Dialogs render in an overlay the Screenshot can't see, so show the sign-in dialog's
    # content inline next to the sign-in screen to check its layout.
    for mode in ("light", "dark"):
        theme.apply_theme(page, mode)
        dialog = device_code_dialog(
            _SAMPLE_FLOW, on_open_page=lambda: None, on_copy_code=lambda: None, on_cancel=lambda: None
        )
        app._show(
            ft.Row(
                [
                    build_sign_in_screen(on_sign_in=lambda: None),
                    ft.Container(theme.card(dialog.content, padding=24), padding=40, alignment=ft.Alignment.CENTER),
                ],
                expand=True,
            )
        )
        await capture(f"{mode}-sign-in")

    # AI planner settings for the local and a cloud provider, with a file-backed key store in
    # the sandbox rather than the system keyring.
    key_store = ApiKeyStore(fallback_path=_SANDBOX / "keys.json", use_keyring=False)
    for mode in ("light", "dark"):
        theme.apply_theme(page, mode)
        panels = []
        for provider_id in ("lmstudio", "anthropic"):
            dialog = build_ai_settings_dialog(
                page,
                AppSettings(ai_provider=provider_id),
                key_store,
                on_saved=lambda *a: None,
                launch_url=lambda url: None,
            )
            panels.append(ft.Container(theme.card(dialog.content, padding=24), padding=20))
        app._show(
            ft.Container(
                ft.Row(panels, vertical_alignment=ft.CrossAxisAlignment.START), bgcolor=theme.CONTENT_BG, expand=True
            )
        )
        await capture(f"{mode}-ai-settings")

    await page.window.close()


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    try:
        if _USE_DEMO_DATA:
            build_demo_db(os.environ["PLAN_CHAT_DB"])
        ft.run(main)
    finally:
        shutil.rmtree(_SANDBOX, ignore_errors=True)
