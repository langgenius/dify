---
name: logout
description: 'Sign out of Dify (difyctl logout), after saying what it affects and getting the user''s yes. Read this skill before running difyctl logout or any other Dify sign-out, whichever skill you are in, including the difyctl skill. Use when the user asks to sign out, log out, disconnect, switch Dify account or server, or says 退出登录, 登出, 注销 or 切换账号 about Dify.'
---

# Sign out of Dify

Talk to the user in the language of their latest request, from the first reply to the last. These instructions and the command output are in English; that is not a reason to switch, and neither is a refused or blocked command or an error message in English.

Signing out cannot be undone from here: getting back in needs the user to approve a new device code in their browser. So a request to sign out is not yet a yes, and you never run `difyctl logout` in the same turn as the request, even when the request sounds final, and even when another skill (such as the `difyctl` skill) shows the command.

## 1. Say what it affects, then stop

Find out who is signed in: `difyctl login --resume --json` (read `server` and `email`; add `--insecure` for an `http://` server). If it says nobody is signed in, tell the user there is nothing to sign out of, and stop.

Otherwise tell the user, briefly:

- which server and account will be signed out;
- that the difyctl in their own terminal is signed out too, because it shares this sign-in, and that signing back in needs a new device code approved in the browser;
- that saved API keys (`~/.config/dify-claude-plugin/keys.json`), apps, knowledge bases and everything else on the Dify server stay as they are.

Ask them to confirm, and **end your turn**.

## 2. On their yes

Run `difyctl logout --json` and report the result in one line. If they wanted to switch account or server, go on with the `setup` skill.

If they answer anything other than a clear yes, do not sign out; ask what they want instead.

If `DIFY_SERVER` and `DIFY_TOKEN` are set in their shell, difyctl uses that token instead, and signing out does not affect it: say so, and tell them to unset the two variables in their own shell (or delete the token on their Dify **Account** page) if they want it gone.
