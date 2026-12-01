import flet as ft

from plan_chat.account_manager import resolve_active_account
from plan_chat.config import DATA_DIR_OVERRIDDEN
from plan_chat.graph.auth import GraphAuthenticator, GraphAuthError
from plan_chat.graph.client import GraphError
from plan_chat.settings import load_settings
from plan_chat.storage.data_dir import move_legacy_data
from plan_chat.ui.app_shell import main as app_main


def report_sign_in_status() -> None:
    """Check the Microsoft sign-in before the window opens. Never prompts here - signing in
    (or in again) happens in the app window, which also works when launched without a
    terminal."""
    try:
        authenticator = GraphAuthenticator()
    except GraphAuthError as exc:
        print(f"Microsoft To Do sign-in unavailable: {exc}")
        return

    account_id = resolve_active_account(load_settings(), authenticator)
    if account_id is None:
        print("Not signed in yet - sign in from the app window.")
        return
    try:
        signed_in = authenticator.silent_token(account_id) is not None
    except GraphError as exc:
        print(f"Couldn't check your Microsoft sign-in right now ({exc}); the app will keep trying.")
        return
    _, username = authenticator.account_label(account_id)
    if signed_in:
        print(f"Signed in to Microsoft To Do as {username}.")
    else:
        print(f"Your Microsoft sign-in for {username} has expired - sign in again from the app window.")


def run() -> None:
    """Start Plan Chat - what the `plan-chat` command runs."""
    if not DATA_DIR_OVERRIDDEN:  # never move anything into a folder chosen by hand
        move_legacy_data()
    report_sign_in_status()
    ft.run(app_main)


if __name__ == "__main__":
    run()
