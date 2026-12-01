CREATE TABLE IF NOT EXISTS lists (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    graph_list_id TEXT UNIQUE,
    wellknown_list_name TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS tasks (
    id INTEGER PRIMARY KEY,
    local_uid TEXT NOT NULL UNIQUE,
    list_id INTEGER NOT NULL REFERENCES lists(id),
    title TEXT NOT NULL,
    notes TEXT,
    status TEXT NOT NULL DEFAULT 'notStarted',
    importance TEXT NOT NULL DEFAULT 'normal',
    due_date TEXT,
    due_timezone TEXT,
    completed_at TEXT,
    graph_task_id TEXT,
    etag TEXT,
    sync_status TEXT NOT NULL DEFAULT 'pending',
    last_synced_at TEXT,
    last_error TEXT,
    local_updated_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_tasks_graph_task_id ON tasks(graph_task_id);
CREATE INDEX IF NOT EXISTS idx_tasks_list_id ON tasks(list_id);

CREATE TABLE IF NOT EXISTS steps (
    id INTEGER PRIMARY KEY,
    local_uid TEXT NOT NULL UNIQUE,
    task_id INTEGER NOT NULL REFERENCES tasks(id) ON DELETE CASCADE,
    display_name TEXT NOT NULL,
    is_checked INTEGER NOT NULL DEFAULT 0,
    graph_checklist_item_id TEXT,
    sync_status TEXT NOT NULL DEFAULT 'pending',
    last_error TEXT,
    local_updated_at TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_steps_task_id ON steps(task_id);

CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    raw_action_json TEXT,
    created_at TEXT NOT NULL
);

-- What each AI chat turn changed and how to reverse it, so editing an earlier message can
-- offer to undo the changes made by the replies it replaces. Keyed by the turn's user message.
CREATE TABLE IF NOT EXISTS chat_action_log (
    id INTEGER PRIMARY KEY,
    message_id INTEGER NOT NULL REFERENCES chat_messages(id) ON DELETE CASCADE,
    description TEXT NOT NULL,
    undo_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_chat_action_log_message_id ON chat_action_log(message_id);

-- Deletions an AI reply proposed, waiting for the user to confirm (Delete) or decline (Keep).
CREATE TABLE IF NOT EXISTS chat_pending_deletes (
    message_id INTEGER PRIMARY KEY REFERENCES chat_messages(id) ON DELETE CASCADE,  -- the AI reply
    turn_id INTEGER NOT NULL,  -- the user message it answered, which confirmed deletions are logged under
    actions_json TEXT NOT NULL,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_log (
    id INTEGER PRIMARY KEY,
    task_local_uid TEXT,
    operation TEXT,
    outcome TEXT,
    detail TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS app_meta (
    key TEXT PRIMARY KEY,
    value TEXT
);
