# CLI Self-Upgrade

## Purpose

Define how a released `difyctl` binary replaces itself with another released build, where it finds those builds, what it refuses, and how it tells an interactive user that a newer build exists. This covers the client contract only, not the release pipeline that publishes the builds.

## Requirements

### Requirement: Upgrade the running binary

`difyctl upgrade [<version>] [--dry-run]` SHALL replace the running binary with another released build, talking only to the release host and never to a Dify server, so it works logged out. With no version it SHALL install the latest stable release only when that release is newer; `--dry-run` SHALL resolve and compare without downloading; a version `<v>` SHALL install exactly `<v>`, newer, older or the same version. It SHALL print `{from, to, update_available, updated, path}` on stdout and SHALL never prompt.

#### Scenario: Upgrade to a newer release

- **GIVEN** a released stable build `1.20.0` and a latest release `1.21.0` with a build for this platform
- **WHEN** the user runs `difyctl upgrade`
- **THEN** the binary at `path` becomes the `1.21.0` build, stdout carries `{"from": "1.20.0", "to": "1.21.0", "update_available": true, "updated": true, "path": "<binary path>"}`, and stderr carries progress plus a reminder to run `difyctl install skills <root>` again

#### Scenario: Already current

- **GIVEN** the latest release is the same as, or older than, the running build
- **WHEN** the user runs `difyctl upgrade`
- **THEN** nothing is downloaded, `updated` is `false` and the exit code is 0

#### Scenario: Dry run

- **WHEN** the user runs `difyctl upgrade --dry-run`
- **THEN** the CLI resolves the latest release and compares versions, downloads nothing, writes no file at all (not the binary's folder, not the config folder), exits 0 with `updated: false`, and works even when the binary's folder is not writable

#### Scenario: Install a pinned version

- **WHEN** the user runs `difyctl upgrade 1.19.0` on a `1.20.0` build
- **THEN** the `1.19.0` build replaces the binary with `update_available: false` and `updated: true`, and a pin equal to the running version reinstalls it; running `difyctl upgrade <from>` is the way to undo an upgrade

#### Scenario: Versions compare as numbers

- **GIVEN** a running `1.9.0` build and a latest release `1.10.0`, or a running `1.20.0` build and a latest release `1.19.5`
- **THEN** `1.10.0` is newer than `1.9.0` and `1.19.5` is not newer than `1.20.0`: `x.y.z` compares part by part as numbers, never by order of publication

### Requirement: Read releases from the release host

The CLI SHALL resolve builds from `https://github.com/langgenius/dify` release pages without the GitHub REST API, relying on the Dify release tag being the difyctl version, and SHALL take asset names from `difyctl.release` in `cli/package.json`.

```text
GET <base>/releases/latest                                  (redirect not followed; <v> = last path segment of Location)
GET <base>/releases/download/<v>/difyctl-v<v>-checksums.txt (lines "<sha256>  <asset name>")
GET <base>/releases/download/<v>/difyctl-v<v>-<target>[.exe]
```

#### Scenario: Latest release without a build

- **GIVEN** a latest Dify release whose checksums file is missing or does not list this platform's asset
- **WHEN** the user runs `difyctl upgrade`
- **THEN** it fails `upgrade_unavailable` with a hint to retry later or name a version, and installs nothing

#### Scenario: Unknown pinned version

- **WHEN** the user runs `difyctl upgrade 9.9.9` and no build is published for it
- **THEN** it fails `usage_invalid_flag` and installs nothing

#### Scenario: Release host override

- **GIVEN** `DIFYCTL_RELEASE_BASE=https://mirror.example.com/dify`
- **WHEN** any upgrade request is made
- **THEN** the three paths above are read from that base instead; a base that is not `https` is refused with `usage_invalid_flag` unless its host is `localhost`, `127.0.0.1` or `[::1]`

#### Scenario: No credentials reach the release host

- **GIVEN** a saved Dify login, `DIFY_TOKEN`, or `GITHUB_TOKEN` in the environment
- **WHEN** the CLI talks to the release host
- **THEN** no request carries an `Authorization` header

#### Scenario: Broken checksum line

- **GIVEN** a checksums file whose line for this platform's asset is not `<sha256>  <asset name>`
- **THEN** the upgrade fails `upgrade_integrity` naming the asset and the checksums URL, with a hint to retry later or name a version; malformed lines for other assets are ignored

#### Scenario: Small requests time out

- **GIVEN** a release host that accepts a connection and never answers
- **WHEN** the CLI asks for the latest release or a checksums file
- **THEN** that request fails `network_connection` after 10 seconds; the binary download has no deadline and ends only on completion, failure or Ctrl-C

#### Scenario: Connection drops during the download

- **GIVEN** a release host that closes the connection before the whole build has arrived
- **THEN** the upgrade fails `network_connection` with a hint to check the connection and run the command again, and the partial file is removed

### Requirement: Change nothing unless the new build is whole and starts

The CLI SHALL leave the installed binary untouched on any failure before the swap, SHALL remove any staged file it did not install or leave one the system still holds to a later install, SHALL never let a file it cannot remove fail an upgrade or replace the error of one, SHALL install nothing after Ctrl-C unless the swap has already begun, and SHALL refuse what it cannot do before downloading.

#### Scenario: Checksum mismatch

- **GIVEN** a downloaded build whose sha256 differs from the checksums file
- **THEN** the upgrade fails `upgrade_integrity`, exit 1, the staged file is removed and the installed binary is unchanged

#### Scenario: New build does not start

- **GIVEN** a downloaded build that does not exit 0 from `version` within 10 seconds, including one that ignores the request to stop and exits 0 later
- **THEN** the upgrade fails `upgrade_integrity` and the installed binary is unchanged; that start check runs with a fresh empty config directory and without `DIFY_SERVER`, `DIFY_TOKEN` or `DIFY_WORKSPACE_ID`, so it never contacts a Dify server, and with the update notice off, so it never contacts the release host either

#### Scenario: Ctrl-C

- **WHEN** the user presses Ctrl-C while the CLI looks up a release, downloads a build or runs the start check
- **THEN** that step ends at once, the command exits 1, the staged file is removed and the installed binary is unchanged; a swap that has begun finishes

#### Scenario: Leftovers of a killed upgrade

- **GIVEN** a `.difyctl.upgrade.<pid>` file (`.difyctl.upgrade.<pid>.exe` on Windows) left beside the binary by an upgrade that was killed
- **WHEN** a later `upgrade` installs a build
- **THEN** that file is removed first; a file whose `<pid>` still runs and a file with any other name stay, and an `upgrade` that installs nothing removes nothing

#### Scenario: Folder not writable

- **GIVEN** a binary in a folder the user cannot write to
- **WHEN** the user runs `difyctl upgrade`
- **THEN** it fails `upgrade_unavailable` with a hint to use `sudo` or reinstall into a folder the user owns, before the download body is read, and never elevates itself

#### Scenario: Not a released build

- **GIVEN** difyctl running from source, or an `edge` or `dev` build
- **WHEN** the user runs `difyctl upgrade`
- **THEN** a source run fails `upgrade_unavailable` for every form of the command, and a non-stable build fails `upgrade_unavailable` unless the command names the version to install

#### Scenario: Windows swap

- **GIVEN** a Windows install whose `.exe` is running
- **WHEN** the upgrade swaps the file
- **THEN** the running `.exe` is renamed to `.difyctl.old.<pid>.exe` beside it and the new build takes its name, the old name is restored if the second rename fails, trying for up to 5 seconds and naming the file that holds the old build if it cannot be, a swap refused because another program holds either file is tried again for up to 5 seconds, and leftover `.difyctl.old.<pid>.exe` files are removed by a later `upgrade` that installs, once nothing runs that file and `<pid>` has ended

### Requirement: Announce a newer build without waiting for the network

After a command finishes, the CLI SHALL print one line on stderr when a newer stable build is known, and SHALL refresh that knowledge at most once every 24 hours in a detached background run of the hidden `difyctl refresh release` command. No command SHALL wait on the release host for the notice.

#### Scenario: Notice on an interactive terminal

- **GIVEN** a released stable `1.20.0` build that last learned of `1.21.0`, stderr on a terminal, and no `--json` or `DIFY_OUTPUT=json`
- **WHEN** any command other than `upgrade` finishes
- **THEN** stderr ends with `difyctl 1.21.0 is available (this is 1.20.0); run "difyctl upgrade"` and stdout is unchanged

#### Scenario: Silent for pipes, JSON and agents

- **GIVEN** stderr in JSON mode, by a pipe, `--json` or `DIFY_OUTPUT=json`
- **WHEN** any command finishes
- **THEN** nothing is printed, no state file is read and no check is started

#### Scenario: Background refresh

- **GIVEN** an interactive stable build whose last check is older than 24 hours or missing
- **WHEN** a command finishes
- **THEN** the CLI records the check time first and then starts `difyctl refresh release` detached with its output discarded; that run records the latest release version, so a failing check cannot start another one on every command; the result shows from the next command on

#### Scenario: Opt out

- **GIVEN** `difyctl set config upgrade.notice false`, or `DIFYCTL_NO_UPDATE_NOTIFIER` set to any non-empty value
- **THEN** no notice is printed and no check is started; source runs and `edge` or `dev` builds never print one either
