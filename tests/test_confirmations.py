from plan_chat.actions import confirmations
from plan_chat.actions.models import ActionResult, ActionType, ProposedAction


def result(message: str, success: bool = True) -> ActionResult:
    return ActionResult(ProposedAction(type=ActionType.ADD_STEP), success, message)


def test_a_single_change_reads_as_a_sentence():
    assert confirmations.build([result("Added 'Plan trip' to Work")], []) == "Added 'Plan trip' to Work"


def test_several_changes_are_listed_one_per_line():
    # The chat renders Markdown, so plain newlines would run these into one paragraph.
    text = confirmations.build(
        [result("Added step 'Book flight' to 'Plan trip'"), result("Couldn't apply add_step: gone", success=False)],
        [(ProposedAction(type=ActionType.DELETE_TASK), "that task doesn't exist")],
    )
    assert text.splitlines() == [
        "- Added step 'Book flight' to 'Plan trip'",
        "- Couldn't do that: that task doesn't exist",
        "- Couldn't apply add_step: gone",
    ]


def test_nothing_happened():
    assert confirmations.build([], []) == ""
