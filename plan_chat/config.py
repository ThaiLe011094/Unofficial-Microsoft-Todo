import os
from pathlib import Path

import platformdirs

APP_NAME = "plan-chat"

LM_STUDIO_BASE_URL = os.environ.get("LM_STUDIO_BASE_URL", "http://localhost:1234/v1")  # LM Studio's default
LM_STUDIO_MODEL = os.environ.get("LM_STUDIO_MODEL", "")  # empty = let LM Studio use the loaded model

# Microsoft Graph / Microsoft To Do.
#
# Default client_id is Microsoft's own public "Microsoft Graph Command Line Tools" app -
# the same one the official Microsoft Graph PowerShell SDK uses. It's a first-party,
# verified-publisher, multi-tenant app meant for exactly this "use Graph without
# registering your own app" case, so no Azure portal step is required. Override with your
# own GRAPH_CLIENT_ID env var if you ever do register one (or want to use a different
# public client, e.g. an unofficial To Do client's).
GRAPH_CLIENT_ID = os.environ.get("GRAPH_CLIENT_ID", "14d82eec-204b-4c2f-b7e8-296a70dab67e")
GRAPH_AUTHORITY = os.environ.get("GRAPH_AUTHORITY", "https://login.microsoftonline.com/common")
GRAPH_SCOPES = ["Tasks.ReadWrite"]

# Sign-in tokens, a local copy of each account's tasks, and settings live in the OS's
# standard per-user data folder (~/.local/share/plan-chat on Linux), never in the source
# folder, where they could be committed or shared by accident. PLAN_CHAT_DATA_DIR overrides it.
DATA_DIR_OVERRIDDEN = bool(os.environ.get("PLAN_CHAT_DATA_DIR"))
DATA_DIR = Path(os.environ.get("PLAN_CHAT_DATA_DIR") or platformdirs.user_data_dir(APP_NAME, appauthor=False))
DATA_DIR.mkdir(parents=True, exist_ok=True, mode=0o700)
LEGACY_DATA_DIR = Path(__file__).resolve().parent.parent / "data"  # where versions before 0.1.0 kept it

# Each signed-in account gets its own local copy under accounts/<id>/, so switching
# accounts can never mix one account's tasks (or unsynced edits) into another's.
ACCOUNTS_DIR = DATA_DIR / "accounts"
LEGACY_DB_PATH = DATA_DIR / "app.db"  # the single database used before multi-account support
LOCAL_DB_PATH = DATA_DIR / "local.db"  # used only when Microsoft sign-in isn't available at all
DB_OVERRIDE = os.environ.get("PLAN_CHAT_DB")  # testing: use this database regardless of account

SETTINGS_PATH = DATA_DIR / "settings.json"
TOKEN_CACHE_PATH = DATA_DIR / "msal_token_cache.bin"
AI_KEYS_FALLBACK_PATH = DATA_DIR / "ai_keys.json"  # only used when no system keyring is available
