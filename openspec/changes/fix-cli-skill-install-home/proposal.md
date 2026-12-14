# Resolve home-relative skill install destinations

## Why

The Claude Code example uses `~/.claude/skills`. When an agent passes that argument directly or a shell preserves it because it is quoted, the command reports success but installs under a literal `~` directory in the current project. Claude Code cannot discover the skill there.

## What Changes

- Resolve a leading home shorthand in the destination of `difyctl install skills`.
- Keep the existing rules for absolute paths, other relative paths, and the `--from` source.

## Capabilities

### Modified Capabilities

- `cli-session-and-builtins`

## Impact

Callers that intentionally need a directory named `~` under the working directory can use an explicit relative path such as `./~/skills`.
