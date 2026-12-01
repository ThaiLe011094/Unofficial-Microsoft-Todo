import pytest

import plan_chat.account_manager as account_manager_module
import plan_chat.settings as settings_module
import plan_chat.storage.accounts as accounts_module
from plan_chat.account_manager import resolve_active_account
from plan_chat.settings import AppSettings, load_settings, save_settings
from plan_chat.storage.accounts import account_data_dir, account_db_path, adopt_legacy_db, remove_account_data


@pytest.fixture(autouse=True)
def isolated_data_dir(tmp_path, monkeypatch):
    """Point every data path at a temp dir so tests can never touch the real data/."""
    monkeypatch.setattr(settings_module, "SETTINGS_PATH", tmp_path / "settings.json")
    monkeypatch.setattr(accounts_module, "ACCOUNTS_DIR", tmp_path / "accounts")
    monkeypatch.setattr(accounts_module, "LEGACY_DB_PATH", tmp_path / "app.db")
    monkeypatch.setattr(accounts_module, "DB_OVERRIDE", None)
    monkeypatch.setattr(account_manager_module, "DB_OVERRIDE", None)
    return tmp_path


class FakeAuthenticator:
    def __init__(self, *account_ids: str):
        self._accounts = [{"home_account_id": a, "username": f"{a}@example.com"} for a in account_ids]

    def accounts(self) -> list[dict]:
        return list(self._accounts)

    def find_account(self, account_id: str) -> dict | None:
        return next((a for a in self._accounts if a["home_account_id"] == account_id), None)


# -- Settings ------------------------------------------------------------------------


def test_settings_round_trip_and_defaults(isolated_data_dir):
    assert load_settings() == AppSettings(theme_mode="system", active_account_id=None)
    save_settings(AppSettings(theme_mode="dark", active_account_id="a.b"))
    assert load_settings() == AppSettings(theme_mode="dark", active_account_id="a.b")
    assert not (isolated_data_dir / "settings.tmp").exists()  # written atomically


def test_unreadable_or_invalid_settings_fall_back_to_defaults(isolated_data_dir):
    path = isolated_data_dir / "settings.json"
    path.write_text("{not json")
    assert load_settings() == AppSettings()
    path.write_text('{"theme_mode": "neon"}')
    assert load_settings().theme_mode == "system"


# -- Per-account storage ----------------------------------------------------------------


def test_each_account_gets_its_own_database(isolated_data_dir):
    first, second = account_db_path("oid-1.tid-1"), account_db_path("oid-2.tid-1")
    assert first != second
    assert first.parent.is_dir() and first.parent.parent == isolated_data_dir / "accounts"


def test_account_folder_names_are_filesystem_safe():
    assert account_data_dir("../../etc/passwd").name == ".._.._etc_passwd"
    assert "/" not in account_data_dir("a/b").name


def test_legacy_database_is_moved_once_and_never_overwritten(isolated_data_dir):
    legacy = isolated_data_dir / "app.db"
    legacy.write_text("old data")

    adopt_legacy_db("acct.1")
    target = account_data_dir("acct.1") / "app.db"
    assert target.read_text() == "old data" and not legacy.exists()

    legacy.write_text("something else")
    adopt_legacy_db("acct.1")
    assert target.read_text() == "old data"  # existing account data is kept


def test_remove_account_data(isolated_data_dir):
    account_db_path("acct.1").write_text("data")
    remove_account_data("acct.1")
    assert not account_data_dir("acct.1").exists()


# -- Choosing the active account ---------------------------------------------------------


def test_saved_active_account_is_kept_if_still_signed_in():
    settings = AppSettings(active_account_id="b")
    assert resolve_active_account(settings, FakeAuthenticator("a", "b")) == "b"


def test_falls_back_to_first_signed_in_account_and_saves_it():
    settings = AppSettings(active_account_id="gone")
    assert resolve_active_account(settings, FakeAuthenticator("a", "b")) == "a"
    assert load_settings().active_account_id == "a"


def test_no_signed_in_account():
    assert resolve_active_account(AppSettings(), FakeAuthenticator()) is None


def test_upgrade_moves_the_old_database_to_the_signed_in_account(isolated_data_dir):
    (isolated_data_dir / "app.db").write_text("old data")
    assert resolve_active_account(AppSettings(), FakeAuthenticator("a")) == "a"
    assert (account_data_dir("a") / "app.db").read_text() == "old data"
    assert load_settings().legacy_db_migrated


def test_upgrade_moves_the_old_database_even_if_an_active_account_was_saved(isolated_data_dir):
    """The real-world case: the active account got saved before the old database moved."""
    (isolated_data_dir / "app.db").write_text("old data")
    resolve_active_account(AppSettings(active_account_id="a"), FakeAuthenticator("a"))
    assert (account_data_dir("a") / "app.db").read_text() == "old data"


def test_old_database_goes_to_the_account_the_old_version_used(isolated_data_dir):
    (isolated_data_dir / "app.db").write_text("old data")
    resolve_active_account(AppSettings(active_account_id="b"), FakeAuthenticator("a", "b"))
    assert (account_data_dir("a") / "app.db").read_text() == "old data"


def test_migration_happens_only_once(isolated_data_dir):
    (isolated_data_dir / "app.db").write_text("old data")
    resolve_active_account(AppSettings(legacy_db_migrated=True), FakeAuthenticator("b"))
    assert not (account_data_dir("b") / "app.db").exists()


def test_migration_waits_while_a_test_database_is_in_use(isolated_data_dir, monkeypatch):
    monkeypatch.setattr(account_manager_module, "DB_OVERRIDE", "/tmp/some-copy.db")
    (isolated_data_dir / "app.db").write_text("old data")
    settings = AppSettings()
    resolve_active_account(settings, FakeAuthenticator("a"))
    assert (isolated_data_dir / "app.db").exists()
    assert not settings.legacy_db_migrated  # so the real run still migrates
