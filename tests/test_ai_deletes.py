"""The AI planner can propose deleting tasks and steps, but nothing is deleted until the user
confirms - the task text it reads isn't all the user's own (flagged emails come from whoever
sent them)."""

import pytest

from plan_chat.actions.models import ActionType, ProposedAction
from plan_chat.chat.history import ChatHistoryStore
from plan_chat.chat.orchestrator import ChatOrchestrator
from plan_chat.plan.store import PlanStore
from plan_chat.storage.db import get_connection
from tests.fakes import ScriptedAI, ai_turn


@pytest.fixture
def chat():
    conn = get_connection(":memory:")
    store = PlanStore(conn)
    store.create_list("Work")
    ai = ScriptedAI()
    orchestrator = ChatOrchestrator(ai, store, ChatHistoryStore(conn))
    return store, ai, orchestrator, conn


def last_reply(orchestrator):
    return [m for m in orchestrator.history.messages() if m.role == "assistant"][-1]


def ask_to_delete(orchestrator, ai, task):
    ai_turn(orchestrator, ai, {"type": "delete_task", "local_id": task.local_uid})
    return last_reply(orchestrator)


def test_the_ai_cannot_delete_without_asking(chat):
    store, ai, orchestrator, _ = chat
    task = store.create_task("Work", "Plan trip")

    reply = ask_to_delete(orchestrator, ai, task)

    assert store.get_task(task.local_uid) is not None
    assert reply.content.endswith("Waiting for your OK to delete 'Plan trip' (Work).")
    assert list(orchestrator.history.pending_deletes()) == [reply.id]


def test_confirming_deletes_and_says_so_on_the_reply(chat):
    store, ai, orchestrator, _ = chat
    task = store.create_task("Work", "Plan trip")
    reply = ask_to_delete(orchestrator, ai, task)

    orchestrator.resolve_deletes(reply.id, confirm=True)

    assert store.get_task(task.local_uid) is None
    assert last_reply(orchestrator).content.endswith("Removed 'Plan trip'")
    assert orchestrator.history.pending_deletes() == {}


def test_keeping_deletes_nothing_and_says_so(chat):
    store, ai, orchestrator, _ = chat
    task = store.create_task("Work", "Plan trip")
    reply = ask_to_delete(orchestrator, ai, task)

    orchestrator.resolve_deletes(reply.id, confirm=False)

    assert store.get_task(task.local_uid) is not None
    assert last_reply(orchestrator).content.endswith("Kept 'Plan trip' (Work) - nothing was deleted.")
    assert orchestrator.history.pending_deletes() == {}


def test_moving_on_without_answering_deletes_nothing(chat):
    store, ai, orchestrator, _ = chat
    task = store.create_task("Work", "Plan trip")
    reply = ask_to_delete(orchestrator, ai, task)

    ai_turn(orchestrator, ai)  # the user just sends another message

    assert store.get_task(task.local_uid) is not None
    earlier = next(m for m in orchestrator.history.messages() if m.id == reply.id)
    assert earlier.content.endswith("nothing was deleted.")  # what the AI sees from now on
    assert orchestrator.history.pending_deletes() == {}


def test_other_changes_in_the_same_reply_apply_right_away(chat):
    store, ai, orchestrator, _ = chat
    done = store.create_task("Work", "Send report")
    old = store.create_task("Work", "Old idea")
    step = store.create_step(done.local_uid, "Attach chart")

    ai_turn(
        orchestrator,
        ai,
        {"type": "complete_task", "local_id": done.local_uid},
        {"type": "delete_task", "local_id": old.local_uid},
        {"type": "delete_step", "local_id": done.local_uid, "step_local_id": step.local_uid},
    )

    assert store.get_task(done.local_uid).is_completed
    assert store.get_task(old.local_uid) is not None and store.get_step(step.local_uid) is not None
    assert last_reply(orchestrator).content.endswith(
        "Waiting for your OK to delete 'Old idea' (Work) and step 'Attach chart' from 'Send report'."
    )


def test_editing_the_message_drops_what_it_was_waiting_on(chat):
    store, ai, orchestrator, _ = chat
    task = store.create_task("Work", "Plan trip")
    ask_to_delete(orchestrator, ai, task)
    turn = [m.id for m in orchestrator.history.messages() if m.role == "user"][-1]

    orchestrator.rewind(turn)

    assert orchestrator.history.pending_deletes() == {}
    assert store.get_task(task.local_uid) is not None


def test_a_confirmed_deletion_can_be_undone_by_editing_the_message(chat):
    store, ai, orchestrator, _ = chat
    task = store.create_task("Work", "Plan trip")
    reply = ask_to_delete(orchestrator, ai, task)
    orchestrator.resolve_deletes(reply.id, confirm=True)
    turn = [m.id for m in orchestrator.history.messages() if m.role == "user"][-1]

    undone, _, _ = orchestrator.undo_changes(orchestrator.changes_since(turn))

    assert undone == 1 and [t.title for t in store.all_tasks("Work")] == ["Plan trip"]


def test_confirming_after_the_task_is_already_gone(chat):
    store, ai, orchestrator, _ = chat
    task = store.create_task("Work", "Plan trip")
    reply = ask_to_delete(orchestrator, ai, task)
    orchestrator.apply_local([ProposedAction(type=ActionType.DELETE_TASK, local_id=task.local_uid)])  # by the user

    orchestrator.resolve_deletes(reply.id, confirm=True)

    assert "Couldn't do that" in last_reply(orchestrator).content
    assert orchestrator.history.pending_deletes() == {}


def test_a_waiting_request_survives_a_restart(chat):
    store, ai, orchestrator, conn = chat
    task = store.create_task("Work", "Plan trip")
    reply = ask_to_delete(orchestrator, ai, task)

    reopened = ChatHistoryStore(conn).pending_deletes()[reply.id]

    assert reopened.descriptions == ["'Plan trip' (Work)"]
    assert reopened.actions[0].type == ActionType.DELETE_TASK and reopened.actions[0].local_id == task.local_uid


def test_new_chat_drops_what_it_was_waiting_on(chat):
    store, ai, orchestrator, _ = chat
    ask_to_delete(orchestrator, ai, store.create_task("Work", "Plan trip"))
    orchestrator.reset_conversation()
    assert orchestrator.history.pending_deletes() == {}
