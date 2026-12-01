from collections.abc import Callable

import flet as ft

from plan_chat.chat.history import ChatMessage, PendingDeletes
from plan_chat.chat.rewind import UndoRecord
from plan_chat.llm.client import LLMError
from plan_chat.ui import theme
from plan_chat.ui.controller import AppController
from plan_chat.ui.dialogs import close_dialog

_SUGGESTIONS_WITH_TASK = [
    "Break this task into steps",
    "What's the best first step?",
    "Estimate how long this will take",
]
_SUGGESTIONS = ["What should I focus on today?", "Help me plan my study week", "Which open tasks are overdue?"]
_HISTORY_SHOWN = 50
_CHANGES_LISTED = 8


def _bubble(content: ft.Control, bgcolor: str) -> ft.Container:
    return ft.Container(
        content,
        bgcolor=bgcolor,
        border_radius=12,
        padding=ft.Padding(left=12, top=8, right=12, bottom=8),
        max_width=300,
    )


def _reply_row(role: str, text: str) -> ft.Control:
    if role == "notice":
        bubble = _bubble(ft.Text(text, color=theme.ON_WARNING, size=13, selectable=True), theme.WARNING_BG)
    else:
        bubble = _bubble(
            ft.Markdown(text, selectable=True, extension_set=ft.MarkdownExtensionSet.GITHUB_WEB), theme.DETAIL_BG
        )
    return ft.Row([bubble], alignment=ft.MainAxisAlignment.START)


def _user_text(text: str) -> ft.Control:
    return _bubble(ft.Text(text, color=theme.ON_ACCENT, size=14, selectable=True), theme.ACCENT)


def _input_border() -> dict:
    return {
        ft.ControlState.DEFAULT: ft.OutlineInputBorder(border_radius=8, side=ft.BorderSide(1, theme.BORDER)),
        ft.ControlState.FOCUSED: ft.OutlineInputBorder(border_radius=8, side=ft.BorderSide(2, theme.ACCENT)),
    }


def build_chat_panel(controller: AppController) -> ft.Control:
    orchestrator = controller.orchestrator
    page = controller.page
    state: dict = {"busy": False, "editing": None, "rows": {}}  # rows: message id -> index in the list

    messages = ft.ListView(
        expand=True, spacing=10, auto_scroll=True, padding=ft.Padding(left=12, top=8, right=12, bottom=8)
    )
    busy_label = ft.Text("Thinking…", size=12, color=theme.TEXT_SECONDARY)
    thinking = ft.Row(
        [ft.ProgressRing(width=14, height=14, stroke_width=2, color=theme.ACCENT), busy_label],
        spacing=8,
        visible=False,
    )
    suggestions = ft.Column(spacing=6)

    focus_text = ft.Text("", size=12, color=theme.ACCENT, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS, expand=True)
    focus_chip = ft.Container(
        ft.Row(
            [
                ft.Icon(ft.Icons.TASK_ALT, size=14, color=theme.ACCENT),
                focus_text,
                ft.IconButton(
                    icon=ft.Icons.CLOSE,
                    icon_size=14,
                    icon_color=theme.ACCENT,
                    tooltip="Stop discussing this task",
                    on_click=lambda e: controller.select_task(None),
                ),
            ],
            spacing=6,
            vertical_alignment=ft.CrossAxisAlignment.CENTER,
        ),
        bgcolor=theme.SELECTED_BG,
        border_radius=14,
        padding=ft.Padding(left=10, top=0, right=0, bottom=0),
        margin=ft.Margin(left=12, top=0, right=12, bottom=6),
    )

    input_field = ft.TextField(
        hint_text="Ask the AI planner…",
        multiline=True,
        shift_enter=True,
        min_lines=1,
        max_lines=5,
        expand=True,
        text_size=14,
        border=_input_border(),
        on_submit=lambda e: send(input_field.value or ""),
    )
    send_button = ft.IconButton(
        icon=ft.Icons.SEND_ROUNDED,
        icon_color=theme.ACCENT,
        tooltip="Send",
        on_click=lambda e: send(input_field.value or ""),
    )

    # -- Rendering ---------------------------------------------------------------------

    def user_row(message: ChatMessage) -> ft.Control:
        edit_button = ft.IconButton(
            icon=ft.Icons.EDIT_OUTLINED,
            icon_size=16,
            icon_color=theme.TEXT_MUTED,
            tooltip="Edit and resend from here",
            visible=False,
            on_click=lambda e: start_edit(message),
        )

        def on_hover(e: ft.ControlEvent) -> None:
            show = e.data in (True, "true") and not state["busy"] and state["editing"] is None
            if edit_button.visible != show:
                edit_button.visible = show
                edit_button.update()

        # A fixed slot, so the button appearing on hover doesn't shift the conversation.
        slot = ft.Container(edit_button, width=32, height=32)
        return ft.Container(
            ft.Row(
                [slot, _user_text(message.content)],
                alignment=ft.MainAxisAlignment.END,
                vertical_alignment=ft.CrossAxisAlignment.CENTER,
                spacing=2,
            ),
            on_hover=on_hover,
        )

    def editor_row(message: ChatMessage) -> ft.Control:
        field = ft.TextField(
            value=message.content,
            multiline=True,
            shift_enter=True,
            min_lines=1,
            max_lines=8,
            autofocus=True,
            text_size=14,
            border=_input_border(),
            on_submit=lambda e: submit_edit(message, field.value or ""),
        )
        return ft.Container(
            ft.Column(
                [
                    field,
                    ft.Row(
                        [
                            ft.TextButton("Cancel", on_click=lambda e: cancel_edit(message)),
                            ft.FilledButton(
                                "Send",
                                icon=ft.Icons.SEND_ROUNDED,
                                on_click=lambda e: submit_edit(message, field.value or ""),
                            ),
                        ],
                        alignment=ft.MainAxisAlignment.END,
                    ),
                ],
                spacing=6,
                tight=True,
                horizontal_alignment=ft.CrossAxisAlignment.STRETCH,
            ),
            bgcolor=theme.SELECTED_BG,
            border_radius=12,
            padding=8,
        )

    def delete_card(pending: PendingDeletes) -> ft.Control:
        """What an AI reply wants to delete, with the user's choice - nothing is deleted until
        they press Delete."""

        def answer(confirm: bool) -> None:
            if state["busy"]:
                return
            set_busy(True, "Deleting…" if confirm else "Keeping them…")
            page.update()

            def done() -> None:
                set_busy(False)
                render_messages()

            controller.resolve_ai_deletes(pending.reply_id, confirm, then=done)

        count = len(pending.descriptions)
        items = [
            ft.Row(
                [ft.Text("•", size=13), ft.Text(d, size=13, expand=True)],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.START,
            )
            for d in pending.descriptions
        ]
        card = ft.Container(
            ft.Column(
                [
                    ft.Row(
                        [
                            ft.Icon(ft.Icons.DELETE_OUTLINE, size=18, color=theme.DANGER),
                            ft.Text(
                                "Delete this?" if count == 1 else f"Delete these {count}?",
                                size=14,
                                weight=ft.FontWeight.W_600,
                                color=theme.TEXT,
                            ),
                        ],
                        spacing=6,
                    ),
                    *items,
                    ft.Row(
                        [
                            ft.TextButton("Keep", on_click=lambda e: answer(False)),
                            ft.FilledButton(
                                "Delete",
                                on_click=lambda e: answer(True),
                                style=ft.ButtonStyle(bgcolor=theme.DANGER, color=theme.ON_DANGER),
                            ),
                        ],
                        alignment=ft.MainAxisAlignment.END,
                    ),
                ],
                spacing=6,
                tight=True,
            ),
            bgcolor=theme.CARD_BG,
            border=ft.Border.all(1, theme.BORDER),
            border_radius=12,
            padding=ft.Padding(left=12, top=10, right=8, bottom=4),
            max_width=300,
        )
        return ft.Row([card], alignment=ft.MainAxisAlignment.START)

    def render_messages(notice: str | None = None) -> None:
        """Show the stored conversation (the source of truth), plus an optional one-off notice."""
        rows: list[ft.Control] = []
        state["rows"] = {}
        pending = orchestrator.history.pending_deletes()
        for message in orchestrator.history.messages(_HISTORY_SHOWN):
            if message.role == "user":
                state["rows"][message.id] = len(rows)
                rows.append(editor_row(message) if state["editing"] == message.id else user_row(message))
            else:
                rows.append(_reply_row(message.role, message.content))
                if message.id in pending:
                    rows.append(delete_card(pending[message.id]))
        if notice:
            rows.append(_reply_row("notice", notice))
        messages.controls = rows

    def replace_row(message: ChatMessage, control: ft.Control) -> None:
        index = state["rows"].get(message.id)
        if index is not None:
            messages.controls[index] = control

    # -- Sending -----------------------------------------------------------------------

    def set_busy(value: bool, label: str = "Thinking…") -> None:
        state["busy"] = value
        busy_label.value = label
        thinking.visible = value
        send_button.disabled = value

    def show_pending(text: str) -> None:
        """The message as sent, until the reply comes back with its id (making it editable)."""
        messages.auto_scroll = True
        messages.controls.append(ft.Row([_user_text(text)], alignment=ft.MainAxisAlignment.END))

    def send(text: str, *, shown: bool = False) -> None:
        text = text.strip()
        if not text or state["busy"]:
            return
        input_field.value = ""
        if not shown:
            show_pending(text)
        set_busy(True)
        page.update()

        def done(_result) -> None:
            render_messages()  # now with ids, so the new message can be edited too
            set_busy(False)

        def failed(exc: Exception) -> None:
            # The message is saved, so it can still be edited and resent.
            render_messages(notice=str(exc) if isinstance(exc, LLMError) else f"Something went wrong: {exc}")
            set_busy(False)

        controller.run_in_background(lambda: orchestrator.handle_user_message(text), on_done=done, on_error=failed)

    # -- Editing an earlier message ------------------------------------------------------

    def start_edit(message: ChatMessage) -> None:
        if state["busy"] or state["editing"] is not None:
            return
        state["editing"] = message.id
        messages.auto_scroll = False  # stay on the message being edited
        replace_row(message, editor_row(message))
        page.update()

    def cancel_edit(message: ChatMessage) -> None:
        state["editing"] = None
        replace_row(message, user_row(message))
        page.update()

    def submit_edit(message: ChatMessage, text: str) -> None:
        text = text.strip()
        if not text or state["busy"]:
            return
        records = orchestrator.changes_since(message.id)

        def resend(undo: bool) -> None:
            state["editing"] = None
            orchestrator.rewind(message.id)
            render_messages()
            if not undo:
                send(text)
                return
            # Undo first (and let it sync), so the AI answers seeing the restored tasks.
            show_pending(text)
            set_busy(True, "Undoing earlier changes…")
            page.update()

            def undone(succeeded: bool) -> None:
                set_busy(False)
                if succeeded:
                    send(text, shown=True)
                else:
                    render_messages()  # take the unsent message back out of the chat...
                    input_field.value = text  # ...and leave it here for the user to decide
                    page.update()

            controller.undo_ai_changes(records, then=undone)

        if records:
            confirm_changes(records, on_keep=lambda: resend(False), on_undo=lambda: resend(True))
        else:
            resend(False)

    def confirm_changes(records: list[UndoRecord], on_keep: Callable[[], None], on_undo: Callable[[], None]) -> None:
        lines: list[ft.Control] = [ft.Text("The replies you're replacing made these changes in Microsoft To Do:")]
        lines += [
            ft.Row(
                [ft.Text("•", size=13), ft.Text(r.description, size=13, expand=True)],
                spacing=8,
                vertical_alignment=ft.CrossAxisAlignment.START,
            )
            for r in records[:_CHANGES_LISTED]
        ]
        if len(records) > _CHANGES_LISTED:
            lines.append(ft.Text(f"…and {len(records) - _CHANGES_LISTED} more", size=13, color=theme.TEXT_SECONDARY))
        lines.append(
            ft.Text("Anything you've changed since stays as it is either way.", size=12, color=theme.TEXT_SECONDARY)
        )

        def choose(action: Callable[[], None]) -> None:
            close_dialog(dialog)
            action()

        dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Undo those changes too?"),
            content=ft.Column(lines, tight=True, spacing=6, width=420, scroll=ft.ScrollMode.AUTO),
            actions=[
                ft.TextButton("Cancel", on_click=lambda e: close_dialog(dialog)),
                ft.TextButton("Keep changes", on_click=lambda e: choose(on_keep)),
                ft.FilledButton("Undo changes", on_click=lambda e: choose(on_undo)),
            ],
        )
        page.show_dialog(dialog)

    def new_chat(e: ft.ControlEvent) -> None:
        if state["busy"]:
            return
        orchestrator.reset_conversation()
        state["editing"] = None
        render_messages()
        controller.refresh()

    def suggestion_chip(text: str) -> ft.Control:
        return theme.hoverable(
            ft.Container(
                ft.Text(text, size=13, color=theme.ACCENT),
                border=ft.Border.all(1, theme.BORDER),
                border_radius=16,
                padding=ft.Padding(left=12, top=6, right=12, bottom=6),
                bgcolor=theme.CARD_BG,
                on_click=lambda e: send(text),
            ),
            theme.CARD_BG,
        )

    render_messages()
    controller.register_chat(send)

    provider_text = ft.Text("", size=12, color=theme.TEXT_SECONDARY, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
    provider_chip = theme.hoverable(
        ft.Container(
            ft.Row(
                [provider_text, ft.Icon(ft.Icons.ARROW_DROP_DOWN, size=18, color=theme.TEXT_SECONDARY)],
                spacing=0,
                tight=True,
            ),
            padding=ft.Padding(left=8, top=2, right=2, bottom=2),
            border_radius=12,
            bgcolor=theme.CARD_BG,
            tooltip="Choose the AI provider and model",
            on_click=lambda e: controller.shell.open_ai_settings(),
        ),
        theme.CARD_BG,
    )

    def refresh() -> None:
        panel.visible = controller.chat_visible
        provider_text.value = controller.shell.ai_label()
        task = controller.selected_task()
        focus_chip.visible = task is not None
        focus_text.value = f"Discussing: {task.title}" if task else ""
        suggestions.visible = not messages.controls and not state["busy"]
        suggestions.controls = [suggestion_chip(s) for s in (_SUGGESTIONS_WITH_TASK if task else _SUGGESTIONS)]

    header = ft.Row(
        [
            ft.Icon(ft.Icons.AUTO_AWESOME, color=theme.ACCENT, size=20),
            ft.Column(
                [ft.Text("AI Planner", size=16, weight=ft.FontWeight.W_600, color=theme.TEXT), provider_chip],
                spacing=0,
                tight=True,
                expand=True,
            ),
            ft.IconButton(
                icon=ft.Icons.ADD_COMMENT_OUTLINED,
                icon_color=theme.TEXT_SECONDARY,
                tooltip="New chat",
                on_click=new_chat,
            ),
            ft.IconButton(
                icon=ft.Icons.CLOSE,
                icon_color=theme.TEXT_SECONDARY,
                tooltip="Hide AI planner",
                on_click=lambda e: controller.toggle_chat(),
            ),
        ],
        spacing=8,
        vertical_alignment=ft.CrossAxisAlignment.CENTER,
    )

    panel = ft.Container(
        content=ft.Column(
            [
                ft.Container(header, padding=ft.Padding(left=16, top=8, right=4, bottom=4)),
                ft.Divider(height=1, thickness=1, color=theme.BORDER),
                messages,
                ft.Container(suggestions, padding=ft.Padding(left=12, top=0, right=12, bottom=8)),
                ft.Container(thinking, padding=ft.Padding(left=16, top=0, right=12, bottom=6)),
                focus_chip,
                ft.Container(
                    ft.Row([input_field, send_button], spacing=4),
                    padding=ft.Padding(left=12, top=0, right=8, bottom=12),
                ),
            ],
            spacing=0,
            expand=True,
        ),
        width=380,
        bgcolor=theme.CARD_BG,
        border=ft.Border(left=ft.BorderSide(1, theme.BORDER)),
    )
    controller.subscribe(refresh)
    return panel
