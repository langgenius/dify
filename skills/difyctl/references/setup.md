# Login and environment

## Log in

`login` uses the device flow: it prints a URL and a code, the human approves in a browser, and difyctl stores a token. Each config dir holds one login, shared by every difyctl process that uses it. A new login replaces the old one, and it replaces the code the human is looking at.

**Parallel sessions.** Sessions on one machine share the default config dir and so share one login: log in once. For a different workspace per session, put `DIFY_WORKSPACE_ID=<id>` on each command instead of logging in again. One `login --no-wait` per config dir at a time: a second one replaces the first one's code.

**Server.** Always pass `--server <url>`; `login` fails with `usage_missing_arg` without it. If the human has not named a server, ask which one. Never guess one.

Log in only this way:

1. `difyctl login --server <url> --no-browser --no-wait`. If the saved login to that server still works, it prints that login's `email` and a `login --force` hint, and starts nothing: you are logged in. Otherwise it saves a pending login and prints `verification_uri`, `user_code` and `expires_in` (seconds), then exits. Pass `--force` only when the human asks for a new login; it replaces the login of every difyctl that shares this config dir.
2. Give the human the URL and the code. Ask them to reply when they have approved. Then end your turn. Do not poll, do not sleep, and do not start a background job.
3. When the human replies, run `difyctl login --resume` once. If it prints the account `email`, you are logged in. If it prints `status: pending`, tell the human it is not approved yet and end your turn again.
4. If the code expires or the human denies it, `--resume` fails. Start again from step 1.

Never run `login` without `--no-wait`. It blocks until the human approves.

**`auth_expired`.** The server no longer accepts the saved login. Retry the command once: another difyctl on this config dir may have just logged in again, and each command reads the saved login afresh. If it fails again, log in from step 1.

A script that already has a token skips login: set `DIFY_SERVER` and `DIFY_TOKEN`. (v1's `DIFY_HOST` is not read.)

`--no-browser` prints the URL instead of opening one; always pass it as an agent. `--insecure` skips TLS verification and allows `http://` (local dev only).

## Sandboxes and machines without a keyring

The token goes to the OS keyring by default. On Linux without a DBus session, difyctl uses a file instead, because the keyring there is lost when the session ends. In a sandbox, a container or a headless VM, the keyring can still be lost between sessions. There:

- Add `--no-keyring` to `login`, so the token goes to a file. Pass it on the `--no-wait` call; `--resume` remembers it.
- Leave `DIFY_CONFIG_DIR` unset unless the default folder is lost between sessions (macOS `~/.config/difyctl`, Linux `${XDG_CONFIG_HOME:-~/.config}/difyctl`, Windows `%APPDATA%\difyctl`). If you set it, put it on every command (`DIFY_CONFIG_DIR=<dir> difyctl ...`): an `export` does not carry over when each command runs in a new shell. The pending login from `--no-wait` lives there too, so `--resume` needs the same value. A `not_logged_in` error names the folder it checked.

## Workspace

`difyctl get workspace` lists your workspaces. `difyctl use workspace <id>` pins one on this device; later commands fill `workspace_id` from it. The pin is difyctl's own: it does not change the workspace open in the web console. `difyctl describe workspace` with no id shows the pinned workspace. `DIFY_WORKSPACE_ID` overrides the pin for one call.

## Files

`DIFY_CONFIG_DIR` holds login, tokens and catalog. `DIFY_CACHE_DIR` is unused.

For an independent login on another machine or in another sandbox, start from an empty config dir and log in there. If you copy a config dir, leave out `installation.yml`, `login.yml`, `login-pending.yml` and `tokens.yml`: `installation.yml` identifies the config dir to the server, and the others carry its login.
