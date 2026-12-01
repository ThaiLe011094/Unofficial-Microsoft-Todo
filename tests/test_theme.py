from types import SimpleNamespace

import flet as ft

from plan_chat.ui import theme


class FakePage:
    theme = dark_theme = theme_mode = bgcolor = None

    def __init__(self, platform_brightness=ft.Brightness.LIGHT):
        self.platform_brightness = platform_brightness
        self.window = SimpleNamespace(brightness=None)


def test_theme_modes_map_to_flet():
    page = FakePage()
    for mode, expected in (("system", ft.ThemeMode.SYSTEM), ("light", ft.ThemeMode.LIGHT), ("dark", ft.ThemeMode.DARK)):
        theme.apply_theme(page, mode)
        assert page.theme_mode == expected
    assert page.theme.color_scheme is theme.LIGHT_SCHEME
    assert page.dark_theme.color_scheme is theme.DARK_SCHEME


def test_unknown_mode_falls_back_to_system():
    page = FakePage()
    theme.apply_theme(page, "neon")
    assert page.theme_mode == ft.ThemeMode.SYSTEM


def test_both_schemes_define_every_role_the_ui_uses():
    roles = [
        "primary",
        "on_primary",
        "primary_container",
        "on_primary_container",
        "secondary",
        "secondary_container",
        "on_secondary_container",
        "tertiary",
        "tertiary_container",
        "on_tertiary_container",
        "error",
        "on_error",
        "surface",
        "on_surface",
        "on_surface_variant",
        "outline",
        "outline_variant",
        "surface_container_lowest",
        "surface_container_low",
        "surface_container",
        "surface_container_high",
        "inverse_surface",
        "on_inverse_surface",
    ]
    for scheme in (theme.LIGHT_SCHEME, theme.DARK_SCHEME):
        assert [r for r in roles if getattr(scheme, r) is None] == []


def test_the_title_bar_matches_the_chosen_theme():
    # The OS draws the title bar and doesn't follow the app's theme by itself.
    page = FakePage(platform_brightness=ft.Brightness.LIGHT)
    theme.apply_theme(page, "dark")
    assert page.window.brightness == ft.Brightness.DARK
    theme.apply_theme(page, "light")
    assert page.window.brightness == ft.Brightness.LIGHT


def test_in_system_mode_the_title_bar_follows_the_os():
    # On GNOME the GTK 3 title bar ignores the system's dark style unless told.
    page = FakePage(platform_brightness=ft.Brightness.DARK)
    theme.apply_theme(page, "system")
    assert page.window.brightness == ft.Brightness.DARK
    assert theme.window_brightness("system", None) == ft.Brightness.LIGHT  # OS didn't say


def _os_theme_event(data):
    """What Flet 1.1 actually delivers to on_platform_brightness_change: a plain Event."""
    return ft.Event(name="platform_brightness_change", data=data, control=None)


def test_reads_the_os_brightness_from_the_event_flet_actually_sends():
    assert theme.reported_brightness(_os_theme_event("dark")) == ft.Brightness.DARK
    assert theme.reported_brightness(_os_theme_event("light")) == ft.Brightness.LIGHT
    assert theme.reported_brightness(SimpleNamespace(brightness=ft.Brightness.DARK)) == ft.Brightness.DARK
    assert theme.reported_brightness(_os_theme_event("sepia")) is None
    assert theme.reported_brightness(_os_theme_event(None)) is None


def _shell(mode: str, platform=ft.Brightness.DARK):
    page = SimpleNamespace(window=SimpleNamespace(brightness=None), platform_brightness=platform, update=lambda: None)
    return SimpleNamespace(settings=SimpleNamespace(theme_mode=mode), page=page)


def test_an_os_theme_change_updates_the_title_bar_in_system_mode():
    from plan_chat.ui.app_shell import App

    shell = _shell("system")
    App._on_platform_brightness_change(shell, _os_theme_event("dark"))
    assert shell.page.window.brightness == ft.Brightness.DARK
    App._on_platform_brightness_change(shell, _os_theme_event("light"))
    assert shell.page.window.brightness == ft.Brightness.LIGHT

    shell = _shell("system", platform=ft.Brightness.DARK)
    App._on_platform_brightness_change(shell, _os_theme_event(None))  # unreadable: ask the page
    assert shell.page.window.brightness == ft.Brightness.DARK


def test_an_os_theme_change_leaves_a_chosen_theme_alone():
    from plan_chat.ui.app_shell import App

    shell = _shell("light")
    App._on_platform_brightness_change(shell, _os_theme_event("dark"))
    assert shell.page.window.brightness is None
