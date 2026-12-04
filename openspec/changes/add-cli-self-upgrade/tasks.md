# Tasks

## 1. Upgrade command

- [ ] 1.1 `src/upgrade/upgrade.ts`: `ReleaseSource`, `isNewer`, `runUpgrade`; verify with `pnpm exec vp test src/upgrade/upgrade.test.ts` using fake sources and installers.
- [ ] 1.2 `src/upgrade/install.ts`: stage, commit, discard and `sweepOld` for POSIX and Windows; verify with `src/upgrade/install.test.ts`, including the Windows cases on `windows-latest`.
- [ ] 1.3 `src/upgrade/github.ts`: the GitHub release-page source; verify with `src/upgrade/github.test.ts` against a loopback host, including timeouts, the https rule and asset names matching `scripts/release-naming.mjs`.
- [ ] 1.4 `src/commands/upgrade/`: flags, refusals, the start check and the JSON result; verify with `src/commands/upgrade/index.test.ts`.
- [ ] 1.5 `scripts/release-smoke.sh`: a copy of the built binary reinstalls its own version from a loopback host and still runs.

## 2. Update notice

- [ ] 2.1 `src/plugins/upgrade-notice/` and the `upgrade.notice` config key; verify with the plugin's tests (text-mode gate, opt-out, stable-only, stamp before start, stale-only refresh).

## 3. Hand checks

- [ ] 3.1 macOS arm64: upgrade a locally built older binary against real GitHub; `codesign -v` passes and no quarantine attribute is set.
- [ ] 3.2 Windows x64: upgrade from PowerShell and cmd, while another difyctl runs, and from a path with spaces; a protected folder gives `upgrade_unavailable`.
