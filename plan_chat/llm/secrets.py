import json
import logging
import os
from pathlib import Path

import keyring
from keyring.backends import fail
from keyring.errors import KeyringError, PasswordDeleteError

from plan_chat.config import AI_KEYS_FALLBACK_PATH
from plan_chat.llm.providers import Provider

logger = logging.getLogger(__name__)

_SERVICE = "plan-chat-ai"


class ApiKeyStore:
    """Cloud AI API keys, kept in the system keyring (GNOME Keyring / Secret Service), so
    they're encrypted with the login session and never written to settings. When no keyring
    is available, a file readable only by this user is used instead. The usual environment
    variables (e.g. ANTHROPIC_API_KEY) are honored when no key has been saved."""

    def __init__(self, fallback_path: Path | None = None, use_keyring: bool | None = None):
        self.fallback_path = fallback_path or AI_KEYS_FALLBACK_PATH
        self.use_keyring = _keyring_available() if use_keyring is None else use_keyring

    @property
    def location(self) -> str:
        return "your system keyring" if self.use_keyring else "a private file on this computer"

    def saved_key(self, provider: Provider) -> str | None:
        if self.use_keyring:
            return keyring.get_password(_SERVICE, provider.id)
        return self._read_file().get(provider.id)

    def env_key(self, provider: Provider) -> tuple[str, str] | None:
        """(variable name, key) of the first environment variable that's set."""
        for name in provider.env_vars:
            if os.environ.get(name):
                return name, os.environ[name]
        return None

    def get(self, provider: Provider) -> str | None:
        saved = self.saved_key(provider)
        if saved:
            return saved
        env = self.env_key(provider)
        return env[1] if env else None

    def save(self, provider: Provider, key: str) -> None:
        if self.use_keyring:
            keyring.set_password(_SERVICE, provider.id, key)
        else:
            keys = self._read_file()
            keys[provider.id] = key
            self._write_file(keys)

    def delete(self, provider: Provider) -> None:
        if self.use_keyring:
            try:
                keyring.delete_password(_SERVICE, provider.id)
            except PasswordDeleteError:
                pass  # nothing saved
        else:
            keys = self._read_file()
            if keys.pop(provider.id, None) is not None:
                self._write_file(keys)

    def _read_file(self) -> dict[str, str]:
        try:
            data = json.loads(self.fallback_path.read_text())
        except (FileNotFoundError, ValueError):
            return {}
        return {k: v for k, v in data.items() if isinstance(v, str)}

    def _write_file(self, keys: dict[str, str]) -> None:
        tmp = self.fallback_path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump(keys, f)
        os.replace(tmp, self.fallback_path)


def _keyring_available() -> bool:
    try:
        return not isinstance(keyring.get_keyring(), fail.Keyring)
    except KeyringError as exc:
        logger.warning("System keyring unavailable: %s", exc)
        return False
