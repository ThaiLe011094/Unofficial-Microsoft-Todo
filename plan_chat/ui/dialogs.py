import flet as ft


def close_dialog(dialog: ft.DialogControl) -> None:
    """Close this specific dialog. page.pop_dialog() closes whatever is on top of the
    dialog stack - which can be a snack bar that appeared after this dialog opened."""
    if dialog.open:
        dialog.open = False
        dialog.update()
