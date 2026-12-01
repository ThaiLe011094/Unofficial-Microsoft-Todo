# Using Plan Chat

This guide walks through everything Plan Chat can do. For installing it, see the
[README](../README.md#install-and-run). If something doesn't work, see
[Troubleshooting](troubleshooting.md).

- [Getting started](#getting-started)
- [The window](#the-window)
- [Lists and tasks](#lists-and-tasks)
- [Task details and steps](#task-details-and-steps)
- [The AI planner](#the-ai-planner)
- [Syncing with Microsoft To Do](#syncing-with-microsoft-to-do)
- [Accounts](#accounts)
- [Theme](#theme)
- [Your data](#your-data)

## Getting started

1. Start Plan Chat with `uv run plan-chat` (or `./run` on Linux).
2. Click **Sign in with Microsoft**. A window shows two steps:
   1. **Open Microsoft's sign-in page**: click **Open sign-in page**, or open the address shown
      on any other device.
   2. **Enter this code**: click **Copy code**, paste it on the sign-in page, and sign in with
      your Microsoft account.
3. When you're signed in, Plan Chat loads your lists and tasks, and keeps them in sync from then
   on.

## The window

![The Plan Chat window](screenshots/light-list.png)

From left to right: your **lists**, the **tasks** in the selected list, the **details** of the
task you open, and the **AI planner**.

Along the top:

| Button or item | What it does |
|---|---|
| ☰ **Show or hide lists** | Shows or hides the list column. |
| **Search** | Finds tasks across all your lists as you type. |
| Sync status, e.g. *Synced just now* | How syncing is going. The button next to it syncs now. |
| ✨ **AI planner** | Shows or hides the AI planner. |
| ⚙ **Settings** | **Theme**, and **AI planner…** to choose the AI. |
| Your initials (**Account**) | Switch accounts, **Add another account**, **Sign out**. |

## Lists and tasks

The left column starts with three lists Microsoft To Do keeps for you:

- **Important**: every task you've starred.
- **Planned**: every task with a due date.
- **Tasks**: your default list.

Below them are your own lists. Click **New list** at the bottom to create one. To rename or
delete a list, open it and use **List options** (next to its name): **Rename list** or
**Delete list**.

In a list:

- **Add a task**: type at the top and press Enter.
- Click the **circle** to complete a task. Completed tasks move to **Completed**; click it to
  show them.
- Click the **star** to mark a task important.
- Click a task to open its details.

Under a task's title you may see how many of its steps are done (*1 of 4*), its due date, an
icon if it **Has notes**, and a cloud icon while it's **Waiting to sync** to Microsoft To Do.

## Task details and steps

Opening a task shows its details next to the list.

- Click the **title** to rename the task, and the **star** to mark it important.
- **Steps** are the checklist inside a task. Tick a step's circle to check it off, click × to
  **Delete step**, and type in **Add step** (or **Next step**) and press Enter to add one.
- **Plan steps with AI** opens the AI planner on this task and asks it to suggest steps.
- **Due date**: **Pick a date**, or **Remove due date**.
- **Add note** for any details.
- At the bottom: **Hide detail view** (>|) closes the details, and 🗑 **Delete task** deletes the
  task after asking.

## The AI planner

![The AI planner discussing a task](screenshots/light-task-and-planner.png)

### Choosing an AI

Click the name under **AI Planner** (or ⚙ **Settings** → **AI planner…**). In the window that
opens:

- **AI provider**: LM Studio on your own computer, or a cloud provider (Claude, ChatGPT, Gemini,
  Grok, DeepSeek).
- For LM Studio: the **LM Studio server URL**, if it isn't the default
  `http://localhost:1234/v1`.
- For a cloud provider: your **API key**. **Get an API key** opens the provider's page for one,
  and **Remove saved key** deletes a key you saved.
- **Model**: leave it as is, or click **Load available models** to pick another.
- **Test connection** checks that everything works. Then click **Save**.

The [README](../README.md#the-ai-planner) lists the default models and the environment variables
you can use for keys instead.

### Talking to it

Type in **Ask the AI planner…** at the bottom. **Enter** sends, and **Shift+Enter** starts a new
line. When the conversation is empty, a few suggestions show up to get you started.

When you have a task open, the planner knows that's the one you mean by "this task". It shows
**Discussing:** and the task's name above the box; click × (**Stop discussing this task**) to talk
about something else.

It can add, rename and change tasks (due date, notes, importance), complete and reopen them,
move them between lists, and add, check off and remove steps. When you ask it to break a task
down, it first suggests the steps so you can adjust them, and adds them once you say so.

After a reply changes something, it ends with a list of exactly what changed. Plan Chat writes
that list from what it actually did, not from what the AI says it did.

### Deleting needs your OK

The planner never deletes anything by itself. When it wants to delete a task or a step, a card
under its reply lists what it would delete. Click **Delete** to go ahead, or **Keep** to leave
everything as it is. If you just keep chatting, nothing is deleted.

### Editing an earlier message

Hover over one of your messages and click the pencil (**Edit and resend from here**). Change the
text and click **Send**, or **Cancel**. Everything after that message is replaced by the new
reply.

If the replies you're replacing changed your tasks, Plan Chat lists those changes and asks
**Undo those changes too?**:

- **Undo changes** reverses them, then sends your edited message.
- **Keep changes** leaves them, then sends your edited message.
- **Cancel** goes back to editing.

Undoing never overwrites anything that changed since, whether here or on another device: those
items are kept as they are, and Plan Chat tells you which.

### Starting over

**New chat** (at the top of the planner) clears the conversation. Your tasks aren't affected.
× (**Hide AI planner**) hides the planner; ✨ in the top bar brings it back.

## Syncing with Microsoft To Do

Your changes are saved on your computer straight away and sent to Microsoft To Do in the
background. Plan Chat gets changes made elsewhere when it starts, every 5 minutes, and when you
click the sync button in the top bar.

The status in the top bar shows how it's going:

| Status | Meaning |
|---|---|
| *Synced just now*, *Synced 14:05* | Everything is up to date (as of that time). |
| *Syncing…* | A sync is running. |
| *Sync failed* | The last sync didn't work. Hover over it to see why. Your changes are kept and sent later. |
| *Sign-in expired* | Microsoft needs you to sign in again. Click the button next to it. |
| *Local only* | Microsoft sign-in isn't available, so nothing syncs. |

You can keep working offline. Changes wait (with the **Waiting to sync** cloud icon) and are sent
when you're back online.

If a task was changed on another device since it last synced, Plan Chat keeps that version
instead of overwriting it, and tells you so you can make your change again if you still want it.

## Accounts

Open the **Account** menu (your initials, top right):

- **Add another account** signs in to another Microsoft account. Each account has its own copy
  of its tasks and its own AI planner conversation.
- **Switch to …** changes to another account you've signed in to.
- **Sign out** asks first. Tick **Also remove this account's tasks and chat history from this
  computer** to delete its local copy too. Your tasks stay safe in Microsoft To Do either way.

## Theme

⚙ **Settings** → **Theme**: **System default** (follows your computer's light or dark setting),
**Light** or **Dark**. The window's title bar follows the theme too.

## Your data

Plan Chat keeps your sign-in, a copy of your tasks, the AI planner conversation and your
settings in a folder on your computer. The [README](../README.md#privacy) lists where, and what is
sent to an AI provider.

To start fresh, sign out with the local copy removed, or quit Plan Chat and delete that folder.
Your tasks in Microsoft To Do aren't affected.
