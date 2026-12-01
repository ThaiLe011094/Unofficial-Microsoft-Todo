import logging

from plan_chat.config import DB_OVERRIDE
from plan_chat.graph.auth import GraphAuthenticator
from plan_chat.settings import AppSettings, save_settings
from plan_chat.storage.accounts import adopt_legacy_db

logger = logging.getLogger(__name__)


def migrate_legacy_database(settings: AppSettings, authenticator: GraphAuthenticator) -> None:
    """One-time move of the single-account version's database into its owner's folder.
    That version always used the first cached account, so that account owns the data."""
    if settings.legacy_db_migrated or DB_OVERRIDE:
        return  # done already, or a test database is in use - leave the real one alone
    accounts = authenticator.accounts()
    if accounts:
        adopt_legacy_db(accounts[0]["home_account_id"])
    else:
        logger.warning("No signed-in account to give the existing local database to; leaving it in place.")
    settings.legacy_db_migrated = True
    save_settings(settings)


def resolve_active_account(settings: AppSettings, authenticator: GraphAuthenticator) -> str | None:
    """The account to open: the saved one if it's still signed in, otherwise the first
    signed-in account. Persists the choice."""
    migrate_legacy_database(settings, authenticator)
    if settings.active_account_id and authenticator.find_account(settings.active_account_id):
        return settings.active_account_id

    accounts = authenticator.accounts()
    if not accounts:
        return None
    account_id = accounts[0]["home_account_id"]
    set_active_account(settings, account_id)
    return account_id


def set_active_account(settings: AppSettings, account_id: str | None) -> None:
    settings.active_account_id = account_id
    save_settings(settings)
