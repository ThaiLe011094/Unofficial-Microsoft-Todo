from dataclasses import dataclass

DEFAULT_LIST = "defaultList"
FLAGGED_EMAILS_LIST = "flaggedEmails"


@dataclass
class PlanList:
    id: int
    name: str
    graph_list_id: str | None = None
    wellknown_list_name: str | None = None

    @property
    def is_default(self) -> bool:
        return self.wellknown_list_name == DEFAULT_LIST

    @property
    def is_builtin(self) -> bool:
        """Built-in Microsoft To Do lists (Tasks, Flagged Emails) can't be renamed or deleted."""
        return self.wellknown_list_name in (DEFAULT_LIST, FLAGGED_EMAILS_LIST)


@dataclass
class PlanItem:
    id: int
    local_uid: str
    list_id: int
    list_name: str
    title: str
    notes: str | None
    status: str
    due_date: str | None
    graph_task_id: str | None
    etag: str | None
    sync_status: str
    last_error: str | None
    importance: str = "normal"
    created_at: str | None = None
    completed_at: str | None = None
    step_count: int = 0
    steps_done: int = 0

    @property
    def is_completed(self) -> bool:
        return self.status == "completed"

    @property
    def is_important(self) -> bool:
        return self.importance == "high"


@dataclass
class Step:
    id: int
    local_uid: str
    task_id: int
    task_local_uid: str
    display_name: str
    is_checked: bool
    graph_checklist_item_id: str | None
    sync_status: str
    last_error: str | None
