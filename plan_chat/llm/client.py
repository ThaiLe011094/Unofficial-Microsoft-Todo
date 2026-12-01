import json
from collections.abc import Callable
from typing import Protocol

import httpx

from plan_chat.llm.providers import Provider

_TIMEOUT_SECONDS = 180.0
_NON_CHAT_MODEL_HINTS = (
    "embed",
    "tts",
    "whisper",
    "dall-e",
    "moderation",
    "image",
    "imagen",
    "audio",
    "realtime",
    "transcribe",
)

ApiKeyGetter = Callable[[], str | None]


class LLMError(Exception):
    """The AI provider couldn't be reached or didn't give a usable answer."""


class LLMClient(Protocol):
    provider: Provider
    model: str

    def chat_message(self, messages: list[dict], tools: list[dict] | None = None) -> dict: ...
    def chat(self, messages: list[dict]) -> str: ...
    def list_models(self) -> list[str]: ...
    def close(self) -> None: ...


def _error_detail(response: httpx.Response) -> str:
    try:
        error = response.json().get("error")
    except ValueError:
        return response.text[:300]
    if isinstance(error, dict):
        return str(error.get("message") or error)[:300]
    return str(error or response.text)[:300]


def _http_error(provider: Provider, response: httpx.Response) -> LLMError:
    status, name = response.status_code, provider.short_name
    if status in (401, 403):
        return LLMError(f"{name} rejected the API key. Check it in AI planner settings.")
    if status == 404:
        return LLMError(
            f"{name} doesn't recognize that model ({_error_detail(response)}). Pick another in AI planner settings."
        )
    if status == 429:
        return LLMError(f"{name} is rate-limiting requests, or your quota is used up. Try again shortly.")
    if status >= 500:
        return LLMError(f"{name} is having trouble right now ({status}). Try again shortly.")
    return LLMError(f"{name} returned an error ({status}): {_error_detail(response)}")


def _usable_models(ids: list[str]) -> list[str]:
    cleaned = (i.removeprefix("models/") for i in ids)
    return sorted({i for i in cleaned if i and not any(hint in i.lower() for hint in _NON_CHAT_MODEL_HINTS)})


class _HttpClient:
    """Shared request/error handling for every provider."""

    def __init__(
        self,
        provider: Provider,
        model: str,
        api_key: ApiKeyGetter,
        base_url: str | None,
        http_client: httpx.Client | None,
    ):
        self.provider = provider
        self.model = model
        self.base_url = (base_url or provider.base_url).rstrip("/")
        self._api_key = api_key
        self._http = http_client or httpx.Client(timeout=_TIMEOUT_SECONDS)

    def close(self) -> None:
        self._http.close()

    def _auth_headers(self, key: str) -> dict:
        return {"Authorization": f"Bearer {key}"}

    def _send(self, method: str, path: str, payload: dict | None = None) -> dict:
        headers = {}
        if self.provider.needs_api_key:
            key = self._api_key()
            if not key:
                raise LLMError(f"Add your {self.provider.short_name} API key in AI planner settings first.")
            headers = self._auth_headers(key)

        try:
            response = self._http.request(method, f"{self.base_url}{path}", json=payload, headers=headers)
        except httpx.ConnectError as exc:
            if self.provider.is_local:
                raise LLMError(
                    f"Can't reach LM Studio at {self.base_url}. Make sure its local server is running."
                ) from exc
            raise LLMError(f"Can't reach {self.provider.short_name}. Check your internet connection.") from exc
        except httpx.TimeoutException as exc:
            raise LLMError(f"{self.provider.short_name} took too long to answer. Try again.") from exc
        except httpx.TransportError as exc:
            raise LLMError(f"Lost the connection to {self.provider.short_name}: {exc}") from exc

        if response.is_error:
            raise _http_error(self.provider, response)
        try:
            return response.json()
        except ValueError as exc:
            raise LLMError(f"{self.provider.short_name} sent a response that isn't JSON.") from exc

    def chat(self, messages: list[dict]) -> str:
        """Convenience wrapper returning just the reply text (no tool-calling)."""
        return self.chat_message(messages).get("content") or ""


class OpenAICompatibleClient(_HttpClient):
    """LM Studio, ChatGPT, Gemini, Grok and DeepSeek all speak the OpenAI chat-completions API."""

    def __init__(
        self,
        provider: Provider,
        model: str,
        api_key: ApiKeyGetter = lambda: None,
        base_url: str | None = None,
        http_client: httpx.Client | None = None,
    ):
        super().__init__(provider, model, api_key, base_url, http_client)

    def chat_message(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        payload: dict = {"messages": messages}
        if self.model:
            payload["model"] = self.model  # empty means "whatever model LM Studio has loaded"
        if tools:
            payload["tools"] = tools
        data = self._send("POST", "/chat/completions", payload)
        try:
            return data["choices"][0]["message"]
        except (KeyError, IndexError, TypeError) as exc:
            raise LLMError(f"Unexpected response from {self.provider.short_name}.") from exc

    def list_models(self) -> list[str]:
        return _usable_models([m.get("id", "") for m in self._send("GET", "/models").get("data", [])])


class AnthropicClient(_HttpClient):
    """Claude via Anthropic's native Messages API, translated to and from the OpenAI-style
    messages and tool calls the rest of the app uses."""

    API_VERSION = "2023-06-01"
    MAX_TOKENS = 4096

    def __init__(self, provider: Provider, model: str, api_key: ApiKeyGetter, http_client: httpx.Client | None = None):
        super().__init__(provider, model, api_key, None, http_client)

    def _auth_headers(self, key: str) -> dict:
        return {"x-api-key": key, "anthropic-version": self.API_VERSION}

    def chat_message(self, messages: list[dict], tools: list[dict] | None = None) -> dict:
        system, turns = to_anthropic_messages(messages)
        payload: dict = {"model": self.model, "max_tokens": self.MAX_TOKENS, "messages": turns}
        if system:
            payload["system"] = system
        if tools:
            payload["tools"] = [to_anthropic_tool(t) for t in tools]
        return from_anthropic_response(self._send("POST", "/messages", payload))

    def list_models(self) -> list[str]:
        return _usable_models([m.get("id", "") for m in self._send("GET", "/models?limit=100").get("data", [])])


def to_anthropic_messages(messages: list[dict]) -> tuple[str, list[dict]]:
    system = "\n\n".join(m["content"] for m in messages if m.get("role") == "system" and m.get("content"))
    turns: list[dict] = []
    for message in messages:
        role, content = message.get("role"), message.get("content")
        if role not in ("user", "assistant") or not content:
            continue
        if not turns and role == "assistant":
            continue  # the conversation sent to Claude has to start with the user
        if turns and turns[-1]["role"] == role:
            turns[-1]["content"] += f"\n\n{content}"
        else:
            turns.append({"role": role, "content": content})
    return system, turns


def to_anthropic_tool(tool: dict) -> dict:
    function = tool["function"]
    return {
        "name": function["name"],
        "description": function.get("description", ""),
        "input_schema": function["parameters"],
    }


def from_anthropic_response(data: dict) -> dict:
    blocks = data.get("content") or []
    text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
    tool_calls = [
        {
            "type": "function",
            "id": b.get("id"),
            "function": {"name": b.get("name"), "arguments": json.dumps(b.get("input") or {})},
        }
        for b in blocks
        if b.get("type") == "tool_use"
    ]
    return {"role": "assistant", "content": text, "tool_calls": tool_calls or None}


def create_client(provider: Provider, model: str, api_key: ApiKeyGetter, base_url: str | None = None) -> LLMClient:
    if provider.api == "anthropic":
        return AnthropicClient(provider, model, api_key)
    return OpenAICompatibleClient(provider, model, api_key, base_url)
