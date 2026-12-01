import json
import logging
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path

from plan_chat.config import SETTINGS_PATH
from plan_chat.llm.providers import DEFAULT_PROVIDER, PROVIDERS

logger = logging.getLogger(__name__)

THEME_MODES = ("system", "light", "dark")


@dataclass
class AppSettings:
    theme_mode: str = "system"
    active_account_id: str | None = None
    legacy_db_migrated: bool = False
    ai_provider: str = DEFAULT_PROVIDER
    ai_models: dict[str, str] = field(default_factory=dict)  # provider id -> chosen model
    lmstudio_url: str = ""  # empty: the default from config

    def ai_model(self, provider_id: str) -> str:
        return self.ai_models.get(provider_id) or PROVIDERS[provider_id].default_model


def load_settings(path: Path | None = None) -> AppSettings:
    path = path or SETTINGS_PATH
    try:
        raw = json.loads(path.read_text())
    except FileNotFoundError:
        return AppSettings()
    except (OSError, ValueError) as exc:
        logger.warning("Ignoring unreadable settings file %s: %s", path, exc)
        return AppSettings()

    settings = AppSettings()
    if raw.get("theme_mode") in THEME_MODES:
        settings.theme_mode = raw["theme_mode"]
    if isinstance(raw.get("active_account_id"), str):
        settings.active_account_id = raw["active_account_id"]
    settings.legacy_db_migrated = raw.get("legacy_db_migrated") is True
    if raw.get("ai_provider") in PROVIDERS:
        settings.ai_provider = raw["ai_provider"]
    if isinstance(raw.get("ai_models"), dict):
        settings.ai_models = {k: v for k, v in raw["ai_models"].items() if k in PROVIDERS and isinstance(v, str) and v}
    if isinstance(raw.get("lmstudio_url"), str):
        settings.lmstudio_url = raw["lmstudio_url"]
    return settings


def save_settings(settings: AppSettings, path: Path | None = None) -> None:
    path = path or SETTINGS_PATH
    # Write to a temp file and rename, so a crash mid-write can't leave a corrupt file.
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(asdict(settings), indent=2))
    os.replace(tmp, path)
