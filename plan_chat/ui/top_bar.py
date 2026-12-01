import flet as ft

from plan_chat.ui import theme
from plan_chat.ui.controller import AppController

_SYNC_ICONS = {
    "idle": ft.Icons.CLOUD_DONE,
    "syncing": ft.Icons.SYNC,
    "error": ft.Icons.ERROR_OUTLINE,
    "signin": ft.Icons.ERROR_OUTLINE,
    "offline": ft.Icons.CLOUD_OFF,
}
_THEME_CHOICES = [
    ("system", "System default", ft.Icons.BRIGHTNESS_AUTO),
    ("light", "Light", ft.Icons.LIGHT_MODE_OUTLINED),
    ("dark", "Dark", ft.Icons.DARK_MODE_OUTLINED),
]


def build_top_bar(controller: AppController) -> ft.Control:
    shell = controller.shell
    fg = theme.ON_TOP_BAR

    search = ft.TextField(
        hint_text="Search",
        prefix_icon=ft.Icons.SEARCH,
        border=ft.OutlineInputBorder(border_radius=4, side=ft.BorderSide(0, ft.Colors.TRANSPARENT)),
        filled=True,
        fill_color=theme.HOVER_BG,
        height=34,
        text_size=14,
        content_padding=ft.Padding(left=8, top=0, right=8, bottom=0),
        on_change=lambda e: controller.search(e.control.value or ""),
    )

    sync_icon = ft.Icon(ft.Icons.CLOUD_DONE, color=fg, size=18)
    sync_text = ft.Text("", color=fg, size=12)
    sync_button = ft.IconButton(icon=ft.Icons.REFRESH, icon_color=fg, on_click=lambda e: controller.sync_or_sign_in())
    chat_button = ft.IconButton(
        icon=ft.Icons.AUTO_AWESOME, icon_color=fg, tooltip="AI planner", on_click=lambda e: controller.toggle_chat()
    )
    theme_menu = ft.PopupMenuButton(
        icon=ft.Icons.SETTINGS_OUTLINED, icon_color=fg, tooltip="Settings", menu_position=ft.PopupMenuPosition.UNDER
    )

    initials_text = ft.Text("", size=12, weight=ft.FontWeight.W_600, color=theme.ON_SELECTED)
    account_menu = ft.PopupMenuButton(
        content=ft.CircleAvatar(content=initials_text, radius=15, bgcolor=theme.SELECTED_BG),
        tooltip="Account",
        menu_position=ft.PopupMenuPosition.UNDER,
    )

    def settings_items() -> list[ft.PopupMenuItem]:
        items = [
            ft.PopupMenuItem(
                content=ft.Text("AI planner…"), icon=ft.Icons.AUTO_AWESOME, on_click=lambda e: shell.open_ai_settings()
            ),
            ft.PopupMenuItem(),
            ft.PopupMenuItem(content=ft.Text("Theme", weight=ft.FontWeight.W_600), disabled=True),
        ]
        for mode, label, icon in _THEME_CHOICES:
            items.append(
                ft.PopupMenuItem(
                    content=ft.Text(label),
                    icon=icon,
                    checked=shell.theme_mode == mode,
                    on_click=lambda e, mode=mode: shell.set_theme_mode(mode),
                )
            )
        return items

    def account_items(name: str, username: str) -> list[ft.PopupMenuItem]:
        items = [
            ft.PopupMenuItem(
                content=ft.Column(
                    [ft.Text(name, weight=ft.FontWeight.W_600), ft.Text(username, size=12, color=theme.TEXT_SECONDARY)],
                    spacing=0,
                    tight=True,
                ),
                disabled=True,
            ),
            ft.PopupMenuItem(),
        ]
        for account_id, other_username in shell.other_accounts():
            items.append(
                ft.PopupMenuItem(
                    content=ft.Text(f"Switch to {other_username}"),
                    icon=ft.Icons.SWITCH_ACCOUNT,
                    on_click=lambda e, account_id=account_id: shell.switch_account(account_id),
                )
            )
        items += [
            ft.PopupMenuItem(
                content=ft.Text("Add another account"),
                icon=ft.Icons.PERSON_ADD_ALT,
                on_click=lambda e: shell.add_account(),
            ),
            ft.PopupMenuItem(),
            ft.PopupMenuItem(
                content=ft.Text("Sign out"), icon=ft.Icons.LOGOUT, on_click=lambda e: shell.request_sign_out()
            ),
        ]
        return items

    def refresh() -> None:
        if controller.view.kind != "search" and search.value:
            search.value = ""  # picking a list ends the search, like the real app
        sync_icon.icon = _SYNC_ICONS[controller.sync_state]
        sync_text.value = controller.sync_label()
        sync_text.tooltip = controller.sync_detail or None
        sync_button.visible = controller.sync_state != "offline"
        sync_button.disabled = controller.sync_state == "syncing"
        needs_sign_in = controller.sync_state == "signin"
        sync_button.icon = ft.Icons.LOGIN if needs_sign_in else ft.Icons.REFRESH
        sync_button.tooltip = "Sign in again" if needs_sign_in else "Sync with Microsoft To Do"
        chat_button.selected = controller.chat_visible
        theme_menu.items = settings_items()

        label = controller.account_label()
        account_menu.visible = label is not None
        if label:
            name, username = label
            initials_text.value = theme.initials(name)
            account_menu.items = account_items(name, username)

    controller.subscribe(refresh)

    return ft.Container(
        bgcolor=theme.TOP_BAR_BG,
        height=48,
        padding=ft.Padding(left=4, top=0, right=12, bottom=0),
        content=ft.Row(
            [
                ft.IconButton(
                    icon=ft.Icons.MENU,
                    icon_color=fg,
                    tooltip="Show or hide lists",
                    on_click=lambda e: controller.toggle_sidebar(),
                ),
                ft.Text("Plan Chat", color=fg, size=16, weight=ft.FontWeight.W_600),
                ft.Container(ft.Container(search, width=440), expand=True, alignment=ft.Alignment.CENTER),
                ft.Row([sync_icon, sync_text], spacing=6),
                sync_button,
                chat_button,
                theme_menu,
                account_menu,
            ],
            spacing=4,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
    )
