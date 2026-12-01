import json

from plan_chat.actions.extractor import extract
from plan_chat.actions.models import ActionType
from plan_chat.actions.tool_schema import ACTION_FUNCTION_NAME


def _tool_call_message(actions: list[dict]) -> dict:
    return {
        "role": "assistant",
        "content": "",
        "tool_calls": [
            {
                "type": "function",
                "function": {
                    "name": ACTION_FUNCTION_NAME,
                    "arguments": json.dumps({"actions": actions}),
                },
            }
        ],
    }


def test_tier_a_native_tool_call():
    message = _tool_call_message([{"type": "create_task", "list_name": "Work", "title": "Buy milk"}])
    actions, content = extract(message)
    assert len(actions) == 1
    assert actions[0].type == ActionType.CREATE_TASK
    assert actions[0].title == "Buy milk"
    assert content == ""


def test_tier_b_actions_fence():
    message = {
        "content": 'Sure thing.\n```actions\n[{"type": "create_task", "list_name": "Work", "title": "Buy milk"}]\n```'
    }
    actions, content = extract(message)
    assert len(actions) == 1
    assert actions[0].title == "Buy milk"
    assert content == "Sure thing."


def test_tier_b_accepts_json_fence_label():
    """Weak local models often label the fence ```json instead of ```actions."""
    message = {
        "content": 'Got it.\n```json\n[{"type": "create_task", "list_name": "Work", "title": "Finish report"}]\n```'
    }
    actions, content = extract(message)
    assert len(actions) == 1
    assert actions[0].title == "Finish report"
    assert content == "Got it."


def test_tier_c_repair_on_malformed_json():
    message = {"content": "```actions\n[{type: create_task, title: Buy milk}]\n```"}

    def fake_repair(_raw: str) -> str:
        return json.dumps([{"type": "create_task", "list_name": "Work", "title": "Buy milk"}])

    actions, content = extract(message, repair_fn=fake_repair)
    assert len(actions) == 1
    assert actions[0].title == "Buy milk"


def test_tier_d_pure_conversation_no_block():
    message = {"content": "Calculus is hard because it's abstract."}
    actions, content = extract(message)
    assert actions == []
    assert content == "Calculus is hard because it's abstract."


def test_unrelated_code_block_is_not_treated_as_actions():
    message = {"content": "Here's an example:\n```python\nprint('hello')\n```"}
    actions, content = extract(message)
    assert actions == []
    assert "print('hello')" in content


def test_unknown_action_type_is_dropped():
    message = {"content": '```actions\n[{"type": "nuke_everything", "title": "x"}]\n```'}
    actions, content = extract(message)
    assert actions == []


def test_step_fields_are_parsed():
    message = _tool_call_message(
        [{"type": "add_step", "local_id": "abcd1234", "title": "Book flight", "step_local_id": "", "importance": ""}]
    )
    [action], _ = extract(message)
    assert action.type == ActionType.ADD_STEP
    assert (action.local_id, action.title, action.step_local_id) == ("abcd1234", "Book flight", "")
