import json
import logging
import re
from collections.abc import Callable

from plan_chat.actions.models import ActionType, ProposedAction
from plan_chat.actions.tool_schema import ACTION_FUNCTION_NAME

logger = logging.getLogger(__name__)

_FENCED_BLOCK_RE = re.compile(r"```(\w*)\n?(.*?)```", re.DOTALL)


def _dict_to_action(item: dict) -> ProposedAction | None:
    raw_type = item.get("type")
    try:
        action_type = ActionType(raw_type)
    except ValueError:
        logger.warning("Dropping action with unknown type: %r", raw_type)
        return None

    return ProposedAction(
        type=action_type,
        list_name=item.get("list_name"),
        local_id=item.get("local_id"),
        title=item.get("title"),
        notes=item.get("notes"),
        due_date=item.get("due_date"),
        target_list_name=item.get("target_list_name"),
        step_local_id=item.get("step_local_id"),
        importance=item.get("importance"),
    )


def _parse_actions_list(raw: list) -> list[ProposedAction]:
    actions = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        action = _dict_to_action(item)
        if action is not None:
            actions.append(action)
    return actions


def _extract_tool_call_actions(message: dict) -> list[ProposedAction]:
    actions: list[ProposedAction] = []
    for call in message.get("tool_calls") or []:
        function = call.get("function", {})
        if function.get("name") != ACTION_FUNCTION_NAME:
            continue
        try:
            arguments = json.loads(function.get("arguments", "{}"))
        except json.JSONDecodeError:
            logger.warning("Malformed tool_call arguments: %r", function.get("arguments"))
            continue
        actions.extend(_parse_actions_list(arguments.get("actions", [])))
    return actions


def _as_action_items(parsed) -> list | None:
    """Return the raw list of action dicts if `parsed` looks like an actions payload, else None."""
    if isinstance(parsed, list):
        return parsed
    if isinstance(parsed, dict) and isinstance(parsed.get("actions"), list):
        return parsed["actions"]
    return None


def extract(message: dict, repair_fn: Callable[[str], str] | None = None) -> tuple[list[ProposedAction], str]:
    """Extract proposed actions from an LLM response message.

    Returns (actions, display_content) where display_content is the conversational
    text with any fenced action block stripped out.
    """
    content = message.get("content") or ""

    # Tier A: native tool-calling.
    tool_actions = _extract_tool_call_actions(message)
    if tool_actions:
        return tool_actions, content.strip()

    # Tier B: scan every fenced code block (regardless of language tag, since weak models
    # often label it ```json instead of the requested ```actions) for one that parses as
    # an actions payload.
    blocks = list(_FENCED_BLOCK_RE.finditer(content))
    if not blocks:
        # No action marker at all, treat as pure conversation.
        return [], content.strip()

    fallback_block = None  # first JSON-looking block, kept for a Tier C repair attempt
    for block in blocks:
        raw_body = block.group(2).strip()
        try:
            parsed = json.loads(raw_body)
        except json.JSONDecodeError:
            if fallback_block is None and raw_body[:1] in "[{":
                fallback_block = block
            continue

        items = _as_action_items(parsed)
        if items is not None:
            display_content = (content[: block.start()] + content[block.end() :]).strip()
            return _parse_actions_list(items), display_content

    # Tier C: one repair attempt on the first JSON-looking-but-malformed block.
    if fallback_block is not None:
        display_content = (content[: fallback_block.start()] + content[fallback_block.end() :]).strip()
        if repair_fn is not None:
            try:
                repaired = repair_fn(fallback_block.group(2).strip())
                parsed = json.loads(repaired)
                items = _as_action_items(parsed)
                if items is not None:
                    return _parse_actions_list(items), display_content
            except (json.JSONDecodeError, Exception) as exc:
                logger.warning("Action repair attempt failed: %s", exc)
        return [], display_content

    # Tier D: fenced blocks existed but none looked like an actions payload (e.g. a code
    # sample the user asked for) - leave content untouched, no mutation.
    return [], content.strip()
