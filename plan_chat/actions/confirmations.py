from plan_chat.actions.models import ActionResult, ProposedAction


def build(results: list[ActionResult], rejected: list[tuple[ProposedAction, str]]) -> str:
    lines = [r.message for r in results if r.success]
    lines += [f"Couldn't do that: {reason}" for _, reason in rejected]
    lines += [r.message for r in results if not r.success]
    if len(lines) <= 1:
        return "".join(lines)
    # The chat renders Markdown, where single newlines collapse into spaces - a list keeps
    # each change on its own line.
    return "\n".join(f"- {line}" for line in lines)
