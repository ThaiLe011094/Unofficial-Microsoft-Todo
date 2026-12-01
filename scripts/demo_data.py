"""Build a database of made-up lists, tasks, steps and an example AI conversation - the
data scripts/capture_ui.py renders for screenshots. Due dates are relative to today.

Usage:
    uv run python -m scripts.demo_data OUTPUT.db
"""

import itertools
import sys
from datetime import date, timedelta
from pathlib import Path

from plan_chat.chat.history import ChatHistoryStore
from plan_chat.plan.models import DEFAULT_LIST
from plan_chat.plan.store import PlanStore
from plan_chat.storage.db import get_connection

# (list, title, due in days, important, notes, steps as (text, done), completed)
_TASKS = [
    (
        "Tasks",
        "Prepare quarterly report",
        3,
        True,
        "Finance sends the final numbers on Wednesday.",
        [
            ("Collect sales figures", True),
            ("Draft the summary", False),
            ("Make the charts", False),
            ("Send to Dana for review", False),
        ],
        False,
    ),
    ("Tasks", "Renew library card", 1, False, None, [], False),
    ("Tasks", "Book dentist appointment", None, False, None, [], False),
    ("Tasks", "Reply to Sam about the offsite", None, False, None, [], True),
    (
        "Work",
        "Plan the team offsite",
        14,
        False,
        None,
        [("Pick two dates", True), ("Get a budget", False), ("Shortlist venues", False)],
        False,
    ),
    ("Work", "Review open pull requests", 0, False, None, [], False),
    ("Work", "Update the onboarding guide", None, True, None, [], False),
    (
        "Study",
        "Prepare for the Python exam",
        6,
        True,
        None,
        [("Review lecture notes", False), ("Do two past papers", False), ("Revise weak topics", False)],
        False,
    ),
    ("Study", "Read chapter 5: Replication", 2, False, None, [], False),
    ("Study", "Practice SQL window functions", None, False, None, [], False),
    ("Groceries", "Oat milk", None, False, None, [], False),
    ("Groceries", "Coffee beans", None, False, None, [], False),
]

_CONVERSATION = [
    ("user", 'Help me break down "Prepare quarterly report" into clear, actionable steps.'),
    (
        "assistant",
        "Here's a plan you can adjust:\n\n"
        "1. **Collect sales figures** - 30 min\n"
        "2. **Draft the summary** - 1 h\n"
        "3. **Make the charts** - 45 min\n"
        "4. **Send to Dana for review** - 5 min\n\n"
        "Want me to add these as steps?",
    ),
    ("user", "Yes please"),
    (
        "assistant",
        "- Added step 'Collect sales figures' to 'Prepare quarterly report'\n"
        "- Added step 'Draft the summary' to 'Prepare quarterly report'\n"
        "- Added step 'Make the charts' to 'Prepare quarterly report'\n"
        "- Added step 'Send to Dana for review' to 'Prepare quarterly report'",
    ),
]


def build_demo_db(path: Path | str, *, today: date | None = None) -> None:
    today = today or date.today()
    conn = get_connection(path)
    store = PlanStore(conn)
    ids = itertools.count(1)
    for name in ("Tasks", "Work", "Study", "Groceries"):
        plan_list = store.create_list(name, wellknown_list_name=DEFAULT_LIST if name == "Tasks" else None)
        store.set_list_graph_id(plan_list.id, f"demo-list-{next(ids)}")

    for list_name, title, due_in, important, notes, steps, completed in reversed(_TASKS):  # newest shows first
        due = (today + timedelta(days=due_in)).isoformat() if due_in is not None else None
        task = store.create_task(list_name, title, notes, due, "high" if important else "normal")
        for text, done in steps:
            step = store.create_step(task.local_uid, text)
            if done:
                store.complete_step(step.local_uid)
            store.mark_step_synced(step.local_uid, f"demo-step-{next(ids)}")
        if completed:
            store.complete_task(task.local_uid)
        store.mark_synced(task.local_uid, f"demo-task-{next(ids)}", f"demo-etag-{next(ids)}")

    history = ChatHistoryStore(conn)
    for role, content in _CONVERSATION:
        history.append(role, content)
    conn.close()


if __name__ == "__main__":
    if len(sys.argv) != 2 or Path(sys.argv[1]).exists():
        sys.exit("Usage: python -m scripts.demo_data OUTPUT.db  (the file must not exist yet)")
    build_demo_db(sys.argv[1])
    print(f"Wrote {sys.argv[1]}")
