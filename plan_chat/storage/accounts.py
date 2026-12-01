import logging
import re
import shutil
from pathlib import Path

from plan_chat.config import ACCOUNTS_DIR, DB_OVERRIDE, LEGACY_DB_PATH

logger = logging.getLogger(__name__)


def account_data_dir(account_id: str) -> Path:
    # MSAL account ids look like "<object id>.<tenant id>"; keep the name filesystem-safe.
    return ACCOUNTS_DIR / re.sub(r"[^A-Za-z0-9.-]", "_", account_id)


def account_db_path(account_id: str) -> Path:
    if DB_OVERRIDE:
        return Path(DB_OVERRIDE)
    directory = account_data_dir(account_id)
    directory.mkdir(parents=True, exist_ok=True)
    return directory / "app.db"


def adopt_legacy_db(account_id: str) -> None:
    """Move the pre-multi-account database into this account's folder (once), so its
    synced tasks, unsynced edits and chat history carry over."""
    target = account_data_dir(account_id) / "app.db"
    if DB_OVERRIDE or not LEGACY_DB_PATH.exists() or target.exists():
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    LEGACY_DB_PATH.rename(target)
    logger.info("Moved %s to %s", LEGACY_DB_PATH, target)


def remove_account_data(account_id: str) -> None:
    directory = account_data_dir(account_id)
    if directory.is_dir() and directory.parent == ACCOUNTS_DIR:
        shutil.rmtree(directory)
