# Sessions, sandboxes and config dirs

## Contents

- [Several sessions on one machine](#several-sessions-on-one-machine)
- [Sandboxes and machines without a keyring](#sandboxes-and-machines-without-a-keyring)
- [Files](#files)

## Several sessions on one machine

Sessions on one machine share the default config dir and so share one login: log in once. For a different workspace per session, put `DIFY_WORKSPACE_ID=<id>` on each command instead of logging in again. One `login --no-wait` per config dir at a time: a second one replaces the first one's code. A login in another config dir leaves this one alone, except on a server before 1.21.1: there, a new login by the same account on the same machine ends the earlier one.

## Sandboxes and machines without a keyring

The token goes to the OS keyring by default. On Linux without a DBus session, difyctl uses a file instead, because the keyring there is lost when the session ends. In a sandbox, a container or a headless VM, the keyring can still be lost between sessions. There:

- Add `--no-keyring` to `login`, so the token goes to a file. Pass it on the `--no-wait` call; `--resume` remembers it.
- Leave `DIFY_CONFIG_DIR` unset unless the default folder is lost between sessions (macOS `~/.config/difyctl`, Linux `${XDG_CONFIG_HOME:-~/.config}/difyctl`, Windows `%APPDATA%\difyctl`). If you set it, put it on every command (`DIFY_CONFIG_DIR=<dir> difyctl ...`): an `export` does not carry over when each command runs in a new shell. The pending login from `--no-wait` lives there too, so `--resume` needs the same value. A `not_logged_in` error names the folder it checked.

## Files

`DIFY_CONFIG_DIR` holds login, tokens and catalog. `DIFY_CACHE_DIR` is unused.

For an independent login on another machine or in another sandbox, start from an empty config dir and log in there. If you copy a config dir, leave out `installation.yml`, `login.yml`, `login-pending.yml` and `tokens.yml`: `installation.yml` identifies the config dir to the server, and the others carry its login.
