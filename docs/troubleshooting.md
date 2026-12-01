# Troubleshooting

Start Plan Chat from a terminal (`uv run plan-chat`, or `./run` on Linux) to see its messages.
If you report a bug, include them, after removing personal details like task names, email
addresses and keys.

- [Plan Chat doesn't start](#plan-chat-doesnt-start)
- [Signing in](#signing-in)
- [Syncing](#syncing)
- [The AI planner](#the-ai-planner)
- [The window looks wrong](#the-window-looks-wrong)
- [Starting fresh or uninstalling](#starting-fresh-or-uninstalling)

## Plan Chat doesn't start

**`error while loading shared libraries: libgtk-3.so.0`** (or `libsecret-1.so.0`,
`libepoxy.so.0`). Linux needs these libraries for the window. Install them:

| Distribution  | Command                                              |
|---------------|------------------------------------------------------|
| Debian/Ubuntu | `sudo apt install libgtk-3-0 libsecret-1-0 libepoxy0` |
| Fedora        | `sudo dnf install gtk3 libsecret libepoxy`           |
| Arch          | `sudo pacman -S gtk3 libsecret libepoxy`             |

**On NixOS**, start it with `./run`, which provides these libraries through `shell.nix`. It needs
nix-ld: add `programs.nix-ld.enable = true;` to your NixOS configuration.

**`uv: command not found`**: install uv first, as described at
<https://docs.astral.sh/uv/getting-started/installation/>. uv also installs the right Python
version if you don't have it.

**The first start takes a while.** The first time, Plan Chat downloads the desktop client of
Flet, the toolkit its window is built with. Later starts are quick.

## Signing in

**The code expired.** Click **Cancel** and sign in again to get a new code.

**Your organization blocks the sign-in, or asks for an administrator's approval.** Work and
school accounts can be set to allow only apps that IT has approved. Ask your administrator, or
use your own app registration, as described in the
[README](../README.md#signing-in-to-microsoft-to-do).

**The status says *Sign-in expired*.** Click the sign-in button next to it. Changes you made in the
meantime are kept and sync afterwards.

**You signed in to the wrong account.** Use **Account** → **Add another account**, then **Sign
out** of the wrong one.

## Syncing

**The status says *Sync failed*.** Hover over it to see why; it's often the network. Your changes
are kept and sent on the next sync.

**A task keeps showing the cloud icon (*Waiting to sync*).** It hasn't reached Microsoft To Do yet.
Check the sync status, and click the sync button once you're online.

**"… was changed on another device … I kept that version".** The task changed elsewhere after it
last synced, so Plan Chat kept that version rather than overwrite it. Make your change again if
you still want it.

**A task you deleted came back.** If Plan Chat couldn't delete it in Microsoft To Do (for example
while offline), the next sync brings it back. Delete it again once you're online.

## The AI planner

**LM Studio: it can't connect.**

1. Open LM Studio and load a model.
2. Start its local server (in LM Studio's Developer tab).
3. Check the address in ⚙ **Settings** → **AI planner…** → **LM Studio server URL**. LM Studio's
   default is `http://localhost:1234/v1`.
4. Click **Test connection**.

**It answers, but never changes your tasks.** Some local models can't use tools, which is how the
planner makes changes. Try a model that supports tool use, or a cloud provider.

**A cloud provider gives an error.**

- *Invalid or missing key* (401): click **Remove saved key**, then paste the key again.
- *Quota, rate limit or billing* (429): check your account with that provider.
- *Model not found*: click **Load available models** and pick one.

**A key in an environment variable isn't used.** A key saved in the app takes precedence. Click
**Remove saved key** to use the environment variable.

**Keys aren't remembered, or there's a keyring error (Linux).** Saving keys uses your system
keyring, which on Linux needs a Secret Service such as GNOME Keyring or KWallet. Without one,
Plan Chat saves keys in a file in its data folder that only your user can read.

## The window looks wrong

**The title bar doesn't match the theme.** Plan Chat sets the title bar to match. On Linux this
needs a GTK theme with a dark version; GNOME's default, Adwaita, has one.

## Starting fresh or uninstalling

**To start fresh**, sign out with **Also remove this account's tasks and chat history from this
computer** ticked. Or quit Plan Chat and delete its data folder:

- Linux: `~/.local/share/plan-chat`
- macOS: `~/Library/Application Support/plan-chat`
- Windows: `%LOCALAPPDATA%\plan-chat`

Your tasks in Microsoft To Do aren't affected.

**To uninstall:**

1. Remove any saved API keys: ⚙ **Settings** → **AI planner…** → **Remove saved key**, for each
   provider you used. (They're in your system keyring under `plan-chat-ai`.)
2. Delete the folder you cloned Plan Chat into, and its data folder (above).
3. Optionally delete Flet's downloaded desktop client in `~/.flet`.

**Still stuck?** [Open an issue](https://github.com/ThaiLe011094/Unofficial-Microsoft-Todo/issues/new/choose)
with what you did, what you expected and what happened.
