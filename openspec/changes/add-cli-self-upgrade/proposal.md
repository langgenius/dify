# Proposal

## Why

difyctl ships only as standalone binaries attached to Dify releases. Today the only way to move to a newer build is to rerun the installer script, and nothing tells a user that a newer build exists. Agents and users keep running old builds that lack commands the skill and the server already expect.

## What Changes

- New `difyctl upgrade [<version>] [--dry-run]` command that replaces the running binary with another released build. It talks only to the release host, works logged out, and never prompts.
- Builds are read from the existing GitHub release pages: the `releases/latest` redirect gives the version, the existing `-checksums.txt` file gives the sha256, and asset names come from `difyctl.release` in `cli/package.json`. No GitHub REST API, no new release asset, no pipeline change.
- The download must match its sha256 and start (`version`) before it replaces the binary. Any failure leaves the installed binary as it was.
- `DIFYCTL_RELEASE_BASE` points the command at another host serving the same paths.
- Two new error codes: `upgrade_unavailable` and `upgrade_integrity`, both exit 1.
- An update notice: after a command finishes on an interactive terminal, one stderr line names a newer stable build when one is known. The knowledge is refreshed at most once a day by a detached, hidden `difyctl refresh release` command. `difyctl upgrade --dry-run` stays read-only. New config key `upgrade.notice` (default `true`) and the `DIFYCTL_NO_UPDATE_NOTIFIER` env var turn it off.

Out of scope:

- Release channels other than stable (`--channel`), `--force`, signed artifacts, package-manager detection, and automatic installs without the user running `upgrade`.
- Changing the installer scripts or the release workflow.

## Capabilities

### New Capabilities

- `openspec/specs/cli-self-upgrade/spec.md`: the `upgrade` command, how it reads releases, what it refuses, and the update notice.

### Modified Capabilities

- `openspec/specs/cli-session-and-builtins/spec.md`: the built-in command list is no longer closed at version, config, cache and skills; config gains the `upgrade.notice` key; the proxy scenario covers release-host requests.
- `openspec/specs/cli-operation-output/spec.md`: the error envelope gains the `upgrade_unavailable` and `upgrade_integrity` codes.

## Impact

- Users: a new command and a new config key. No existing command, flag, output field or exit code changes.
- Interactive terminals see one extra stderr line after a command while a newer build is known. Pipes, `--json`, `DIFY_OUTPUT=json` and agents see nothing.
- Release: relies on the convention that the Dify release tag equals the difyctl version, true for 1.17.1 through 1.20.0. If a release breaks it, `upgrade` reports that no build exists and installs nothing.
- Breaking changes: none.
