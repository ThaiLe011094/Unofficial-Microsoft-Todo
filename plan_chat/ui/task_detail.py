from datetime import date, datetime, timedelta

import flet as ft

from plan_chat.plan.models import PlanItem, Step
from plan_chat.ui import theme
from plan_chat.ui.controller import AppController
from plan_chat.ui.dialogs import close_dialog


def _local_day(value: datetime | date) -> date:
    """The calendar day the user picked. Flet may deliver the picked midnight as an aware
    UTC datetime, so convert back to local time before taking the date."""
    if isinstance(value, datetime):
        return value.astimezone().date() if value.tzinfo else value.date()
    return value


def _picker_seed(day: date) -> datetime:
    # Local noon lands on the same calendar day for any UTC offset within +/-12h.
    return datetime(day.year, day.month, day.day, 12, 0)


def _timestamp_label(prefix: str, iso_timestamp: str | None) -> str:
    if not iso_timestamp:
        return ""
    local = datetime.fromisoformat(iso_timestamp).astimezone()
    return f"{prefix} {theme.friendly_date(local.date().isoformat())}"


def build_task_detail(controller: AppController) -> ft.Control:
    page = controller.page
    state = {"uid": None, "editing_title": False, "editing_notes": False}

    def current() -> PlanItem | None:
        return controller.selected_task()

    # -- Title card --------------------------------------------------------------------

    def on_toggle_completed(e: ft.ControlEvent) -> None:
        task = current()
        if task:
            controller.toggle_completed(task)

    def on_toggle_important(e: ft.ControlEvent) -> None:
        task = current()
        if task:
            controller.toggle_important(task)

    def on_title_focus(e: ft.ControlEvent) -> None:
        state["editing_title"] = True

    def save_title(e: ft.ControlEvent) -> None:
        state["editing_title"] = False
        task = current()
        if task is None:
            return
        if (title_field.value or "").strip():
            controller.rename_task(task, title_field.value)
        else:
            title_field.value = task.title  # an empty title isn't allowed; restore it
            title_field.update()

    title_check = theme.circle_check(False, on_toggle_completed, size=24)
    title_field = ft.TextField(
        border=ft.NoInputBorder(),
        text_style=ft.TextStyle(size=18, weight=ft.FontWeight.W_600, color=theme.TEXT),
        multiline=True,
        shift_enter=True,
        min_lines=1,
        max_lines=4,
        expand=True,
        on_focus=on_title_focus,
        on_blur=save_title,
        on_submit=save_title,
    )
    title_star = theme.star_button(False, on_toggle_important)

    steps_column = ft.Column(spacing=0)

    def add_step(e: ft.ControlEvent) -> None:
        task = current()
        text = (new_step_field.value or "").strip()
        new_step_field.value = ""
        if task and text:
            controller.add_step(task, text)
        page.run_task(new_step_field.focus)  # keep typing the next step

    new_step_field = ft.TextField(
        hint_text="Add step",
        border=ft.NoInputBorder(),
        text_size=14,
        expand=True,
        on_submit=add_step,
    )

    def step_row(step: Step) -> ft.Control:
        style = ft.TextStyle(decoration=ft.TextDecoration.LINE_THROUGH) if step.is_checked else None
        return ft.Row(
            [
                theme.circle_check(
                    step.is_checked,
                    lambda e: controller.toggle_step(step),
                    size=18,
                    tooltip="Mark step as not completed" if step.is_checked else "Mark step as completed",
                ),
                ft.Text(
                    step.display_name,
                    size=14,
                    expand=True,
                    style=style,
                    color=theme.TEXT_MUTED if step.is_checked else theme.TEXT,
                ),
                ft.IconButton(
                    icon=ft.Icons.CLOSE,
                    icon_size=16,
                    icon_color=theme.TEXT_MUTED,
                    tooltip="Delete step",
                    on_click=lambda e: controller.delete_step(step),
                ),
            ],
            spacing=2,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        )

    title_card = theme.card(
        ft.Column(
            [
                ft.Row(
                    [title_check, title_field, title_star], spacing=4, vertical_alignment=ft.CrossAxisAlignment.START
                ),
                steps_column,
                ft.Row(
                    [
                        ft.Container(
                            ft.Icon(ft.Icons.ADD, size=20, color=theme.ACCENT),
                            padding=ft.Padding(left=10, top=0, right=8, bottom=0),
                        ),
                        new_step_field,
                    ],
                    spacing=2,
                ),
            ],
            spacing=2,
            tight=True,
        ),
        padding=ft.Padding(left=4, top=8, right=8, bottom=4),
    )

    # -- AI card -----------------------------------------------------------------------

    def on_plan_with_ai(e: ft.ControlEvent) -> None:
        task = current()
        if task:
            controller.ask_ai_to_plan(task)

    ai_card = theme.hoverable(
        theme.card(
            ft.Row(
                [
                    ft.Icon(ft.Icons.AUTO_AWESOME, color=theme.ACCENT, size=20),
                    ft.Column(
                        [
                            ft.Text("Plan steps with AI", size=14, weight=ft.FontWeight.W_600, color=theme.ACCENT),
                            ft.Text("Discuss this task and turn it into steps", size=12, color=theme.TEXT_SECONDARY),
                        ],
                        spacing=0,
                        tight=True,
                    ),
                ],
                spacing=14,
            ),
            padding=ft.Padding(left=14, top=12, right=14, bottom=12),
            on_click=on_plan_with_ai,
        ),
        theme.CARD_BG,
    )

    # -- Due date card -----------------------------------------------------------------

    def set_due(day: date | None) -> None:
        task = current()
        if task:
            controller.set_due_date(task, day.isoformat() if day else None)

    def on_date_picked(e: ft.ControlEvent) -> None:
        if date_picker.value:
            set_due(_local_day(date_picker.value))

    date_picker = ft.DatePicker(
        first_date=datetime(2000, 1, 1),
        last_date=datetime(2100, 12, 31),
        on_change=on_date_picked,
        help_text="Pick a due date",
    )

    def open_picker(e: ft.ControlEvent) -> None:
        task = current()
        seed = date.fromisoformat(task.due_date) if task and task.due_date else date.today()
        date_picker.value = _picker_seed(seed)
        page.show_dialog(date_picker)

    due_icon = ft.Icon(ft.Icons.CALENDAR_TODAY_OUTLINED, size=20)
    due_text = ft.Text("", size=14)
    due_menu = ft.PopupMenuButton(
        content=ft.Container(
            ft.Row([due_icon, due_text], spacing=14), padding=ft.Padding(left=14, top=12, right=14, bottom=12)
        ),
        tooltip="Due date",
        menu_position=ft.PopupMenuPosition.UNDER,
    )
    due_card = theme.card(due_menu, padding=0)

    def due_menu_items(has_due: bool) -> list[ft.PopupMenuItem]:
        today = date.today()
        next_monday = today + timedelta(days=7 - today.weekday())
        items = [
            ft.PopupMenuItem(
                content=ft.Text(f"Today ({today:%a})"), icon=ft.Icons.TODAY, on_click=lambda e: set_due(today)
            ),
            ft.PopupMenuItem(
                content=ft.Text(f"Tomorrow ({today + timedelta(days=1):%a})"),
                icon=ft.Icons.EVENT,
                on_click=lambda e: set_due(today + timedelta(days=1)),
            ),
            ft.PopupMenuItem(
                content=ft.Text(f"Next week ({next_monday:%a, %b} {next_monday.day})"),
                icon=ft.Icons.DATE_RANGE,
                on_click=lambda e: set_due(next_monday),
            ),
            ft.PopupMenuItem(content=ft.Text("Pick a date"), icon=ft.Icons.EDIT_CALENDAR, on_click=open_picker),
        ]
        if has_due:
            items.append(
                ft.PopupMenuItem(
                    content=ft.Text("Remove due date", color=theme.DANGER),
                    icon=ft.Icons.EVENT_BUSY,
                    on_click=lambda e: set_due(None),
                )
            )
        return items

    # -- Notes card --------------------------------------------------------------------

    def on_notes_focus(e: ft.ControlEvent) -> None:
        state["editing_notes"] = True

    def save_notes(e: ft.ControlEvent) -> None:
        state["editing_notes"] = False
        task = current()
        if task:
            controller.set_notes(task, notes_field.value or "")

    notes_field = ft.TextField(
        hint_text="Add note",
        border=ft.NoInputBorder(),
        multiline=True,
        min_lines=4,
        max_lines=14,
        text_size=14,
        on_focus=on_notes_focus,
        on_blur=save_notes,
    )
    notes_card = theme.card(notes_field, padding=ft.Padding(left=6, top=2, right=6, bottom=2))

    # -- Footer ------------------------------------------------------------------------

    def confirm_delete(e: ft.ControlEvent) -> None:
        task = current()
        if task is None:
            return

        def delete(e2: ft.ControlEvent) -> None:
            close_dialog(dialog)
            controller.delete_task(task)

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Delete task?"),
            content=ft.Text(f'"{task.title}" will be permanently deleted from Microsoft To Do.'),
            actions=[
                ft.TextButton("Cancel", on_click=lambda e: close_dialog(dialog)),
                ft.FilledButton(
                    "Delete task", on_click=delete, style=ft.ButtonStyle(bgcolor=theme.DANGER, color=theme.ON_DANGER)
                ),
            ],
        )
        page.show_dialog(dialog)

    footer_text = ft.Text("", size=12, color=theme.TEXT_SECONDARY, text_align=ft.TextAlign.CENTER, expand=True)
    footer = ft.Row(
        [
            ft.IconButton(
                icon=ft.Icons.LAST_PAGE,
                icon_color=theme.TEXT_SECONDARY,
                tooltip="Hide detail view",
                on_click=lambda e: controller.select_task(None),
            ),
            footer_text,
            ft.IconButton(
                icon=ft.Icons.DELETE_OUTLINE,
                icon_color=theme.TEXT_SECONDARY,
                tooltip="Delete task",
                on_click=confirm_delete,
            ),
        ],
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )

    # -- Refresh -----------------------------------------------------------------------

    def refresh() -> None:
        task = current()
        panel.visible = task is not None
        if task is None:
            state.update(uid=None, editing_title=False, editing_notes=False)
            return

        switched = task.local_uid != state["uid"]
        if switched:
            state.update(uid=task.local_uid, editing_title=False, editing_notes=False)
            new_step_field.value = ""

        title_check.selected = task.is_completed
        title_check.tooltip = "Mark as not completed" if task.is_completed else "Mark as completed"
        title_star.selected = task.is_important
        title_star.tooltip = "Remove importance" if task.is_important else "Mark as important"
        if switched or not state["editing_title"]:
            title_field.value = task.title
        title_field.text_style = ft.TextStyle(
            size=18,
            weight=ft.FontWeight.W_600,
            color=theme.TEXT_MUTED if task.is_completed else theme.TEXT,
            decoration=ft.TextDecoration.LINE_THROUGH if task.is_completed else ft.TextDecoration.NONE,
        )

        steps = controller.steps_for(task)
        steps_column.controls = [step_row(s) for s in steps]
        new_step_field.hint_text = "Next step" if steps else "Add step"

        if task.due_date:
            color = theme.due_color(task.due_date, task.is_completed)
            due_text.value, due_text.color, due_icon.color = f"Due {theme.friendly_date(task.due_date)}", color, color
        else:
            due_text.value, due_text.color, due_icon.color = "Add due date", theme.TEXT_SECONDARY, theme.TEXT_SECONDARY
        due_menu.items = due_menu_items(bool(task.due_date))

        if switched or not state["editing_notes"]:
            notes_field.value = task.notes or ""

        if task.is_completed and task.completed_at:
            footer_text.value = _timestamp_label("Completed", task.completed_at)
        else:
            footer_text.value = _timestamp_label("Created", task.created_at)

    panel = ft.Container(
        content=ft.Column(
            [
                ft.Column(
                    [title_card, ai_card, due_card, notes_card],
                    spacing=8,
                    scroll=ft.ScrollMode.AUTO,
                    expand=True,
                    horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
                ),
                ft.Divider(height=1, thickness=1, color=theme.BORDER),
                footer,
            ],
            spacing=4,
            expand=True,
        ),
        width=380,
        bgcolor=theme.DETAIL_BG,
        padding=ft.Padding(left=12, top=12, right=12, bottom=4),
        border=ft.Border(left=ft.BorderSide(1, theme.BORDER)),
        visible=False,
    )
    controller.subscribe(refresh)
    return panel
