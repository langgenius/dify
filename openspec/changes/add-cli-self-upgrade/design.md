# Design

## Context

difyctl is a Bun-compiled single binary for five targets, attached to Dify GitHub releases as `difyctl-v<v>-<target>[.exe]` with a `difyctl-v<v>-checksums.txt` sha256 manifest. The installer scripts already download and verify these assets. `src/skills/` shows the shape a small capability takes in this CLI: a source type, an installer function, and a thin command.

## Goals / Non-Goals

**Goals:**

- Replace the running binary safely on Linux, macOS and Windows.
- Keep the release location swappable behind one port, so a future registry is one new file.
- Never slow down an ordinary command for the update notice.

**Non-Goals:**

- Signing, non-stable channels, package-manager awareness, automatic installs.

## Decisions

### 1. One port: `ReleaseSource`

`release(version?)` answers the build to install (latest when no version), and `download(release, signal)` returns its bytes. `runUpgrade(request, deps)` in `src/upgrade/upgrade.ts` owns every decision and imports only the error module. `releaseSource()` in `src/upgrade/source.ts` is the only place that names `githubReleases`. The installer and the start check are plain functions passed in, faked in tests.

**Alternatives considered:**

- Separate ports for the installer, probe and recorded state: rejected because only the release source is expected to change.

### 2. Release pages, not the REST API or a manifest

The `releases/latest` redirect names the latest tag, which is the difyctl version by convention. The checksums file both proves a build exists for this target and gives its sha256.

**Alternatives considered:**

- GitHub REST API: rejected for the 60 requests per hour unauthenticated limit and because the CLI must not read `GITHUB_TOKEN`.
- A new manifest asset: rejected because it needs a pipeline change and would not cover existing releases.

### 3. Stage beside the binary, then rename

The download is written to `.difyctl.upgrade.<pid>[.exe]` in the binary's own folder with the binary's mode, so the swap is one rename on the same filesystem. Writing in place would leave a stale code signature that macOS kills. On Windows the running `.exe` is renamed aside first and restored if the second rename fails; the aside copy is swept by a later run. A folder the user cannot write to fails when the staged file is opened, before the download body is read. Per-process staged names and an atomic rename make a run lock unnecessary.

### 4. Start check without a Dify server

The staged build runs `version` with a fresh empty `DIFY_CONFIG_DIR` and without `DIFY_SERVER`, `DIFY_TOKEN` and `DIFY_WORKSPACE_ID`, with a 10 second timeout. Without that, a logged-in `version` would call the Dify server and an unreachable server would stall the upgrade. CI only smoke-tests linux-x64 before publishing, so this check is what catches a broken build for the other targets.

### 5. Update notice as a deferred plugin

The `upgrade-notice` plugin owns `<config dir>/upgrade.yml` (`latest`, `checked_at`). `main.ts` defers its `announce()` so it runs after the command and its failures are swallowed like every deferred cleanup. It returns before reading any file unless stderr is in text mode, then stays quiet unless the build is a released stable one, the command is not `upgrade`, `upgrade.notice` is on and `DIFYCTL_NO_UPDATE_NOTIFIER` is unset or empty. A stale or missing check time is stamped before the detached, hidden `difyctl refresh release` starts, so a failing child cannot start a new child on every command. That hidden command, not `upgrade --dry-run`, records the latest version: `--dry-run` is a read-only question and changes nothing on disk.

## Risks / Trade-offs

- The Dify tag must equal the difyctl version. If a release breaks it, `upgrade` reports that no build exists; it cannot install a wrong build.
- sha256 proves a complete download, not who published it; this is the same trust as the installer scripts. Signing is left for a future registry.
- Interactive commands pay about 2 ms for two small file reads, and about 3 ms once a day to start the check. Windows process start time is not yet measured.
