# Security

Plan Chat handles Microsoft sign-in tokens, AI provider API keys and a local copy of your tasks,
so security reports are very welcome.

## Reporting a vulnerability

Please report it privately through GitHub: open this repository's **Security** tab and choose
**Report a vulnerability**. If that isn't available, email thaile.cl@gmail.com with "Security" in
the subject. Don't open a public issue for it.

Include what you found, how to reproduce it, and what an attacker could do with it. You'll get a
reply as soon as possible, and credit in the fix's release notes if you'd like.

## Supported versions

Only the latest release gets security fixes.

## In scope

- Exposure of sign-in tokens, API keys or task data, for example through files, logs or other
  apps on the same computer
- Ways to make the AI planner change or delete tasks without the user's say-so, including through
  text in tasks or flagged emails
- Anything that sends data somewhere other than Microsoft and the AI provider the user chose

Issues in Microsoft Graph, the AI providers or Flet themselves should go to those projects.
