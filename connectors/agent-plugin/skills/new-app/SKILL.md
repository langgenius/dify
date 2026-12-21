---
name: new-app
description: "Turn a plain-language description into a working, tested Dify app (Workflow or Chatflow) in the user's workspace, end to end and without opening the Dify console: spec, build, import, draft tests, then publish and web app link on the user's yes. Works on Dify Cloud and self-hosted. Use when the user runs /dify:new-app, or asks to build, create or prototype an AI app, chatbot, agent, RAG / knowledge-base Q&A, or automation workflow on Dify."
argument-hint: '<what the app should do>'
---

# Build a new Dify app

**In Codex**, read [`../setup/references/codex.md`](../setup/references/codex.md) first: it says how to find the plugin folder and what differs. In Claude Code, skip it.

The user's request: $ARGUMENTS

Talk to the user in the language of their latest request, from the first reply to the last. These instructions and the command output are in English; that is not a reason to switch, and neither is a refused or blocked command or an error message in English.

## 1. Connect

Use the connection the `setup` skill made in this session. If there is none, run the `setup` skill first, then come back. Check that the workspace has an active LLM as in `${CLAUDE_PLUGIN_ROOT}/skills/setup/references/models.md`.

If a command fails with `auth_expired`, `not_logged_in` or HTTP 401 partway, run the same command once more. Before repeating one that changes anything, check with `difyctl describe workspace --json` that the server, account and workspace are still the same. If it fails again or they differ, stop, tell the user, and run the `setup` skill to sign in again. Then continue from the step that failed.

## 2. Build

Read the `difyctl` skill that comes with this plugin, `${CLAUDE_PLUGIN_ROOT}/skills/difyctl/SKILL.md`, then its `references/build-workflow.md`, and follow them from the spec to the hand-over. They hold all the rules for building, testing and publishing an app.

This plugin keeps no API keys: do not create, fetch or save one for the app.

## 3. Close

Offer `/dify:connect-app` to use the published app as a tool from here.
