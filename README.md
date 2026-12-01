# Plan Chat

[![CI](https://github.com/ThaiLe011094/Unofficial-Microsoft-Todo/actions/workflows/ci.yml/badge.svg)](https://github.com/ThaiLe011094/Unofficial-Microsoft-Todo/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-blue.svg)

## First words
This is for education only. If Microsoft or the official Microsoft To-Do author want to remove it from the Github,
please let me know via my personal email: thaile.cl@gmail.com
Any pings or messages via github box I can miss.


## Intro
This project is about the unofficial desktop app for Microsoft To Do, with an AI planner that helps you break tasks
into steps. The AI planner can be localhost via LM Studio, or Cloud A.I provider like Claude, Chatgpt, Gemini, Grok, Deepseek.

![Plan Chat: the Tasks list, an open task with its steps, and the AI planner discussing it](docs/screenshots/light-task-and-planner.png)

Plan Chat shows your real Microsoft To Do lists and tasks in a familiar To Do layout and keeps
them in sync. Next to them, an AI planner can talk a task through with you and add the steps it
suggests as real Microsoft To Do steps, so they show up on your phone too.

> **Status: early (0.1).** Developed and tested on Linux (GNOME on Wayland). It should also run
> on Windows and macOS, but that hasn't been tested yet.

Plan Chat is not affiliated with or endorsed by Microsoft. Microsoft To Do is a trademark of
Microsoft Corporation.

## Features

- **Your real Microsoft To Do**: lists, tasks, steps, importance, due dates and notes, synced both
  ways, plus the Important and Planned lists and search.
- **Works offline.** Changes are saved on your computer and sync when you're back online. Edits
  made on another device in the meantime aren't overwritten.
- **Several Microsoft accounts**, each with its own local copy, and quick switching between them.
- **An AI planner with your choice of provider**: LM Studio on your own computer, or Claude,
  ChatGPT, Gemini, Grok or DeepSeek with your API key.
  - Ask it to break a task down, and it adds the steps to that task.
  - Edit an earlier message to restart the conversation from there, optionally undoing what the
    replies you're replacing changed.
  - It never deletes anything on its own: proposed deletions wait until you press **Delete**.
- **Light, dark or system theme.**

<p align="center">
  <img src="docs/screenshots/dark-task-and-planner.png" alt="Plan Chat in dark mode" width="720">
</p>

## Install and run

You need Python 3.12 or newer and [uv](https://docs.astral.sh/uv/).

```sh
git clone https://github.com/ThaiLe011094/Unofficial-Microsoft-Todo.git
cd Unofficial-Microsoft-Todo
uv run plan-chat
```

The first launch downloads the desktop client of [Flet](https://flet.dev), the UI toolkit Plan
Chat is built with.

**Linux:** the window needs GTK 3 and libsecret. If they're missing, install them with:

| Distribution  | Command                                              |
|---------------|------------------------------------------------------|
| Debian/Ubuntu | `sudo apt install libgtk-3-0 libsecret-1-0 libepoxy0` |
| Fedora        | `sudo dnf install gtk3 libsecret libepoxy`           |
| Arch          | `sudo pacman -S gtk3 libsecret libepoxy`             |

You can also start it with `./run`, which tells you which library is missing.

**NixOS:** use `./run`. It provides the libraries through the included `shell.nix`, which needs
[nix-ld](https://github.com/nix-community/nix-ld) (`programs.nix-ld.enable = true;`).

**Windows and macOS:** `uv run plan-chat` (untested so far).

**Updating:** run `git pull` in the folder, then start Plan Chat as usual. uv installs any new
dependencies by itself.

New to Plan Chat? The [user guide](docs/user-guide.md) walks through every feature.

## Documentation

| Guide | For |
|---|---|
| [User guide](docs/user-guide.md) | Using Plan Chat: lists, tasks, steps, the AI planner, sync, accounts |
| [Troubleshooting](docs/troubleshooting.md) | When something doesn't work |
| [Contributing](CONTRIBUTING.md) | Setting up for development and sending changes |
| [How it works](docs/architecture.md) | A tour of the code |
| [Changelog](CHANGELOG.md) | What changed in each version |
| [Security](SECURITY.md) | Reporting security problems privately |

## Signing in to Microsoft To Do

Click **Sign in with Microsoft**. The app shows a short code: open the sign-in page in any
browser, enter the code and sign in. Plan Chat asks only for permission to read and change your
tasks (`Tasks.ReadWrite`). Personal Microsoft accounts work; a work or school account may need
its administrator's approval.

**The app ID used for sign-in.** Microsoft's sign-in identifies the app asking for access by an
app ID. Plan Chat doesn't have its own registration yet, so by default it uses the public ID of
Microsoft's own Graph command-line tools, and that's the name you'll see when approving access. To
use your own registration instead:

1. In the [Microsoft Entra admin center](https://entra.microsoft.com), go to **App registrations**
   and choose **New registration**.
2. Under **Supported account types**, choose accounts in any organizational directory and
   personal Microsoft accounts.
3. Under **Authentication**, turn on **Allow public client flows**.
4. Under **API permissions**, add **Microsoft Graph**, **Delegated**, `Tasks.ReadWrite`.
5. Start Plan Chat with `GRAPH_CLIENT_ID` set to the app's **Application (client) ID**.

## The AI planner

Choose a provider from the menu under **AI Planner** (it shows the current one).

| Provider                    | Default model        | API key                                  |
|-----------------------------|----------------------|------------------------------------------|
| LM Studio (on your computer) | the loaded model    | none; runs at `http://localhost:1234/v1` unless you change it |
| Claude (Anthropic)          | `claude-opus-5-5`    | `ANTHROPIC_API_KEY`                      |
| ChatGPT (OpenAI)            | `gpt-5-mini`         | `OPENAI_API_KEY`                         |
| Gemini (Google)             | `gemini-2.5-flash`   | `GEMINI_API_KEY` or `GOOGLE_API_KEY`     |
| Grok (xAI)                  | `grok-4`             | `XAI_API_KEY`                            |
| DeepSeek                    | `deepseek-chat`      | `DEEPSEEK_API_KEY`                       |

You can change the model in the same menu. Enter your API key there, or set the environment
variable; a key saved in the app takes precedence. Saved keys are kept in your system's keyring
(GNOME Keyring or KWallet, macOS Keychain, Windows Credential Manager). Without a keyring, they're
stored in a file in the data folder that only your user can read.

## Privacy

- Your tasks go between your computer and Microsoft, and to the AI provider you choose, nowhere
  else. Plan Chat itself collects no analytics.
- With a cloud AI provider, each message sends your list names, up to 80 open tasks (title, due
  date, importance and step progress), the notes and steps of the task you have open, and the
  last 20 chat messages. With LM Studio, nothing leaves your computer.
- Sign-in tokens, a copy of each account's tasks, the chat history and settings are kept in:
  - Linux: `~/.local/share/plan-chat`
  - macOS: `~/Library/Application Support/plan-chat`
  - Windows: `%LOCALAPPDATA%\plan-chat`

  Set `PLAN_CHAT_DATA_DIR` to use a different folder.

## Configuration

| Variable              | What it does                                                     |
|-----------------------|------------------------------------------------------------------|
| `GRAPH_CLIENT_ID`     | App ID used for Microsoft sign-in (see above)                    |
| `GRAPH_AUTHORITY`     | Sign-in authority, default `https://login.microsoftonline.com/common` |
| `LM_STUDIO_BASE_URL`  | Default LM Studio server address, default `http://localhost:1234/v1` |
| `LM_STUDIO_MODEL`     | LM Studio model to use, default: whichever model is loaded       |
| `PLAN_CHAT_DATA_DIR`  | Where Plan Chat keeps its data                                   |

## Limitations

- Reminders, repeats, attachments, categories and My Day aren't shown in the app. Plan Chat leaves
  them as they are in Microsoft To Do.
- Moving a task to another list re-creates it there, because Microsoft Graph can't move tasks
  between lists. Reminders, repeats or files on it stay behind with the original, which is
  deleted.
- English only.

## Development

```sh
uv sync                    # install, including the dev tools
uv run pytest              # tests
uv run ruff check          # lint
uv run ruff format         # format
```

[CONTRIBUTING.md](CONTRIBUTING.md) covers setting up, the guidelines and how to send a change, and
[docs/architecture.md](docs/architecture.md) explains how the code fits together. Bug reports and
ideas are welcome in [issues](https://github.com/ThaiLe011094/Unofficial-Microsoft-Todo/issues/new/choose).

## License

[MIT](LICENSE)
