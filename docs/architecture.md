# How Plan Chat works

A tour of the code for contributors. Plan Chat is a Python app: the window is built with
[Flet](https://flet.dev) (Flutter underneath), your tasks are kept in SQLite, they sync with
Microsoft To Do through the Microsoft Graph API, and the AI planner talks to AI providers over
HTTP.

```mermaid
flowchart LR
    UI["UI<br/>plan_chat/ui"] --> ORCH["AI planner<br/>plan_chat/chat"]
    UI --> STORE
    ORCH --> LLM["AI providers<br/>plan_chat/llm"]
    ORCH --> ACTIONS["AI actions<br/>plan_chat/actions"]
    ACTIONS --> STORE["Local copy (SQLite)<br/>plan_chat/plan + storage"]
    ORCH --> SYNC
    UI --> SYNC["Sync<br/>plan_chat/graph"]
    SYNC <--> GRAPH[("Microsoft To Do<br/>(Graph API)")]
    SYNC --> STORE
```

| Folder | What's in it |
|---|---|
| `plan_chat/ui` | Flet controls. `app_shell.py` owns the window, settings and accounts; `controller.py` (`AppController`) holds UI state and runs the work; the other files are the panels. |
| `plan_chat/chat` | `orchestrator.py` runs an AI turn; `history.py` stores the conversation; `rewind.py` records how to undo the AI's changes. |
| `plan_chat/actions` | The changes the AI can make: the tool schema it's given, extracting actions from replies, validating and applying them, and the confirmation text. |
| `plan_chat/llm` | The provider list, the HTTP clients (OpenAI-compatible and Anthropic), API key storage and the planner's instructions. |
| `plan_chat/graph` | Microsoft sign-in (MSAL), the Graph API client, converting between Graph and local data, and the sync service. |
| `plan_chat/plan` | `PlanStore`, the local copy of lists, tasks and steps. |
| `plan_chat/storage` | The database schema and connection, per-account databases, and the data folder. |

## Local first

Every change, from the UI or the AI, is applied to the local SQLite copy first, so the window
updates instantly. It's then pushed to Microsoft To Do in the background.

- **Pushing** (`GraphSyncService.push_*`) re-reads what's stored right before each push, so a
  push never uses stale data and never creates anything twice. Task changes in a batch go before
  step changes (`ChatOrchestrator.sync_results`).
- **Pulling** (`pull_all`) mirrors Microsoft To Do into SQLite: remote wins, except for rows with
  unsynced local changes (`sync_status` `pending` or `error`), which are left for
  `retry_pending()`. It runs at startup, every 5 minutes and on demand.
- **Conflicts.** Updates are sent with the task's etag (`If-Match`). If the task changed on
  another device, Graph refuses; Plan Chat keeps the remote version and tells the user, rather
  than overwriting someone's edit.
- **Steps** (Graph calls them checklist items) have no etag, but changing them gives the parent
  task a new one, so the parent is re-read after every step push.
- Graph can't move tasks between lists, so a move is a create in the new list (steps included)
  plus a delete in the old one.

## Threads

Flet runs event handlers on an asyncio loop, which is the only place controls may be updated.
Anything slow (the network, an AI reply, syncing) runs through `AppController.run_in_background`,
which uses a worker thread and calls back on the loop when done. Each account has one SQLite
connection shared by all threads: `LockedConnection` carries a re-entrant lock that every store
holds around its statements. The sync service has its own lock, so syncs never overlap.

## An AI turn

`ChatOrchestrator.handle_user_message`:

1. Stores the user's message, then builds the system prompt (`llm/prompts.py`): the rules, the
   list names, up to 80 open tasks with their local ids, the task the user has open (with its
   notes and steps), and today's date. It adds the last 20 messages.
2. Calls the AI with one tool, `propose_plan_actions` (`actions/tool_schema.py`).
3. Extracts actions (`actions/extractor.py`): native tool calls first, then a fenced JSON block in
   the text, then one repair attempt where the AI reformats a malformed block.
4. Validates them (`actions/validator.py`): ids and lists must exist; rejected actions get a
   reason.
5. Holds back deletions as a proposal (`chat_pending_deletes`) for the user to confirm, and
   applies everything else one action at a time, recording how to undo each.
6. Syncs, then stores the undo records with the version (etag) each task has after syncing.
7. Replies with the AI's text plus a confirmation of what actually happened, built from the
   results (`actions/confirmations.py`), never from what the AI claims.

Two details matter when you change the tool schema:

- **Fields used by only some actions are still `required`**, and their descriptions say to use an
  empty string when they don't apply. Local models running under constrained decoding drop
  optional fields, even ones they meant to fill in.
- **The AI never decides alone to delete.** Deletions wait for the user's **Delete**, because the
  task text the AI reads isn't all written by the user: flagged emails come from whoever sent
  them.

## Editing a message and undo

Every action the AI applies gets an undo record (`chat/rewind.py`) in `chat_action_log`, linked
to the user message of its turn. Editing a message deletes it and everything after it (the
database cascades the records), and can first undo what those turns changed:

1. Re-read the affected tasks from Microsoft To Do, to see edits made on other devices.
2. Undo newest first. Each undo first checks that the item still looks exactly as the AI left
   it; anything changed since is kept and reported.
3. Delete or move a task back only if its etag still matches the version stored after the AI's
   last change. That catches edits Plan Chat doesn't show, like a reminder added on a phone.
4. Sync the undo, then send the edited message.

## Accounts and sign-in

Sign-in uses MSAL's device code flow with the `Tasks.ReadWrite` scope. One token cache, readable
only by the user, holds every signed-in account. Each account gets its own database in
`accounts/<account id>/app.db` under the data folder, so switching accounts never mixes tasks.

## AI providers

`llm/providers.py` lists the providers. LM Studio, OpenAI, Gemini, xAI and DeepSeek all speak
the OpenAI chat-completions API (`OpenAICompatibleClient`); Anthropic's Messages API has its own
client that converts messages and tool calls. API keys are looked up for each request, from the
system keyring (`ApiKeyStore`) or an environment variable.

## Data folder and database

The data folder comes from `platformdirs`, or `PLAN_CHAT_DATA_DIR` if set (`plan_chat/config.py`).
Versions before 0.1.0 kept it in `data/` inside the source folder; `storage/data_dir.py` moves it
on first start.

The schema is in `storage/schema.sql` and is applied on every start, so every statement there
uses `IF NOT EXISTS`. Columns added to an existing table go in `_ADDED_COLUMNS` in
`storage/db.py`, which adds them with `ALTER TABLE` so existing databases keep their data.

| Table | Holds |
|---|---|
| `lists`, `tasks`, `steps` | The local copy, with Graph ids, etags and sync status |
| `chat_messages` | The AI planner conversation |
| `chat_action_log` | Undo records for the AI's changes |
| `chat_pending_deletes` | Deletions waiting for the user's OK |
| `sync_log` | A record of sync operations |

## Tests

`tests/` runs without a network, an account or a window: an in-memory database, plus stand-ins
in `tests/fakes.py`. `FakeGraphClient` behaves like Graph where it matters (etags, conflicts,
steps changing the parent's etag, deleting a task deletes its steps), and `ScriptedAI` replies
with scripted actions. The UI is checked by rendering it with demo data:
`uv run python -m scripts.capture_ui OUTPUT_DIR`.
