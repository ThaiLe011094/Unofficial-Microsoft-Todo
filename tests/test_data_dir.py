import errno
import os
import stat
from pathlib import Path

import pytest

from plan_chat.storage.data_dir import move_legacy_data


@pytest.fixture
def legacy(tmp_path):
    """The folder older versions used, inside the source tree."""
    folder = tmp_path / "repo" / "data"
    (folder / "accounts" / "acct-1").mkdir(parents=True)
    (folder / "accounts" / "acct-1" / "app.db").write_text("tasks")
    (folder / "settings.json").write_text("{}")
    token_cache = folder / "msal_token_cache.bin"
    token_cache.write_text("tokens")
    token_cache.chmod(0o600)
    return folder


def contents(folder: Path) -> dict[str, str]:
    return {str(p.relative_to(folder)): p.read_text() for p in sorted(folder.rglob("*")) if p.is_file()}


def test_moves_everything_to_the_new_folder(legacy, tmp_path):
    target = tmp_path / "home" / ".local" / "share" / "plan-chat"
    before = contents(legacy)

    assert move_legacy_data(legacy, target)

    assert contents(target) == before
    assert not legacy.exists()


def test_moves_into_the_empty_folder_created_at_startup(legacy, tmp_path):
    target = tmp_path / "plan-chat"
    target.mkdir()
    assert move_legacy_data(legacy, target)
    assert (target / "accounts" / "acct-1" / "app.db").read_text() == "tasks"


@pytest.mark.skipif(os.name != "posix", reason="POSIX permissions")
def test_the_moved_folder_and_token_cache_stay_private(legacy, tmp_path):
    target = tmp_path / "plan-chat"
    move_legacy_data(legacy, target)
    assert stat.S_IMODE(target.stat().st_mode) == 0o700
    assert stat.S_IMODE((target / "msal_token_cache.bin").stat().st_mode) == 0o600


def test_never_overwrites_a_folder_that_already_has_data(legacy, tmp_path):
    target = tmp_path / "plan-chat"
    target.mkdir()
    (target / "settings.json").write_text('{"theme_mode": "dark"}')

    assert not move_legacy_data(legacy, target)

    assert (target / "settings.json").read_text() == '{"theme_mode": "dark"}'
    assert (legacy / "settings.json").read_text() == "{}"  # left where it was


def test_nothing_to_move(tmp_path):
    assert not move_legacy_data(tmp_path / "missing", tmp_path / "plan-chat")
    empty = tmp_path / "empty"
    empty.mkdir()
    assert not move_legacy_data(empty, tmp_path / "plan-chat")
    assert empty.exists()


def test_the_same_folder_is_left_alone(legacy):
    assert not move_legacy_data(legacy, legacy)
    assert (legacy / "settings.json").exists()


def test_on_another_disk_it_copies_and_keeps_the_original(legacy, tmp_path, monkeypatch):
    def cross_device(self, target):
        raise OSError(errno.EXDEV, "Invalid cross-device link")

    monkeypatch.setattr(Path, "rename", cross_device)
    target = tmp_path / "plan-chat"
    before = contents(legacy)

    assert move_legacy_data(legacy, target)

    assert contents(target) == before
    assert contents(legacy) == before  # nothing deleted
