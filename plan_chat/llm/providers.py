from dataclasses import dataclass

from plan_chat.config import LM_STUDIO_BASE_URL


@dataclass(frozen=True)
class Provider:
    id: str
    name: str
    short_name: str
    base_url: str
    default_model: str
    api: str  # "openai" (OpenAI-compatible chat completions) or "anthropic" (Messages API)
    env_vars: tuple[str, ...] = ()
    key_url: str = ""

    @property
    def is_local(self) -> bool:
        return self.id == "lmstudio"

    @property
    def needs_api_key(self) -> bool:
        return not self.is_local


PROVIDERS: dict[str, Provider] = {
    p.id: p
    for p in (
        Provider("lmstudio", "LM Studio (on this computer)", "LM Studio", LM_STUDIO_BASE_URL, "", "openai"),
        Provider(
            "anthropic",
            "Claude (Anthropic)",
            "Claude",
            "https://api.anthropic.com/v1",
            "claude-opus-5-5",
            "anthropic",
            ("ANTHROPIC_API_KEY",),
            "https://console.anthropic.com/settings/keys",
        ),
        Provider(
            "openai",
            "ChatGPT (OpenAI)",
            "ChatGPT",
            "https://api.openai.com/v1",
            "gpt-5-mini",
            "openai",
            ("OPENAI_API_KEY",),
            "https://platform.openai.com/api-keys",
        ),
        Provider(
            "gemini",
            "Gemini (Google)",
            "Gemini",
            "https://generativelanguage.googleapis.com/v1beta/openai",
            "gemini-2.5-flash",
            "openai",
            ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
            "https://aistudio.google.com/apikey",
        ),
        Provider(
            "xai",
            "Grok (xAI)",
            "Grok",
            "https://api.x.ai/v1",
            "grok-4",
            "openai",
            ("XAI_API_KEY",),
            "https://console.x.ai",
        ),
        Provider(
            "deepseek",
            "DeepSeek",
            "DeepSeek",
            "https://api.deepseek.com",
            "deepseek-chat",
            "openai",
            ("DEEPSEEK_API_KEY",),
            "https://platform.deepseek.com/api_keys",
        ),
    )
}

DEFAULT_PROVIDER = "lmstudio"


def get_provider(provider_id: str) -> Provider:
    return PROVIDERS.get(provider_id, PROVIDERS[DEFAULT_PROVIDER])
