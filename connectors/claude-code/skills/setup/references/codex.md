# Running this plugin in Codex

The skills are shared by Claude Code and Codex. In Codex, read them with these changes.

- **Plugin folder.** Codex does not fill in `${CLAUDE_PLUGIN_ROOT}`. It means the folder that holds `skills/` and `scripts/`: two levels above the folder of the `SKILL.md` you are reading. Work out its absolute path once and write that path in every command, including commands you give the user. Do not rely on an `export`, which does not carry over between commands.
- **Arguments.** `$ARGUMENTS` is whatever the user wrote after the skill's name. Leave it out of a command when they wrote nothing.
- **Names.** `/dify:setup` and the other `/dify:<skill>` commands are skills: the user picks them by typing `$` and the skill's name, or just asks in plain words. Say "Codex" where a skill says "Claude" or "Claude Code", and skip tips about `/plugin`, `/reload-plugins` and typing `!`.
- **Sandbox.** The default Codex sandbox blocks network access and writes outside the workspace. Commands that reach Dify (`difyctl`, `dify_server.py`, `dify_api.py`, `doctor.py`, `model_status.py`), download difyctl (`difyctl_setup.py install`), or save to `~/.config` or the keychain need the user's approval to run outside it. Ask for that approval on the command itself. If one fails with a network, DNS, keychain or permission error, the sandbox is the likely cause: ask to run it again with approval before you say the server is down or the user is signed out. Never tell the user to turn the sandbox off.
- **Cloud.** The plugin needs the user's own computer. It does not work in a Codex cloud task. If `dify_server.py where` reports `remote: true`, tell them to use Codex on their own computer.
- **Signing out.** Use the plugin's `logout` skill, never `difyctl logout` straight from the `difyctl` skill: it explains what signing out affects and waits for the user's yes first.
- **Second copy of the skill.** Do not run `difyctl install skills`: the plugin already ships it.
- **Connecting an app (`connect-app`).** Use the Codex commands in that skill. Codex stores the URL in the user's `~/.codex/config.toml`.
