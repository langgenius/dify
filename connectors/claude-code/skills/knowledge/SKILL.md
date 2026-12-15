---
name: knowledge
description: "Create and fill a Dify knowledge base from local files through the Dify server's official MCP connection (Dify 1.21 and later). No API key is saved. Use when the user runs /dify:knowledge, or wants to upload docs to Dify or build a RAG knowledge base."
argument-hint: '[folder or files]'
---

# Build a Dify knowledge base from local files, over MCP

**In Codex**, read [`../setup/references/codex.md`](../setup/references/codex.md) first: it says how to find the plugin folder and what differs. In Claude Code, skip it.

Talk to the user in the language of their latest request, from the first reply to the last: questions, tables, summaries, status lines and error reports. These instructions and the tool output are in English; that is not a reason to switch. Nor is a refused or blocked command, a permission prompt, or an error message in English: after one, check the language of the user's last message again and answer in it.

The user's request: $ARGUMENTS

This skill works only through the Dify server's own MCP connection: the tools `dify_find`, `dify_read`, `dify_write` and `dify_destructive`. The plugin saves no API key for it, and never asks for a key or token in the chat. Until the official MCP covers more, there is no Knowledge API path.

## 1. Connection

If the tools `dify_find`, `dify_read` and `dify_write` are available, read the `difyctl` skill's `references/mcp.md` and follow its rules, then go to step 2.

Otherwise the server's MCP is not connected yet. Tell the user, in a few lines:

- It needs Dify 1.21 or later with the official API on (Dify Cloud may not have it yet: if `<server>/openapi/v1/mcp` is not found, say so). The address is `<server>/openapi/v1/mcp`.
- They create a personal access token in Dify (their **Account** page, access tokens), with access to the workspace they want.
- They connect it **in their own terminal**, not in this chat, so the token stays out of the conversation. Claude Code then keeps it in its own MCP settings. Give them the command with the real server filled in:

  ```bash
  claude mcp add --transport http dify <server>/openapi/v1/mcp --header "Authorization: Bearer <their token>"
  ```

  In Codex, they add the same address as a streamable HTTP MCP server with that `Authorization` header in Codex's MCP settings.

- Then restart Claude Code (or run `/mcp`), or start a new Codex session, and ask again.

End your turn. Do not try the Knowledge API, a saved key or the console instead.

## 2. Files

List the files you will send: name, type and size. Say which knowledge base they go to (a new one, with the name you propose, or one the user named). Wait for their yes. Skip anything that looks like a secret, such as `.env` files or key files.

Dify 1.21's MCP creates documents from text only (`create.dataset_document`, which takes `name` and `text`). Plain-text files (Markdown, `.txt`, `.csv`, `.json`, `.html` and similar) can be sent. PDF, Word, slides and spreadsheets cannot: list them as "upload by hand at `<server>/datasets`" in the same table, and do not convert them yourself unless the user asks. If `dify_find` later shows a document operation that takes a file, use that instead.

## 3. Knowledge base

Use `dify_find` to find the knowledge base operations this login may use (search for "knowledge base", "document" and "indexing"). Reuse a knowledge base if the user named one. Creating one with high-quality indexing needs an embedding model in the workspace; if the server refuses for that reason, say so and follow `${CLAUDE_PLUGIN_ROOT}/skills/setup/references/models.md` to add a provider that has one.

## 4. Upload and index

Read each plain-text file and send its content with the document-from-text operation (`create.dataset_document`: `name` is the file name, `text` its content). The first document of a new knowledge base must also set `indexing_technique`: `high_quality` when the workspace has an embedding model, otherwise `economy`. `prepare.upload` does not help here: in 1.21 no knowledge-base operation takes its id. Then check the indexing status until each document is `completed` or failed, and report the result as a table: file, status, and the reason for any failure.

If `dify_find` lists no operation for a step (such as file upload into a knowledge base, or a retrieval test), say that this Dify server's MCP does not offer it yet, and give the user the Dify page to do it by hand: `<server>/datasets`. Do not work around it.

## 5. Use it

- In a new app: give the knowledge base to the `new-app` skill (knowledge-retrieval node).
- In an existing app: add it in the app's knowledge-retrieval node or context settings.

## 6. Clean up (only when the user asks)

Deleting a knowledge base deletes its documents, and any app that retrieves from it loses that knowledge. Say so, read its exact name back to the user, and delete only on their yes, with the operation `dify_find` names under `dify_destructive`.

To disconnect the MCP server later: `claude mcp remove dify`.
