# Login and environment

## Contents

- [Log in](#log-in)
- [Workspace](#workspace)
- [Log out](#log-out)
- [`setup/sandbox.md`](setup/sandbox.md): several sessions on one machine, a sandbox or CI, no keyring, copying a config dir.

## Log in

`login` uses the device flow: it prints a URL and a code, the human approves in a browser, and difyctl stores a token. Each config dir holds one login, shared by every difyctl process that uses it. A new login replaces the old one, and it replaces the code the human is looking at.

**Server.** Always pass `--server <url>`; `login` fails with `usage_missing_arg` without it. If the human has not named a server, ask which one. Never guess one. `difyctl login --resume` shows the server and `email` of the current login. If that is another server, tell the human that logging in here replaces it, and get a yes first.

Log in only this way:

1. `difyctl login --server <url> --no-browser --no-wait`. If the saved login to that server still works, it prints that login's `email` and a `login --force` hint, and starts nothing: you are logged in. Otherwise it saves a pending login and prints `verification_uri`, `user_code` and `expires_in` (seconds), then exits. Pass `--force` only when the human asks for a new login; it replaces the login of every difyctl that shares this config dir.
2. Give the human the URL and the code. Ask them to reply when they have approved. Then end your turn: no polling, sleeping or background job.
3. When the human replies, run `difyctl login --resume` once. If it prints the account `email`, you are logged in. If it prints `status: pending`, tell the human it is not approved yet and end your turn again.
4. If the code expires or the human denies it, `--resume` fails. Start again from step 1.

Never run `login` without `--no-wait`: it blocks until the human approves.

**`auth_expired`.** The server no longer accepts the saved login. Retry the command once: another difyctl on this config dir may have just logged in again, and each command reads the saved login afresh. If it fails again, log in from step 1.

**With a token.** A machine without a browser, or a script, can skip login: the human sets `DIFY_SERVER` and `DIFY_TOKEN` in their own shell. They can create a personal access token on their **Account** page in Dify. Never ask for a token in the chat. No workspace is pinned then, so set `DIFY_WORKSPACE_ID` too. (v1's `DIFY_HOST` is not read.)

`--no-browser` prints the URL instead of opening one; always pass it as an agent. `--insecure` skips TLS verification and allows `http://` (local dev only).

## Workspace

`difyctl get workspace` lists your workspaces. `difyctl use workspace <id>` pins one on this device; later commands fill `workspace_id` from it. The pin is difyctl's own: it does not change the workspace open in the web console. `difyctl describe workspace` with no id shows the pinned workspace. `DIFY_WORKSPACE_ID` overrides the pin for one call.

## Log out

`difyctl logout` can't be undone: logging in again needs a new approval in the browser. So a request to log out is not yet a yes.

1. Tell the human which server and account will be logged out, that it logs out every difyctl sharing this config dir, including the one in their own terminal, and that their apps and data in Dify stay as they are. Ask, then end your turn.
2. On a clear yes, run `difyctl logout`.

With `DIFY_TOKEN` set, there is nothing to log out. The human unsets the variables, or deletes the token on their **Account** page.
