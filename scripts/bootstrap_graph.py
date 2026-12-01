"""Sign in from the terminal (if needed) and pull the active account's lists and tasks.

Usage (from the project root):
    uv run python -m scripts.bootstrap_graph

If no account is signed in yet, prints a code and a URL: open the URL in any browser, enter
the code and sign in. Running it again reuses the cached sign-in.
"""

from plan_chat.account_manager import resolve_active_account, set_active_account
from plan_chat.config import DATA_DIR_OVERRIDDEN
from plan_chat.graph.auth import GraphAuthenticator
from plan_chat.graph.client import GraphClient
from plan_chat.graph.sync_service import GraphSyncService
from plan_chat.plan.store import PlanStore
from plan_chat.settings import load_settings
from plan_chat.storage.accounts import account_db_path
from plan_chat.storage.data_dir import move_legacy_data
from plan_chat.storage.db import get_connection


def main() -> None:
    if not DATA_DIR_OVERRIDDEN:
        move_legacy_data()
    settings = load_settings()
    auth = GraphAuthenticator()
    account_id = resolve_active_account(settings, auth)
    if account_id is None:
        flow = auth.start_sign_in()
        print(f"\nTo sign in, go to {flow['verification_uri']} and enter this code: {flow['user_code']}\n")
        print("Waiting for you to complete sign-in...")
        account_id = auth.finish_sign_in(flow)
        set_active_account(settings, account_id)
    print(f"Signed in as {auth.account_label(account_id)[1]}.")

    plan_store = PlanStore(get_connection(account_db_path(account_id)))
    GraphSyncService(GraphClient(auth.for_account(account_id)), plan_store).pull_all()

    for plan_list in plan_store.all_lists():
        tasks = plan_store.all_tasks_for_list(plan_list.id)
        print(f"{plan_list.name}: {len(tasks)} tasks")


if __name__ == "__main__":
    main()
