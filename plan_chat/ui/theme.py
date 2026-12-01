"""Visual language modelled on Microsoft To Do (Fluent design), in light and dark.

Colors are theme roles, not fixed values: Flutter resolves each one from the light or dark
color scheme below, so switching themes - or following the OS in "system" mode - restyles
the whole app instantly without rebuilding any controls."""

from datetime import date, timedelta

import flet as ft

ACCENT = ft.Colors.PRIMARY
ON_ACCENT = ft.Colors.ON_PRIMARY
TOP_BAR_BG = ft.Colors.PRIMARY_CONTAINER
ON_TOP_BAR = ft.Colors.ON_PRIMARY_CONTAINER
SELECTED_BG = ft.Colors.SECONDARY_CONTAINER
ON_SELECTED = ft.Colors.ON_SECONDARY_CONTAINER
HOVER_BG = ft.Colors.SURFACE_CONTAINER_HIGH

SIDEBAR_BG = ft.Colors.SURFACE_CONTAINER_LOWEST
CONTENT_BG = ft.Colors.SURFACE_CONTAINER_LOW
DETAIL_BG = ft.Colors.SURFACE_CONTAINER
CARD_BG = ft.Colors.SURFACE
BORDER = ft.Colors.OUTLINE_VARIANT

TEXT = ft.Colors.ON_SURFACE
TEXT_SECONDARY = ft.Colors.ON_SURFACE_VARIANT
TEXT_MUTED = ft.Colors.OUTLINE
DANGER = ft.Colors.ERROR
ON_DANGER = ft.Colors.ON_ERROR
WARNING_BG = ft.Colors.TERTIARY_CONTAINER
ON_WARNING = ft.Colors.ON_TERTIARY_CONTAINER
TOAST_BG = ft.Colors.INVERSE_SURFACE
ON_TOAST = ft.Colors.ON_INVERSE_SURFACE

IMPORTANT_COLOR = ft.Colors.TERTIARY
PLANNED_COLOR = ft.Colors.SECONDARY

LIGHT_SCHEME = ft.ColorScheme(
    primary="#2564CF",
    on_primary="#FFFFFF",
    primary_container="#2564CF",
    on_primary_container="#FFFFFF",
    secondary="#107C41",
    on_secondary="#FFFFFF",
    secondary_container="#EFF6FC",
    on_secondary_container="#1A4EA8",
    tertiary="#C239B3",
    on_tertiary="#FFFFFF",
    tertiary_container="#FFF4CE",
    on_tertiary_container="#323130",
    error="#C50F1F",
    on_error="#FFFFFF",
    surface="#FFFFFF",
    on_surface="#323130",
    on_surface_variant="#605E5C",
    outline="#8A8886",
    outline_variant="#EDEBE9",
    surface_container_lowest="#FFFFFF",
    surface_container_low="#FAF9F8",
    surface_container="#F3F2F1",
    surface_container_high="#F5F5F5",
    surface_container_highest="#EDEBE9",
    inverse_surface="#323130",
    on_inverse_surface="#FFFFFF",
    shadow="#000000",
    surface_tint="#FFFFFF",
)

DARK_SCHEME = ft.ColorScheme(
    primary="#479EF5",
    on_primary="#0A1B2E",
    primary_container="#252423",
    on_primary_container="#F3F2F1",
    secondary="#54B054",
    on_secondary="#0B2010",
    secondary_container="#1F3A60",
    on_secondary_container="#D0E7F8",
    tertiary="#E87EDE",
    on_tertiary="#2E0A2B",
    tertiary_container="#433519",
    on_tertiary_container="#F3F2F1",
    error="#F1707B",
    on_error="#1B1A19",
    surface="#292827",
    on_surface="#F3F2F1",
    on_surface_variant="#C8C6C4",
    outline="#A19F9D",
    outline_variant="#3B3A39",
    surface_container_lowest="#1F1E1D",
    surface_container_low="#1B1A19",
    surface_container="#201F1E",
    surface_container_high="#323130",
    surface_container_highest="#3B3A39",
    inverse_surface="#F3F2F1",
    on_inverse_surface="#323130",
    shadow="#000000",
    surface_tint="#292827",
)

_THEME_MODES = {"system": ft.ThemeMode.SYSTEM, "light": ft.ThemeMode.LIGHT, "dark": ft.ThemeMode.DARK}

CARD_SHADOW = [
    ft.BoxShadow(blur_radius=3.6, offset=ft.Offset(0, 1.6), color=ft.Colors.with_opacity(0.13, "#000000")),
    ft.BoxShadow(blur_radius=0.9, offset=ft.Offset(0, 0.3), color=ft.Colors.with_opacity(0.11, "#000000")),
]


def window_brightness(mode: str, platform_brightness: ft.Brightness | None) -> ft.Brightness:
    """Light or dark for the window's title bar. The OS draws it (GTK on Linux), and it
    doesn't follow the app's theme on its own. On GNOME it doesn't follow the system's dark
    style either - that reaches GTK 4 apps, and the title bar is GTK 3 - so even "system"
    mode sets it explicitly, from what the OS reports."""
    if mode == "dark":
        return ft.Brightness.DARK
    if mode == "light":
        return ft.Brightness.LIGHT
    return platform_brightness or ft.Brightness.LIGHT


def reported_brightness(e: ft.Event) -> ft.Brightness | None:
    """The OS's light/dark from a platform-brightness-change event. Flet documents a
    `brightness` field on it, but Flet 1.1 delivers a plain Event with the value ("dark" or
    "light") in `data` - so accept either, and None if it's neither."""
    value = getattr(e, "brightness", None) or getattr(e, "data", None)
    if isinstance(value, ft.Brightness):
        return value
    try:
        return ft.Brightness(str(value).strip().lower())
    except ValueError:
        return None


def apply_theme(page: ft.Page, mode: str) -> None:
    """mode is "system" (follow the OS), "light" or "dark"."""
    page.theme = ft.Theme(color_scheme=LIGHT_SCHEME, use_material3=True)
    page.dark_theme = ft.Theme(color_scheme=DARK_SCHEME, use_material3=True)
    page.theme_mode = _THEME_MODES.get(mode, ft.ThemeMode.SYSTEM)
    page.bgcolor = CONTENT_BG
    page.window.brightness = window_brightness(mode, page.platform_brightness)


def card(content: ft.Control, *, padding: int | ft.Padding = 12, bgcolor: str = CARD_BG, **kwargs) -> ft.Container:
    return ft.Container(
        content=content,
        bgcolor=bgcolor,
        border_radius=4,
        shadow=CARD_SHADOW,
        padding=padding,
        **kwargs,
    )


def hoverable(container: ft.Container, base_bg: str, hover_bg: str = HOVER_BG) -> ft.Container:
    """Give a clickable container the subtle hover tint the real app uses."""

    def on_hover(e: ft.ControlEvent) -> None:
        container.bgcolor = hover_bg if e.data in (True, "true") else base_bg
        container.update()

    container.on_hover = on_hover
    return container


def circle_check(checked: bool, on_click, *, size: int = 22, tooltip: str | None = None) -> ft.IconButton:
    return ft.IconButton(
        icon=ft.Icons.RADIO_BUTTON_UNCHECKED,
        selected_icon=ft.Icons.CHECK_CIRCLE,
        selected=checked,
        icon_color=TEXT_SECONDARY,
        selected_icon_color=ACCENT,
        icon_size=size,
        tooltip=tooltip or ("Mark as not completed" if checked else "Mark as completed"),
        on_click=on_click,
    )


def star_button(important: bool, on_click, *, size: int = 20) -> ft.IconButton:
    return ft.IconButton(
        icon=ft.Icons.STAR_BORDER,
        selected_icon=ft.Icons.STAR,
        selected=important,
        icon_color=TEXT_SECONDARY,
        selected_icon_color=ACCENT,
        icon_size=size,
        tooltip="Remove importance" if important else "Mark as important",
        on_click=on_click,
    )


def friendly_date(iso_date: str, today: date | None = None) -> str:
    today = today or date.today()
    day = date.fromisoformat(iso_date)
    if day == today:
        return "Today"
    if day == today + timedelta(days=1):
        return "Tomorrow"
    if day == today - timedelta(days=1):
        return "Yesterday"
    label = f"{day:%a, %b} {day.day}"
    return label if day.year == today.year else f"{label}, {day.year}"


def due_color(iso_date: str, completed: bool, today: date | None = None) -> str:
    today = today or date.today()
    day = date.fromisoformat(iso_date)
    if completed:
        return TEXT_MUTED
    if day < today:
        return DANGER
    if day == today:
        return ACCENT
    return TEXT_SECONDARY


def initials(name: str) -> str:
    parts = [p for p in name.replace("@", " ").replace(".", " ").split() if p]
    return "".join(p[0] for p in parts[:2]).upper() or "?"
