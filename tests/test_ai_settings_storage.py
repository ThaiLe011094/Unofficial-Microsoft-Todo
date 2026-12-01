import os
import stat

import keyring
import pytest
from keyring.backend import KeyringBackend
from keyring.errors import PasswordDeleteError

import plan_chat.settings as settings_module
from plan_chat.llm.providers import PROVIDERS
from plan_chat.llm.secrets import ApiKeyStore
from plan_chat.settings import AppSettings, load_settings, save_settings

CLAUDE = PROVIDERS["anthropic"]


class MemoryKeyring(KeyringBackend):
    priority = 1

    def __init__(self):
        super().__init__()
        self.passwords: dict[tuple[str, str], str] = {}

    def get_password(self, service, username):
        return self.passwords.get((service, username))

    def set_password(self, service, username, password):
        self.passwords[(service, username)] = password

    def delete_password(self, service, username):
        if (service, username) not in self.passwords:
            raise PasswordDeleteError(username)
        del self.passwords[(service, username)]


@pytest.fixture
def memory_keyring():
    """Never touch the real system keyring from tests."""
    previous = keyring.get_keyring()
    backend = MemoryKeyring()
    keyring.set_keyring(backend)
    yield backend
    keyring.set_keyring(previous)


@pytest.fixture(autouse=True)
def no_ai_env_keys(monkeypatch):
    for provider in PROVIDERS.values():
        for name in provider.env_vars:
            monkeypatch.delenv(name, raising=False)


def test_keys_go_to_the_keyring(memory_keyring, tmp_path):
    store = ApiKeyStore(fallback_path=tmp_path / "keys.json", use_keyring=True)
    store.save(CLAUDE, "sk-ant-secret")
    assert store.get(CLAUDE) == "sk-ant-secret"
    assert list(memory_keyring.passwords.values()) == ["sk-ant-secret"]
    assert not (tmp_path / "keys.json").exists()  # never written to disk in plain text
    store.delete(CLAUDE)
    store.delete(CLAUDE)  # deleting twice is fine
    assert store.get(CLAUDE) is None


def test_file_fallback_is_private(tmp_path):
    store = ApiKeyStore(fallback_path=tmp_path / "keys.json", use_keyring=False)
    store.save(CLAUDE, "sk-ant-secret")
    assert store.get(CLAUDE) == "sk-ant-secret"
    assert stat.S_IMODE(os.stat(tmp_path / "keys.json").st_mode) == 0o600
    store.delete(CLAUDE)
    assert store.get(CLAUDE) is None


def test_environment_variable_is_used_when_nothing_is_saved(memory_keyring, tmp_path, monkeypatch):
    store = ApiKeyStore(fallback_path=tmp_path / "keys.json", use_keyring=True)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-from-env")
    assert store.env_key(CLAUDE) == ("ANTHROPIC_API_KEY", "sk-from-env")
    assert store.get(CLAUDE) == "sk-from-env"
    store.save(CLAUDE, "sk-saved")
    assert store.get(CLAUDE) == "sk-saved"  # a saved key wins


def test_ai_settings_round_trip(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_module, "SETTINGS_PATH", tmp_path / "settings.json")
    settings = AppSettings(
        ai_provider="anthropic", ai_models={"anthropic": "claude-haiku-5-5"}, lmstudio_url="http://box:1234/v1"
    )
    save_settings(settings)
    loaded = load_settings()
    assert loaded.ai_provider == "anthropic"
    assert loaded.ai_model("anthropic") == "claude-haiku-5-5"
    assert loaded.ai_model("openai") == PROVIDERS["openai"].default_model
    assert loaded.lmstudio_url == "http://box:1234/v1"
    assert "sk-" not in (tmp_path / "settings.json").read_text()


def test_unknown_provider_in_settings_falls_back_to_lm_studio(tmp_path, monkeypatch):
    monkeypatch.setattr(settings_module, "SETTINGS_PATH", tmp_path / "settings.json")
    (tmp_path / "settings.json").write_text('{"ai_provider": "skynet", "ai_models": {"skynet": "x", "openai": 5}}')
    loaded = load_settings()
    assert loaded.ai_provider == "lmstudio"
    assert loaded.ai_models == {}
