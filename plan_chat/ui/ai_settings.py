from collections.abc import Callable

import flet as ft

from plan_chat.config import LM_STUDIO_BASE_URL
from plan_chat.llm.client import LLMError, create_client
from plan_chat.llm.providers import PROVIDERS, Provider
from plan_chat.llm.secrets import ApiKeyStore
from plan_chat.settings import AppSettings
from plan_chat.ui import background, theme
from plan_chat.ui.dialogs import close_dialog

_TEST_PROMPT = [{"role": "user", "content": "Reply with just the word OK."}]


def open_ai_settings_dialog(
    page: ft.Page,
    settings: AppSettings,
    key_store: ApiKeyStore,
    *,
    on_saved: Callable[[str, str, str], None],
    launch_url: Callable[[str], None],
) -> None:
    page.show_dialog(build_ai_settings_dialog(page, settings, key_store, on_saved=on_saved, launch_url=launch_url))


def build_ai_settings_dialog(
    page: ft.Page,
    settings: AppSettings,
    key_store: ApiKeyStore,
    *,
    on_saved: Callable[[str, str, str], None],
    launch_url: Callable[[str], None],
) -> ft.AlertDialog:
    """on_saved(provider_id, model, lmstudio_url) runs after any new API key is stored."""
    models = {pid: settings.ai_model(pid) for pid in PROVIDERS}
    state = {"provider": PROVIDERS[settings.ai_provider]}

    provider_dropdown = ft.Dropdown(
        label="AI provider",
        value=settings.ai_provider,
        options=[ft.DropdownOption(key=p.id, text=p.name) for p in PROVIDERS.values()],
        width=440,
    )
    model_field = ft.TextField(label="Model", width=440, dense=True)
    available_models = ft.Dropdown(label="Available models", width=440, visible=False, enable_filter=True)
    load_models_button = ft.TextButton("Load available models", icon=ft.Icons.REFRESH)

    url_field = ft.TextField(
        label="LM Studio server URL", value=settings.lmstudio_url or LM_STUDIO_BASE_URL, width=440, dense=True
    )
    key_field = ft.TextField(label="API key", password=True, can_reveal_password=True, width=440, dense=True)
    key_status = ft.Text("", size=12, color=theme.TEXT_SECONDARY)
    remove_key_button = ft.TextButton("Remove saved key", icon=ft.Icons.DELETE_OUTLINE, visible=False)
    get_key_button = ft.TextButton("Get an API key", icon=ft.Icons.OPEN_IN_NEW)
    privacy_note = ft.Text("", size=12, color=theme.TEXT_SECONDARY)

    test_spinner = ft.ProgressRing(width=14, height=14, stroke_width=2, visible=False)
    test_result = ft.Text("", size=12, expand=True)
    test_button = ft.OutlinedButton("Test connection", icon=ft.Icons.NETWORK_CHECK)
    save_button = ft.FilledButton("Save")

    def provider() -> Provider:
        return state["provider"]

    def form_client(key: str | None):
        p = provider()
        base_url = ((url_field.value or "").strip() or None) if p.is_local else None
        return create_client(p, (model_field.value or "").strip(), lambda: key, base_url=base_url)

    def key_for_test() -> str | None:
        return (key_field.value or "").strip() or key_store.get(provider())

    # -- Provider-specific view --------------------------------------------------------

    def show_key_status(result: tuple[bool, tuple[str, str] | None]) -> None:
        saved, env = result
        if saved:
            key_status.value = f"A key is saved in {key_store.location}. Leave the field empty to keep it."
        elif env:
            key_status.value = f"Using {env[0]} from your environment. Enter a key to save one instead."
        else:
            key_status.value = f"No key yet. It will be saved in {key_store.location}."
        remove_key_button.visible = saved
        page.update()

    def render_provider() -> None:
        p = provider()
        model_field.value = models[p.id]
        model_field.helper = (
            "Leave empty to use the model loaded in LM Studio"
            if p.is_local
            else f"Default: {p.default_model} - or load the list of models available to your key"
        )
        available_models.visible = False
        available_models.options = []
        url_field.visible = p.is_local
        for control in (key_field, key_status, get_key_button):
            control.visible = p.needs_api_key
        remove_key_button.visible = False
        key_field.value = ""
        test_result.value = ""
        if p.is_local:
            privacy_note.value = "Runs on this computer - your tasks and chats never leave it."
        else:
            privacy_note.value = (
                f"When you chat, your open tasks, the task you have open and this conversation are sent to "
                f"{p.name}. Their API is billed to your account."
            )
            key_status.value = "Checking for a saved key…"
            background.run_in_background(
                page, lambda: (key_store.saved_key(p) is not None, key_store.env_key(p)), on_done=show_key_status
            )
        page.update()

    def on_provider_selected(e: ft.ControlEvent) -> None:
        models[provider().id] = (model_field.value or "").strip()
        state["provider"] = PROVIDERS[provider_dropdown.value]
        render_provider()

    # -- Actions -----------------------------------------------------------------------

    def run_check(label: str, work: Callable[[], object], on_done: Callable[[object], None]) -> None:
        test_spinner.visible = True
        test_result.value, test_result.color = label, theme.TEXT_SECONDARY
        test_button.disabled = load_models_button.disabled = True
        page.update()

        def finish() -> None:
            test_spinner.visible = False
            test_button.disabled = load_models_button.disabled = False

        def done(result: object) -> None:
            finish()
            on_done(result)
            page.update()

        def failed(exc: Exception) -> None:
            finish()
            test_result.value = str(exc) if isinstance(exc, LLMError) else f"Something went wrong: {exc}"
            test_result.color = theme.DANGER
            page.update()

        background.run_in_background(page, work, on_done=done, on_error=failed)

    def with_client(action: Callable) -> Callable[[], object]:
        def work() -> object:
            client = form_client(key_for_test())
            try:
                return action(client)
            finally:
                client.close()

        return work

    def test_connection(e: ft.ControlEvent) -> None:
        def show(reply: object) -> None:
            test_result.value = (
                f"Connected - {provider().short_name} replied: {str(reply).strip()[:60] or '(empty reply)'}"
            )
            test_result.color = theme.PLANNED_COLOR

        run_check("Contacting the AI…", with_client(lambda client: client.chat(_TEST_PROMPT)), show)

    def load_models(e: ft.ControlEvent) -> None:
        def show(found: object) -> None:
            names = list(found)
            available_models.options = [ft.DropdownOption(key=m, text=m) for m in names]
            available_models.visible = bool(names)
            test_result.value = f"Found {len(names)} models - pick one below." if names else "No chat models found."
            test_result.color = theme.TEXT_SECONDARY

        run_check("Loading models…", with_client(lambda client: client.list_models()), show)

    def on_model_picked(e: ft.ControlEvent) -> None:
        model_field.value = available_models.value
        page.update()

    def remove_key(e: ft.ControlEvent) -> None:
        p = provider()
        background.run_in_background(page, lambda: key_store.delete(p), on_done=lambda _: render_provider())

    def save(e: ft.ControlEvent) -> None:
        p = provider()
        new_key = (key_field.value or "").strip()
        model = (model_field.value or "").strip()
        url = (url_field.value or "").strip()
        save_button.disabled = True
        page.update()

        def done(_: object) -> None:
            close_dialog(dialog)
            on_saved(p.id, model, url if url != LM_STUDIO_BASE_URL else "")

        def failed(exc: Exception) -> None:
            save_button.disabled = False
            test_result.value, test_result.color = f"Couldn't save the API key: {exc}", theme.DANGER
            page.update()

        background.run_in_background(
            page, lambda: key_store.save(p, new_key) if new_key else None, on_done=done, on_error=failed
        )

    provider_dropdown.on_select = on_provider_selected
    available_models.on_select = on_model_picked
    load_models_button.on_click = load_models
    test_button.on_click = test_connection
    remove_key_button.on_click = remove_key
    get_key_button.on_click = lambda e: launch_url(provider().key_url)
    save_button.on_click = save

    dialog = ft.AlertDialog(
        modal=True,
        title=ft.Row([ft.Icon(ft.Icons.AUTO_AWESOME, color=theme.ACCENT), ft.Text("AI planner")], spacing=10),
        content=ft.Column(
            [
                provider_dropdown,
                privacy_note,
                url_field,
                key_field,
                key_status,
                ft.Row([get_key_button, remove_key_button], spacing=0),
                model_field,
                load_models_button,
                available_models,
                ft.Row([test_button, test_spinner, test_result], spacing=10),
            ],
            tight=True,
            spacing=10,
            width=460,
            scroll=ft.ScrollMode.AUTO,
        ),
        actions=[ft.TextButton("Cancel", on_click=lambda e: close_dialog(dialog)), save_button],
    )
    render_provider()
    return dialog
