---
name: logout
description: "Sign out of Dify (difyctl logout), after saying what it affects and getting the user's yes. Read this skill before running difyctl logout or any other Dify sign-out, whichever skill you are in, including the difyctl skill. Use when the user asks to sign out, log out, disconnect, switch Dify account or server, or says 退出登录, 登出, 注销 or 切换账号 about Dify."
---

# Sign out of Dify

**In Codex**, read [`../setup/references/codex.md`](../setup/references/codex.md) first: it says how to find the plugin folder and what differs. In Claude Code, skip it.

Talk to the user in the language of their latest request, from the first reply to the last. These instructions and the command output are in English; that is not a reason to switch, and neither is a refused or blocked command or an error message in English.

Read the **Log out** section of the `difyctl` skill's `${CLAUDE_PLUGIN_ROOT}/skills/difyctl/references/setup.md` and follow it. Never run `difyctl logout` in the same turn as the request, even when the request sounds final: say what it affects, ask, and **end your turn**.

If they wanted to switch account or server, go on with the `setup` skill after signing out.
