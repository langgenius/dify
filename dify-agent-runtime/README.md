# dify-agent-runtime

Go implementation of the shellctl server and runtime utilities.

## Architecture

```
cmd/
  shellctl/          - main server binary (shellctl serve)
  sanitize-pty/      - tmux pipe-pane PTY sanitizer (stdin→stdout filter)
  runner-exit/       - post-drain SQLite exit recorder
  dify-agent-cli/    - cli tool talking to agent backend
  runner/            - process runner to bootstrap agent commands
internal/            - internal implementations
```

## Agent configuration prompt

The sandbox's `dify-agent` CLI uses the authenticated Agent Stub connection:

```bash
dify-agent config prompt pull                      # Save ./.dify_conf/prompt.md; print its absolute path
dify-agent config prompt pull --to ./prompt.txt
dify-agent config prompt push                      # Read ./.dify_conf/prompt.md; print saved prompt JSON
dify-agent config prompt push ./prompt.txt
printf '%s' 'New instructions' | dify-agent config prompt push -
```

Pull and push preserve raw UTF-8 text, including mention markers, whitespace,
and line endings. Empty input clears the prompt; a missing file is an error.
Local edits must be pushed to persist. Only the current account's build draft
is writable; snapshot and shared-draft configurations are read-only. Later
requests built from the draft use the saved prompt; already-built requests
retain their prompt. See the [runtime contract](../dify-agent/docs/dify-agent/index.md)
for the Agent Stub and inner API endpoints.

## Job execution modes

`POST /v1/jobs/run` accepts optional `mode` and `tunnel_id` fields:

- `pty` (default) keeps the interactive tmux PTY path. stdout and stderr are
  merged, sanitized, and written to `output.log`; the job accepts `/input`.
- `stdio` keeps tmux as the lifecycle owner but gives the child `/dev/null` as
  stdin and captures stdout and stderr through separate pipes. Public output
  and pagination read stdout from `output.log`; private diagnostics are written
  to `stderr.log`. A stdio job completes only after both streams reach EOF and
  does not accept `/input`.
- `tunnel_id` (optional) binds the job to an active reverse tunnel created via
  `POST /v1/tunnels`. `shellctl` validates the tunnel (returning
  `404 tunnel_not_found` if unknown or closed), injects
  `DIFY_AGENT_STUB_API_BASE_URL=unix://<RuntimeDir>/proxy.sock?tunnel=<tunnel_id>`,
  strips `DIFY_AGENT_STUB_AUTH_JWE` from the job environment, and passes
  `--ro-file <RuntimeDir>/tunnels/<tunnel_id>/token` to `shellctl-runner`.

The response models are identical in both modes. Use `stdio` for bounded,
machine-readable control commands and `pty` for interactive jobs.

## Job working directory

`POST /v1/jobs/run` accepts an optional `cwd`. Omitted or empty values use the
server's `DefaultCwd` (`$HOME` by default); relative paths resolve from
`DefaultCwd`. The directory must exist and, after resolving symlinks, be an
allowed root or one of its descendants. The default allowed roots are
`DefaultCwd` and `WorkspaceDir` (`SHELLCTL_WORKSPACE_DIR`, defaulting to
`/workspace`). Missing roots are skipped. Invalid directories and paths outside
all allowed roots return HTTP `400` with error code `invalid_cwd` before a job
is created, even when Landlock isolation is disabled. Accepted jobs use the
canonical directory for execution and temp space.

Set `SHELLCTL_ALLOWED_CWD_ROOTS` on the server to replace the default roots with
a comma-separated list of absolute paths, for example
`SHELLCTL_ALLOWED_CWD_ROOTS=/home/dify,/workspace`. Whitespace around entries is
trimmed. An unset or blank value uses the defaults; relative paths and empty
comma-separated entries fail server startup. Explicit roots also constrain
requests that omit `cwd`, so include `DefaultCwd` if those requests should run.

## Building

```bash
make build
```

Produces binaries in `bin/`:

### Building docker image

```bash
docker build -f dify-agent-runtime/docker/Dockerfile \
  -t dify-agent-runtime:latest \
  .
```

### Running a Local docker container

Set `SHELLCTL_AUTH_TOKEN` to a nonblank secret and configure the Agent Backend's
`DIFY_AGENT_LOCAL_SANDBOX_AUTH_TOKEN` with the same value.

```bash
docker run -d --name dify-agent-runtime \
  -p 15004:5004 \
  -e SHELLCTL_AUTH_TOKEN \
  dify-agent-runtime:latest \
  shellctl serve --listen 0.0.0.0:5004 --require-auth-token
```

`--require-auth-token` rejects a missing, empty, or whitespace-only final token
before service initialization. A nonempty `--token` overrides
`SHELLCTL_AUTH_TOKEN`; valid values are preserved unchanged. The flag defaults
to off in the shared image, so E2B and Enterprise may omit a shellctl token.

## Help text generation

Cli help can be generated and injected to dify-agent's system prompt.

```sh
make gen-cli-help
```

## Testing

```bash
make test
```

## Path Isolation

Each agent job runs inside a Landlock sandbox that restricts filesystem access:

| Access               | Paths (defaults)                                                                                              |
| -------------------- | ------------------------------------------------------------------------------------------------------------- |
| **Read-Write**       | `$HOME` and the job's `cwd` (also used directly as `TMPDIR`, `TMP`, and `TEMP`)                               |
| **Read-Write (dev)** | `/dev/null`, `/dev/zero`, `/dev/urandom`, `/dev/random`, `/dev/tty`                                           |
| **Read-Only + Exec** | `/usr`, `/bin`, `/sbin`, `/lib`, `/lib64`, `/etc`, `/proc`, `/opt/dify-agent-tools`, `/opt/homebrew`, `/snap` |
| **Read-Only (file)** | Per-job `--ro-file` paths (e.g., `<RuntimeDir>/tunnels/<tunnel_id>/token` when bound to a reverse tunnel)     |
| **Denied**           | Everything else (`/tmp`, other agents' homes, sibling tunnel token files, `/var`, `/srv`, etc.)               |

The runner sets `TMPDIR`, `TMP`, and `TEMP` directly to the job's `cwd`. It does not create a separate temp directory, so the active Workspace is both the working directory and temp space.

Path isolation requires the Landlock kernel feature. Linux >= 5.19 (Landlock
ABI v2) is recommended: there `$HOME` and `cwd` allow cross-directory `rename`
and `link` within their trees via `LANDLOCK_ACCESS_FS_REFER`. On ABI v1 kernels
(Linux 5.13-5.18) the runner falls back to Landlock V1: the same path
restrictions apply, but `REFER` cannot be granted, so the kernel denies all
cross-directory `rename`/`link` with `EXDEV`, including inside `$HOME`/`cwd`.
Most tools fall back to copy (e.g. `mv` does copy+unlink), but
hard-link-preserving copies (e.g. Local Home snapshots with cross-directory
hard links) and tools that require rename across directories can fail. On
kernels without Landlock the job still aborts with exit code 125.

Extra `SHELLCTL_LANDLOCK_RW_PATHS` grant read-write access without `REFER`, so
cross-directory renames and hard links within those extra paths or between
them and `$HOME`/`cwd` remain denied.

On Linux, `shellctl serve` also sets `PR_SET_DUMPABLE=0` after binding its
startup listeners (`proxy.sock` and the HTTP API socket) and before serving
requests. Deferring hardening until startup sockets are bound allows
seccomp user-notification supervisors (such as OpenShell) to inspect startup
`bind`/`listen` calls while still preventing same-UID job processes from
reading `/proc/<pid>/mem`, `/proc/<pid>/environ`, or attaching via `ptrace`.

### Environment Variables

See [here](./internal/envvar/envvar.go)

Requires Linux ≥ 5.13 with Landlock enabled (Linux ≥ 5.19 / Landlock ABI v2 recommended for `REFER`). When path isolation is enabled,
any Landlock setup error aborts the job with exit code `125` before the user
script executes. Deployments may explicitly set
`SHELLCTL_ENABLE_PATH_ISOLATION=false` to disable this restriction.

## API Routes

### Health & Reverse Tunnel

- `GET /healthz` — unauthenticated health probe returning
  `{"status": "ok", "capabilities": ["tunnel_v1"]}`.
- `POST /v1/tunnels` — authenticated endpoint that allocates a 128-bit
  `tunnel_id` and a 256-bit local `tunnel_token` persisted only in memory
  (SHA-256 indexed) and at `<RuntimeDir>/tunnels/<tunnel_id>/token` (`0600`).
  Returns `201 Created` with `{"tunnel_id": "..."}` and never returns
  `tunnel_token`.
- `GET /v1/tunnels/{tunnel_id}/stream` — authenticated WebSocket upgrade
  endpoint carrying a reversed HTTP/2 (`h2c`) connection where `shellctl` acts
  as the HTTP/2 client and `dify-agent` acts as the HTTP/2 server. Returns
  `404 tunnel_not_found` for unknown or closed tunnels. Local sandbox CLI
  requests arrive over the shared `<RuntimeDir>/proxy.sock` Unix domain socket
  authenticated by `X-Dify-Tunnel-Token` (or `Authorization: Bearer <token>` on
  `/difyctl/*`; both headers are validated and stripped unconditionally before
  forwarding). Unauthenticated `GET /difyctl/openapi/v1/_catalog` and
  `GET /difyctl/openapi/v1/_version` fall back to any active connected tunnel
  (returning `503 tunnel_unavailable` if none is connected). The shared image
  ships `/usr/local/libexec/dify-agent/difyctl` (invoked via
  `dify-agent difyctl`) and the read-only skill bundle under
  `/usr/local/share/dify-agent/skills/difyctl`. Supports a 30s reconnect grace window and a 5s pending wait for
  reconnection; in-flight requests are never auto-retried on disconnect
  (`502 tunnel_disconnected`).
- `DELETE /v1/tunnels/{tunnel_id}` — authenticated, idempotent teardown that
  closes the active stream, removes the token directory, and returns
  `204 No Content`.

### Home snapshot

Native save/restore of the runtime's Home directory (`$HOME`) as a tar+zstd
stream. One snapshot operation runs at a time per runtime (`409 snapshot_busy`
otherwise). **Neither endpoint imposes a size limit — callers own size policy
and must bound the streams in their own logic** (count bytes while reading a
save stream and abort at their cap; bound what they send to restore).

Each operation carries a total I/O deadline set by `SHELLCTL_SNAPSHOT_TIMEOUT`,
a Go duration string (`10m`, `15m30s`). It bounds how long a stalled peer —
connection open, nobody reading — can hold the single-operation gate; a peer
that closes the connection releases it immediately. Unset or empty uses the
built-in default; an unparseable or non-positive value fails startup rather
than falling back to it.

- `POST /v1/snapshot/save` — optional JSON body `{"excludes": [...]}`, gitignore
  syntax, matched at any depth; a malformed body is refused with
  `400 invalid_request`. The runtime's own state directory
  (`.local/share/shellctl`) is **always** excluded and no pattern can
  re-include it; an excluded directory is not descended into. The Workspace
  needs no such rule — it lives outside Home. Streams the
  Home as `application/octet-stream` (chunked). An empty Home is not a special
  case: it streams an ordinary archive with no entries. Success is signaled by
  trailers `X-Snapshot-Status: ok`,
  `X-Snapshot-Sha256`, `X-Snapshot-Bytes`; a cleanly terminated stream WITHOUT
  the `ok` trailer, or an aborted connection, is a failure.
- `POST /v1/snapshot/restore` — raw tar+zstd body, no parameters. Extracts
  into `$HOME` under `os.Root` (path traversal, absolute names, and symlink
  escapes are refused). Returns `{"entries": N, "bytes_written": M}`;
  `400 archive_malformed` for invalid input, `500 restore_failed` for
  non-format failures (e.g. filesystem or environmental errors). Restore is
  NOT transactional — a mid-stream failure can leave a partially restored
  Home, so callers must treat the sandbox as unusable and recreate it rather
  than retry into it. Archives are plain tar+zstd; the decoder caps the zstd
  window at 64 MiB, so foreign archives produced with long-window settings
  are rejected as malformed.

### Cold sandbox state

The gateway uses `POST /v1/state/save` and `POST /v1/state/restore` to
transfer a single tar+zstd stream with `workspace/` and `home/` roots.
Both endpoints require `SHELLCTL_AUTH_TOKEN` and share the Home Snapshot
operation gate, success trailers, and restore reply. `SHELLCTL_WORKSPACE_DIR`
sets the Workspace path and defaults to `/workspace`. State transfers get
at least 180 seconds, or `SHELLCTL_SNAPSHOT_TIMEOUT` when it is greater.

State restore replaces the contents of both writable directories on a fresh
runtime. Save excludes and restore preserves the default Home state path
`.local/share/shellctl` and the configured state and runtime directories
inside either writable root. This includes a state directory selected through
`XDG_DATA_HOME` on Linux.
The gateway discards the new Claim if extraction or verification fails.

## Dependencies

- Go 1.26 (including standard library `net/http` HTTP/2 client framing for reverse tunnels)
- `modernc.org/sqlite` (pure-Go SQLite driver, no CGO required)
- `github.com/coder/websocket` (WebSocket transport for reverse tunnels)
- tmux (runtime dependency, not a build dependency)
