from collections.abc import Callable

import flet as ft

from plan_chat.ui import theme


def build_sign_in_screen(on_sign_in: Callable[[], None]) -> ft.Control:
    return ft.Container(
        content=ft.Column(
            [
                ft.Icon(ft.Icons.TASK_ALT, size=64, color=theme.ACCENT),
                ft.Text("Plan Chat", size=28, weight=ft.FontWeight.W_700, color=theme.TEXT),
                ft.Text("Your Microsoft To Do, with an AI planner built in.", size=15, color=theme.TEXT_SECONDARY),
                ft.Container(height=12),
                ft.FilledButton("Sign in with Microsoft", icon=ft.Icons.LOGIN, on_click=lambda e: on_sign_in()),
                ft.Text(
                    "You'll get a short code to enter on Microsoft's sign-in page.",
                    size=12,
                    color=theme.TEXT_MUTED,
                ),
            ],
            horizontal_alignment=ft.CrossAxisAlignment.CENTER,
            alignment=ft.MainAxisAlignment.CENTER,
            spacing=8,
            tight=True,
        ),
        alignment=ft.Alignment.CENTER,
        expand=True,
        bgcolor=theme.CONTENT_BG,
    )


def device_code_dialog(
    flow: dict,
    *,
    on_open_page: Callable[[], None],
    on_copy_code: Callable[[], None],
    on_cancel: Callable[[], None],
    heading: str = "Sign in to Microsoft To Do",
) -> ft.AlertDialog:
    return ft.AlertDialog(
        modal=True,
        title=ft.Text(heading),
        content=ft.Column(
            [
                ft.Text("1. Open Microsoft's sign-in page", weight=ft.FontWeight.W_600),
                ft.OutlinedButton("Open sign-in page", icon=ft.Icons.OPEN_IN_NEW, on_click=lambda e: on_open_page()),
                ft.Text(flow["verification_uri"], size=12, color=theme.TEXT_SECONDARY, selectable=True),
                ft.Container(height=4),
                ft.Text("2. Enter this code", weight=ft.FontWeight.W_600),
                ft.Row(
                    [
                        ft.Text(
                            flow["user_code"],
                            size=26,
                            weight=ft.FontWeight.W_700,
                            selectable=True,
                            font_family="monospace",
                        ),
                        ft.IconButton(
                            icon=ft.Icons.CONTENT_COPY, tooltip="Copy code", on_click=lambda e: on_copy_code()
                        ),
                    ],
                    spacing=8,
                ),
                ft.Container(height=4),
                ft.Row(
                    [
                        ft.ProgressRing(width=14, height=14, stroke_width=2, color=theme.ACCENT),
                        ft.Text("Waiting for you to finish signing in…", size=13, color=theme.TEXT_SECONDARY),
                    ],
                    spacing=8,
                ),
                ft.Text(
                    'To use a different account, choose "Use another account" on that page.',
                    size=12,
                    color=theme.TEXT_MUTED,
                ),
            ],
            tight=True,
            spacing=6,
            width=380,
        ),
        actions=[ft.TextButton("Cancel", on_click=lambda e: on_cancel())],
    )
