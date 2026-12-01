# Contributing to Plan Chat

Thanks for helping! Bug reports, ideas, docs and code are all welcome.

- [Ways to help](#ways-to-help)
- [Setting up](#setting-up)
- [Making a change](#making-a-change)
- [Guidelines](#guidelines)
- [Common changes](#common-changes)
- [Releasing](#releasing)

By taking part, you agree to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Ways to help

- **Report a bug** or **suggest a feature**:
  [open an issue](https://github.com/ThaiLe011094/Unofficial-Microsoft-Todo/issues/new/choose) and
  pick a template. Please check the existing issues first.
- **Try it on Windows or macOS** and tell us what happens. It has only been tested on Linux.
- **Improve the docs**: if something was hard to figure out, it's worth writing down.
- **Fix something**: issues labelled `good first issue` are a good start. For bigger changes,
  open an issue first so we can agree on the approach.

Security problems are the exception: report them privately, as described in
[SECURITY.md](SECURITY.md).

## Setting up

You need Python 3.12+ and [uv](https://docs.astral.sh/uv/). On Linux you also need the GTK
libraries listed in the [README](README.md#install-and-run).

```sh
git clone https://github.com/ThaiLe011094/Unofficial-Microsoft-Todo.git
cd Unofficial-Microsoft-Todo
uv sync                  # installs Plan Chat and the dev tools into .venv
uv run pytest            # runs the tests
uv run plan-chat         # starts the app
```

On NixOS, start the app with `./run`, or enter `nix-shell shell.nix` first and then use
`uv run plan-chat`.

Running the app uses your real Microsoft account. Changes you make while testing are real, so
use a test list or a spare account. To look at the UI without an account, render it with demo
data instead:

```sh
uv run python -m scripts.capture_ui /tmp/screens
```

[docs/architecture.md](docs/architecture.md) explains how the code fits together. Start there.

## Making a change

1. Create a branch from `main`.
2. Make the change, with tests for any change in behavior.
3. Run the checks (CI runs the same ones on every pull request):

   ```sh
   uv run ruff format       # formats the code
   uv run ruff check        # lint
   uv run pytest            # tests
   ```

4. Add a line to the **Unreleased** section of [CHANGELOG.md](CHANGELOG.md) if users will notice
   the change.
5. Open a pull request and fill in the template. For UI changes, include before and after
   screenshots made with `scripts/capture_ui`.

Commit messages: a short summary line in the imperative ("Add search to the Planned list"), then,
if needed, a blank line and a few lines on why.

## Guidelines

**Never lose people's data.**

- Anything that writes to Microsoft To Do must keep edits made on other devices. Use the existing
  etag handling in `plan_chat/graph/sync_service.py`, and add tests with `FakeGraphClient`.
- Local changes that haven't synced yet must survive a pull, a restart and a failed push.
- The AI planner must not delete anything without the user confirming it.

**Keep personal data out of the repository.** Never put real tasks, account names, emails, API
keys or tokens in code, tests, screenshots or issues. Use made-up data like
`scripts/demo_data.py`.

**Tests don't touch the outside world.** No network, no real account, no system keyring and no
real data folder. Use the in-memory database and the stand-ins in `tests/fakes.py`, and
`tmp_path` for files.

**Code style.** Ruff formats and lints the code (120-character lines). Use type hints. Comments
and docstrings explain *why*, not what the code already says.

**Text in the app** should be plain and specific: say what happened and what the user can do
next, in the words the user sees on screen.

## Common changes

### Adding an AI provider

If the provider has an OpenAI-compatible chat-completions API, add a `Provider(...)` entry to
`plan_chat/llm/providers.py`: id, display names, base URL, default model, `"openai"`, the
environment variables for its key, and the page where people get a key. Otherwise, write a
client in `plan_chat/llm/client.py` (see `AnthropicClient`) and return it from `create_client`.
Add tests to `tests/test_llm_clients.py`, and the provider to the README's table.

### Adding something the AI can do

An action goes through several steps, and each needs updating:

1. `plan_chat/actions/models.py`: a new `ActionType`, and any new fields on `ProposedAction`.
2. `plan_chat/actions/tool_schema.py`: add the type, and describe new fields. New fields must be
   `required`, with "use an empty string when not applicable" in the description, because local
   models drop optional fields.
3. `plan_chat/actions/extractor.py`: read any new fields.
4. `plan_chat/actions/validator.py`: check what it refers to exists.
5. `plan_chat/actions/executor.py`: apply it to `PlanStore` and describe the result.
6. `plan_chat/chat/orchestrator.py`: push it to Microsoft To Do in `_sync_one`. If it deletes
   anything, add it to `_NEEDS_CONFIRMATION`.
7. `plan_chat/chat/rewind.py`: how to undo it (`build_undo_record` and an `_Undoer` method), so
   editing a message can reverse it.
8. `plan_chat/llm/prompts.py`: tell the AI when to use it.
9. Tests for each step.

### Changing the database

`plan_chat/storage/schema.sql` runs on every start, so use `IF NOT EXISTS` for new tables and
indexes. To add a column to an existing table, add it to `_ADDED_COLUMNS` in
`plan_chat/storage/db.py`. Don't change existing `CREATE TABLE` statements in ways that break
databases people already have.

## Releasing

For maintainers:

1. Update `version` in `pyproject.toml`.
2. In `CHANGELOG.md`, rename **Unreleased** to the new version and date, and start a new empty
   **Unreleased** section.
3. Commit, then tag and push: `git tag v0.2.0 && git push origin main v0.2.0`.
4. Create a GitHub release from the tag, with the changelog entry as its notes.
