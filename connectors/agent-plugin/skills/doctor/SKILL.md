---
name: doctor
description: "Check the Dify plugin's health in one report: difyctl install and version, whether the server has the official API, whether you are signed in, the current workspace, and available models. It changes nothing, except that it finishes a pending sign-in the user already approved and saves its token. Use when the user runs /dify:doctor, or when a Dify command fails and the cause is unclear."
argument-hint: '[server-url]'
---

# Dify plugin self-check

**In Codex**, read [`../setup/references/codex.md`](../setup/references/codex.md) first: it says how to find the plugin folder and what differs. In Claude Code, skip it.

Talk to the user in the language of their latest request, from the first reply to the last: questions, tables, summaries, status lines and error reports. These instructions and the command output are in English; that is not a reason to switch. Nor is a refused or blocked command, a permission prompt, or an error message in English: after one, check the language of the user's last message again and answer in it.

The user's request: $ARGUMENTS

Run, with the server URL if the request has one (pass only the URL, not the other words):

```bash
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/doctor.py" [server-url]
```

On Windows, if `python3` is missing or opens the Microsoft Store, run it with `py -3` instead (or `python`).

It starts no new sign-in, installs nothing and never prints a secret. It does run `difyctl login --resume`: if the user approved a sign-in earlier and it was never finished, that completes it and saves its token.

If `runtime.remote` is true, say only that this plugin does not work in a cloud session and that they should switch to **Local** in the Claude app (or use Claude Code on their own computer) and run `/dify:doctor` there. Skip the rest of the report.

Before you write the report, look at the words the user typed, above and earlier in the chat. If they are Chinese, write the whole report in Chinese, even when the request is a few words and a URL; the same goes for any other language. Translate the item names below too. The report is a short checklist with ✓ or ✗ per line:

- Plugin version.
- difyctl: installed, version (and whether it is the tested `pinned` one), on PATH.
- Server: whether it has the official API (`path` is `difyctl`; `upgrade` means it is too old or has it turned off, and the plugin cannot sign in), and whether it is Dify Cloud.
- Signed in: report account and workspace only after verification. A failed workspace check means unverified. Explain the reason from problems, and do not infer logout or zero models from missing values.
- Models: how many active LLMs, and the first few by name.
- If `old_keys_file` is set: a file of API keys saved by plugin versions before 0.8.0 is still on this computer. The plugin no longer uses it; the user can delete it (give the path). Do not delete it yourself.

Then list each entry in `problems` with its fix, most important first. Offer to run the fix (usually `/dify:setup`), but do not run it unasked. When the problem is no active LLM, offer to add a model provider right here, and on a yes follow `${CLAUDE_PLUGIN_ROOT}/skills/setup/references/models.md`; do not send the user to `/dify:setup` for it. If `problems` is empty, say everything is ready and suggest `/dify:new-app`.
