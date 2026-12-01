import json

import httpx
import pytest

from plan_chat.actions.extractor import extract
from plan_chat.actions.models import ActionType
from plan_chat.actions.tool_schema import ACTION_TOOL_SCHEMA
from plan_chat.llm.client import AnthropicClient, LLMError, OpenAICompatibleClient, to_anthropic_messages
from plan_chat.llm.providers import PROVIDERS


def _mock(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _openai(provider_id: str, handler, model="some-model", key="sk-test") -> OpenAICompatibleClient:
    return OpenAICompatibleClient(PROVIDERS[provider_id], model, lambda: key, http_client=_mock(handler))


MESSAGES = [
    {"role": "system", "content": "You plan tasks."},
    {"role": "assistant", "content": "(left over from an older turn)"},
    {"role": "user", "content": "Hi"},
    {"role": "user", "content": "Break down my task"},
]


# -- OpenAI-compatible providers ----------------------------------------------------------


@pytest.mark.parametrize(
    "provider_id, url",
    [
        ("openai", "https://api.openai.com/v1/chat/completions"),
        ("gemini", "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"),
        ("xai", "https://api.x.ai/v1/chat/completions"),
        ("deepseek", "https://api.deepseek.com/chat/completions"),
    ],
)
def test_cloud_request_format(provider_id, url):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"], seen["auth"], seen["body"] = (
            str(request.url),
            request.headers.get("authorization"),
            json.loads(request.content),
        )
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "hello"}}]})

    reply = _openai(provider_id, handler).chat_message(MESSAGES, tools=ACTION_TOOL_SCHEMA)

    assert reply["content"] == "hello"
    assert seen["url"] == url
    assert seen["auth"] == "Bearer sk-test"
    assert seen["body"]["model"] == "some-model"
    assert seen["body"]["tools"] == ACTION_TOOL_SCHEMA
    assert "temperature" not in seen["body"]  # reasoning models reject non-default values


def test_lm_studio_sends_no_key_and_can_use_the_loaded_model():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["auth"], seen["body"] = request.headers.get("authorization"), json.loads(request.content)
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": "ok"}}]})

    client = OpenAICompatibleClient(
        PROVIDERS["lmstudio"], "", base_url="http://localhost:1235/v1/", http_client=_mock(handler)
    )
    client.chat(MESSAGES)
    assert seen["auth"] is None
    assert "model" not in seen["body"]


def test_missing_key_is_reported_without_sending_anything():
    def handler(request):  # pragma: no cover - must not be called
        raise AssertionError("request sent without a key")

    with pytest.raises(LLMError, match="Add your ChatGPT API key"):
        _openai("openai", handler, key=None).chat(MESSAGES)


@pytest.mark.parametrize(
    "status, expected",
    [
        (401, "rejected the API key"),
        (404, "doesn't recognize that model"),
        (429, "rate-limiting"),
        (503, "having trouble"),
    ],
)
def test_http_errors_become_friendly_messages(status, expected):
    client = _openai("xai", lambda r: httpx.Response(status, json={"error": {"message": "nope"}}))
    with pytest.raises(LLMError, match=expected):
        client.chat(MESSAGES)


def test_connection_errors_name_the_right_place():
    def refuse(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(LLMError, match="Can't reach LM Studio"):
        OpenAICompatibleClient(PROVIDERS["lmstudio"], "", http_client=_mock(refuse)).chat(MESSAGES)
    with pytest.raises(LLMError, match="Can't reach Gemini. Check your internet"):
        _openai("gemini", refuse).chat(MESSAGES)


def test_list_models_keeps_chat_models_only():
    data = {
        "data": [
            {"id": "gpt-5-mini"},
            {"id": "text-embedding-3-small"},
            {"id": "tts-1"},
            {"id": "models/gemini-2.5-flash"},
            {"id": "gpt-image-1"},
            {"id": "gpt-4o"},
        ]
    }
    client = _openai("openai", lambda r: httpx.Response(200, json=data))
    assert client.list_models() == ["gemini-2.5-flash", "gpt-4o", "gpt-5-mini"]


# -- Claude (Anthropic Messages API) ---------------------------------------------------------


def _anthropic(handler, key="sk-ant-test") -> AnthropicClient:
    return AnthropicClient(PROVIDERS["anthropic"], "claude-opus-5-5", lambda: key, http_client=_mock(handler))


def test_anthropic_request_format():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["request"], seen["body"] = request, json.loads(request.content)
        return httpx.Response(200, json={"content": [{"type": "text", "text": "Sure."}]})

    assert _anthropic(handler).chat_message(MESSAGES, tools=ACTION_TOOL_SCHEMA)["content"] == "Sure."

    request, body = seen["request"], seen["body"]
    assert str(request.url) == "https://api.anthropic.com/v1/messages"
    assert request.headers["x-api-key"] == "sk-ant-test"
    assert request.headers["anthropic-version"] == "2023-06-01"
    assert "authorization" not in request.headers
    assert body["system"] == "You plan tasks."
    assert body["max_tokens"] > 0
    # Starts with the user, and consecutive user turns are merged.
    assert body["messages"] == [{"role": "user", "content": "Hi\n\nBreak down my task"}]
    tool = body["tools"][0]
    assert tool["name"] == "propose_plan_actions" and tool["input_schema"]["type"] == "object"


def test_claude_tool_use_drives_the_same_action_pipeline():
    response = {
        "content": [
            {"type": "text", "text": "Adding those steps."},
            {
                "type": "tool_use",
                "id": "toolu_1",
                "name": "propose_plan_actions",
                "input": {
                    "actions": [
                        {
                            "type": "add_step",
                            "local_id": "abcd1234",
                            "title": "Draft outline",
                            "list_name": "",
                            "step_local_id": "",
                            "target_list_name": "",
                        }
                    ]
                },
            },
        ],
        "stop_reason": "tool_use",
    }
    message = _anthropic(lambda r: httpx.Response(200, json=response)).chat_message(MESSAGES, tools=ACTION_TOOL_SCHEMA)

    [action], display = extract(message)
    assert action.type == ActionType.ADD_STEP
    assert (action.local_id, action.title) == ("abcd1234", "Draft outline")
    assert display == "Adding those steps."


def test_anthropic_list_models():
    client = _anthropic(
        lambda r: httpx.Response(200, json={"data": [{"id": "claude-opus-5-5"}, {"id": "claude-haiku-5-5"}]})
    )
    assert client.list_models() == ["claude-haiku-5-5", "claude-opus-5-5"]


def test_anthropic_overloaded_is_friendly():
    with pytest.raises(LLMError, match="having trouble"):
        _anthropic(lambda r: httpx.Response(529, json={"type": "error", "error": {"type": "overloaded_error"}})).chat(
            MESSAGES
        )


def test_to_anthropic_messages_skips_empty_and_unknown_roles():
    system, turns = to_anthropic_messages(
        [
            {"role": "system", "content": "s"},
            {"role": "user", "content": ""},
            {"role": "tool", "content": "x"},
            {"role": "user", "content": "hi"},
        ]
    )
    assert (system, turns) == ("s", [{"role": "user", "content": "hi"}])
