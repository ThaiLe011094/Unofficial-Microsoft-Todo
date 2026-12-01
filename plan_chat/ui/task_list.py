from datetime import date, timedelta

import flet as ft

from plan_chat.plan.models import PlanItem, PlanList
from plan_chat.ui import theme
from plan_chat.ui.controller import AppController
from plan_chat.ui.dialogs import close_dialog

_EMPTY_MESSAGES = {
    "list": "No tasks here yet. Add one above, or ask the AI planner to help you plan.",
    "important": "Star a task to see it here.",
    "planned": "Tasks with a due date show up here.",
    "search": "No matching tasks.",
}


def _meta_row(item: PlanItem, show_list_name: bool) -> ft.Row | None:
    parts: list[ft.Control] = []
    if show_list_name:
        parts.append(ft.Text(item.list_name, size=12, color=theme.TEXT_SECONDARY))
    if item.step_count:
        parts.append(ft.Text(f"{item.steps_done} of {item.step_count}", size=12, color=theme.TEXT_SECONDARY))
    if item.due_date:
        color = theme.due_color(item.due_date, item.is_completed)
        parts.append(
            ft.Row(
                [
                    ft.Icon(ft.Icons.CALENDAR_TODAY_OUTLINED, size=12, color=color),
                    ft.Text(theme.friendly_date(item.due_date), size=12, color=color),
                ],
                spacing=4,
                tight=True,
            )
        )
    if item.notes:
        parts.append(ft.Icon(ft.Icons.STICKY_NOTE_2_OUTLINED, size=13, color=theme.TEXT_SECONDARY, tooltip="Has notes"))
    if item.sync_status == "error":
        parts.append(
            ft.Icon(ft.Icons.ERROR_OUTLINE, size=13, color=theme.DANGER, tooltip=item.last_error or "Couldn't sync")
        )
    elif item.sync_status == "pending":
        parts.append(
            ft.Icon(ft.Icons.CLOUD_UPLOAD_OUTLINED, size=13, color=theme.TEXT_MUTED, tooltip="Waiting to sync")
        )
    if not parts:
        return None

    controls: list[ft.Control] = []
    for index, part in enumerate(parts):
        if index:
            controls.append(ft.Text("•", size=12, color=theme.TEXT_MUTED))
        controls.append(part)
    return ft.Row(controls, spacing=6, tight=True)


def _due_bucket(item: PlanItem, today: date) -> str:
    day = date.fromisoformat(item.due_date)
    if day < today:
        return "Earlier"
    if day == today:
        return "Today"
    if day == today + timedelta(days=1):
        return "Tomorrow"
    return "Later"


def _open_rename_dialog(controller: AppController, plan_list: PlanList) -> None:
    field = ft.TextField(label="List name", value=plan_list.name, autofocus=True)

    def save(e: ft.ControlEvent) -> None:
        close_dialog(dialog)
        controller.rename_list(plan_list, field.value or "")

    field.on_submit = save
    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Text("Rename list"),
        content=field,
        actions=[
            ft.TextButton("Cancel", on_click=lambda e: close_dialog(dialog)),
            ft.FilledButton("Save", on_click=save),
        ],
    )
    controller.page.show_dialog(dialog)


def _open_delete_list_dialog(controller: AppController, plan_list: PlanList, task_count: int) -> None:
    def delete(e: ft.ControlEvent) -> None:
        close_dialog(dialog)
        controller.delete_list(plan_list)

    tasks = f"its {task_count} task{'s' if task_count != 1 else ''}" if task_count else "it"
    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Text(f'Delete "{plan_list.name}"?'),
        content=ft.Text(f"This permanently deletes the list and {tasks} from Microsoft To Do on all your devices."),
        actions=[
            ft.TextButton("Cancel", on_click=lambda e: close_dialog(dialog)),
            ft.FilledButton(
                "Delete list", on_click=delete, style=ft.ButtonStyle(bgcolor=theme.DANGER, color=theme.ON_DANGER)
            ),
        ],
    )
    controller.page.show_dialog(dialog)


def build_task_list(controller: AppController) -> ft.Control:
    show_completed = {"value": False}

    title = ft.Text(
        "", size=24, weight=ft.FontWeight.W_700, color=theme.ACCENT, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS
    )
    list_menu = ft.PopupMenuButton(icon=ft.Icons.MORE_HORIZ, icon_color=theme.TEXT_SECONDARY, tooltip="List options")
    header = ft.Row([title, list_menu], spacing=4, vertical_alignment=ft.CrossAxisAlignment.CENTER)

    add_field = ft.TextField(
        hint_text="Add a task",
        border=ft.NoInputBorder(),
        text_size=14,
        expand=True,
        on_submit=lambda e: submit_new_task(),
    )
    add_card = theme.card(
        ft.Row([ft.Icon(ft.Icons.ADD, color=theme.ACCENT, size=22), add_field], spacing=14),
        padding=ft.Padding(left=14, top=0, right=14, bottom=0),
    )

    tasks_view = ft.ListView(expand=True, spacing=3, padding=ft.Padding(left=0, top=4, right=0, bottom=24))

    def submit_new_task() -> None:
        title_text = add_field.value or ""
        add_field.value = ""
        controller.add_task(title_text)
        controller.page.run_task(add_field.focus)  # keep adding tasks without reaching for the mouse

    def toggle_completed_section() -> None:
        show_completed["value"] = not show_completed["value"]
        controller.refresh()

    def task_row(item: PlanItem) -> ft.Control:
        selected = item.local_uid == controller.selected_task_uid
        title_style = ft.TextStyle(decoration=ft.TextDecoration.LINE_THROUGH) if item.is_completed else None
        text_column = ft.Column(
            [
                ft.Text(
                    item.title,
                    size=14,
                    color=theme.TEXT_MUTED if item.is_completed else theme.TEXT,
                    style=title_style,
                    max_lines=2,
                    overflow=ft.TextOverflow.ELLIPSIS,
                )
            ],
            spacing=2,
            tight=True,
            expand=True,
        )
        meta = _meta_row(item, show_list_name=controller.view.kind != "list")
        if meta:
            text_column.controls.append(meta)

        base_bg = theme.SELECTED_BG if selected else theme.CARD_BG
        row = theme.card(
            ft.Row(
                [
                    theme.circle_check(item.is_completed, lambda e: controller.toggle_completed(item)),
                    text_column,
                    theme.star_button(item.is_important, lambda e: controller.toggle_important(item)),
                ],
                spacing=4,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
            ),
            padding=ft.Padding(left=4, top=4, right=6, bottom=4),
            bgcolor=base_bg,
            on_click=lambda e: controller.select_task(item.local_uid),
        )
        return row if selected else theme.hoverable(row, base_bg)

    def section_header(label: str, count: int, expanded: bool | None = None, on_click=None) -> ft.Control:
        controls: list[ft.Control] = []
        if expanded is not None:
            controls.append(
                ft.Icon(
                    ft.Icons.KEYBOARD_ARROW_DOWN if expanded else ft.Icons.KEYBOARD_ARROW_RIGHT,
                    size=20,
                    color=theme.TEXT,
                )
            )
        controls += [
            ft.Text(label, size=14, weight=ft.FontWeight.W_600, color=theme.TEXT),
            ft.Text(str(count), size=14, color=theme.TEXT_SECONDARY),
        ]
        return ft.Container(
            ft.Row(controls, spacing=6),
            padding=ft.Padding(left=4, top=12, right=4, bottom=4),
            on_click=(lambda e: on_click()) if on_click else None,
        )

    def refresh_header() -> PlanList | None:
        view = controller.view
        plan_list = controller.current_list() if view.kind == "list" else None
        if view.kind == "important":
            title.value, title.color = "Important", theme.IMPORTANT_COLOR
        elif view.kind == "planned":
            title.value, title.color = "Planned", theme.PLANNED_COLOR
        elif view.kind == "search":
            title.value, title.color = f'Searching for "{view.query.strip()}"', theme.ACCENT
        else:
            title.value, title.color = (plan_list.name if plan_list else "No lists yet"), theme.ACCENT

        list_menu.visible = plan_list is not None and not plan_list.is_builtin
        if list_menu.visible:
            task_count = len(controller.store.all_tasks_for_list(plan_list.id))
            list_menu.items = [
                ft.PopupMenuItem(
                    content=ft.Text("Rename list"),
                    icon=ft.Icons.DRIVE_FILE_RENAME_OUTLINE,
                    on_click=lambda e: _open_rename_dialog(controller, plan_list),
                ),
                ft.PopupMenuItem(
                    content=ft.Text("Delete list", color=theme.DANGER),
                    icon=ft.Icons.DELETE_OUTLINE,
                    on_click=lambda e: _open_delete_list_dialog(controller, plan_list, task_count),
                ),
            ]
        add_card.visible = controller.can_add_tasks()
        if view.kind == "important":
            add_field.hint_text = "Add an important task"
        elif view.kind == "planned":
            add_field.hint_text = "Add a task due today"
        else:
            add_field.hint_text = "Add a task"
        return plan_list

    def refresh() -> None:
        refresh_header()
        view = controller.view
        tasks = controller.view_tasks()
        open_tasks = [t for t in tasks if not t.is_completed]
        done_tasks = sorted(
            (t for t in tasks if t.is_completed), key=lambda t: t.completed_at or t.created_at or "", reverse=True
        )

        controls: list[ft.Control] = []
        if view.kind == "planned":
            today = date.today()
            open_tasks.sort(key=lambda t: t.due_date)
            buckets: dict[str, list[PlanItem]] = {}
            for item in open_tasks:
                buckets.setdefault(_due_bucket(item, today), []).append(item)
            for label in ("Earlier", "Today", "Tomorrow", "Later"):
                if label in buckets:
                    controls.append(section_header(label, len(buckets[label])))
                    controls.extend(task_row(t) for t in buckets[label])
        else:
            controls.extend(task_row(t) for t in open_tasks)

        if done_tasks:
            controls.append(
                section_header("Completed", len(done_tasks), show_completed["value"], toggle_completed_section)
            )
            if show_completed["value"]:
                controls.extend(task_row(t) for t in done_tasks)

        if not tasks:
            controls.append(
                ft.Container(
                    ft.Text(
                        _EMPTY_MESSAGES[view.kind], size=14, color=theme.TEXT_SECONDARY, text_align=ft.TextAlign.CENTER
                    ),
                    padding=ft.Padding(left=0, top=48, right=0, bottom=0),
                    alignment=ft.Alignment.CENTER,
                )
            )
        tasks_view.controls = controls

    controller.subscribe(refresh)
    return ft.Container(
        content=ft.Column([header, add_card, tasks_view], spacing=12, expand=True),
        padding=ft.Padding(left=28, top=20, right=28, bottom=0),
        bgcolor=theme.CONTENT_BG,
        expand=True,
    )
