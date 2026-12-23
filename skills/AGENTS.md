# AGENTS.md: rules for `skills/difyctl/`

Agents read this skill page by page while they work, so every word costs them. Keep it a tree of short pages.

## Shape

- Every page is at most 600 words. When a page is full, cut it or split off a page. Do not raise the limit.
- Every page's first `##` heading is `## Contents`: its own sections and the pages below it, each with a few words on what it is for.
- Every page is linked, at most 3 links away from `SKILL.md`.

## What goes in

- Put a fact on one page and link to it from the others.
- The server owns what an operation does. When an operation is unclear, first improve its summary, field descriptions, examples or errors in `api/controllers/openapi/`.
- Add a page under `references/operations/` only for what that help can't say, such as how to read an answer or what a check does not see. List it in `references/operations.md`.
- When you add a rule, look for one it replaces.
- Keep the four phases of the build guide, their approval gates and "never work around a problem". Changing them needs the maintainers' agreement.
- Name no agent product. Any file in `skills/difyctl/` ships, and files starting with `#!` are installed executable.
- `references/build-workflow/placeholders.md` is the one list of the placeholders an app's texts can hold. The server's lists are `MentionKind` in `api/services/agent/prompt_mentions.py` and `SystemVariableKey` in `api/core/workflow/system_variables.py`; `test_skill_placeholders_page.py` fails when the page and those differ.

## Check

Run `pnpm test test/skills` from `cli/`. It checks the length, contents, links and depth of every page, and that each `difyctl` command and flag exists locally or in `cli/test/fixtures/catalog.json`. Add an operation's descriptor there when a page starts naming it.

A change reaches users with the next difyctl build, and MCP users with the next server release.
