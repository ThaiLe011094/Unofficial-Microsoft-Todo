from collections.abc import Callable

import flet as ft

from plan_chat.plan.models import FLAGGED_EMAILS_LIST
from plan_chat.ui import theme
from plan_chat.ui.controller import IMPORTANT, PLANNED, AppController, View
from plan_chat.ui.dialogs import close_dialog


def _nav_item(
    icon: str, label: str, count: int, selected: bool, on_click: Callable[[], None], icon_color: str = theme.ACCENT
) -> ft.Container:
    base_bg = theme.SELECTED_BG if selected else theme.SIDEBAR_BG
    item = ft.Container(
        content=ft.Row(
            [
                ft.Icon(icon, size=20, color=icon_color),
                ft.Text(
                    label,
                    expand=True,
                    size=14,
                    color=theme.TEXT,
                    weight=ft.FontWeight.W_600 if selected else ft.FontWeight.NORMAL,
                    max_lines=1,
                    overflow=ft.TextOverflow.ELLIPSIS,
                ),
                ft.Text(str(count) if count else "", size=12, color=theme.TEXT_SECONDARY),
            ],
            spacing=14,
        ),
        padding=ft.Padding(left=12, top=9, right=12, bottom=9),
        border_radius=4,
        bgcolor=base_bg,
        on_click=lambda e: on_click(),
    )
    return item if selected else theme.hoverable(item, base_bg)


def _open_new_list_dialog(controller: AppController) -> None:
    name_field = ft.TextField(label="List name", autofocus=True)

    def create(e: ft.ControlEvent) -> None:
        name = (name_field.value or "").strip()
        if name:
            close_dialog(dialog)
            controller.create_list(name)

    name_field.on_submit = create
    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Text("New list"),
        content=name_field,
        actions=[
            ft.TextButton("Cancel", on_click=lambda e: close_dialog(dialog)),
            ft.FilledButton("Create", on_click=create),
        ],
    )
    controller.page.show_dialog(dialog)


def build_list_sidebar(controller: AppController) -> ft.Control:
    store = controller.store
    items = ft.Column(spacing=2, scroll=ft.ScrollMode.AUTO, expand=True)

    def select_list(list_id: int) -> Callable[[], None]:
        return lambda: controller.select_view(View("list", list_id=list_id))

    def refresh() -> None:
        panel.visible = controller.sidebar_visible
        view = controller.view
        counts = store.incomplete_counts()
        smart = store.smart_counts()
        default = store.default_list()

        controls: list[ft.Control] = [
            _nav_item(
                ft.Icons.STAR_BORDER,
                "Important",
                smart["important"],
                view == IMPORTANT,
                lambda: controller.select_view(IMPORTANT),
                theme.IMPORTANT_COLOR,
            ),
            _nav_item(
                ft.Icons.CALENDAR_MONTH_OUTLINED,
                "Planned",
                smart["planned"],
                view == PLANNED,
                lambda: controller.select_view(PLANNED),
                theme.PLANNED_COLOR,
            ),
        ]
        if default is not None:
            controls.append(
                _nav_item(
                    ft.Icons.HOME_OUTLINED,
                    default.name,
                    counts.get(default.id, 0),
                    view.kind == "list" and view.list_id == default.id,
                    select_list(default.id),
                )
            )
        controls.append(ft.Divider(height=12, thickness=1, color=theme.BORDER))
        for plan_list in store.all_lists():
            if plan_list.is_default:
                continue
            icon = ft.Icons.OUTLINED_FLAG if plan_list.wellknown_list_name == FLAGGED_EMAILS_LIST else ft.Icons.LIST
            controls.append(
                _nav_item(
                    icon,
                    plan_list.name,
                    counts.get(plan_list.id, 0),
                    view.kind == "list" and view.list_id == plan_list.id,
                    select_list(plan_list.id),
                )
            )
        items.controls = controls

    new_list_button = theme.hoverable(
        ft.Container(
            content=ft.Row(
                [ft.Icon(ft.Icons.ADD, size=20, color=theme.ACCENT), ft.Text("New list", size=14, color=theme.ACCENT)],
                spacing=14,
            ),
            padding=ft.Padding(left=12, top=10, right=12, bottom=10),
            border_radius=4,
            bgcolor=theme.SIDEBAR_BG,
            on_click=lambda e: _open_new_list_dialog(controller),
        ),
        theme.SIDEBAR_BG,
    )

    panel = ft.Container(
        content=ft.Column([items, ft.Divider(height=1, thickness=1, color=theme.BORDER), new_list_button], spacing=4),
        width=280,
        bgcolor=theme.SIDEBAR_BG,
        padding=ft.Padding(left=8, top=12, right=8, bottom=8),
        border=ft.Border(right=ft.BorderSide(1, theme.BORDER)),
    )
    controller.subscribe(refresh)
    return panel
