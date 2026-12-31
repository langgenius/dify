# CLI Session and Built-in Commands

## Purpose

Define how the `difyctl` CLI client runtime selects its server and workspace, signs in with the browser device flow, stores and removes local sessions and tokens, caches the server catalog and recovers when it changes, and runs its built-in configuration and maintenance commands. This specification covers only the client runtime contract: not release installers or distribution infrastructure, not CLI-internal architecture, and not the server-side implementation of Dify services. Domain permission semantics of any business operation are out of scope; operations in examples are synthetic. Discovery of operations is owned by [CLI Command Discovery](../cli-command-discovery/spec.md); the catalog protocol is owned by OpenAPI Operation Catalog.

## Requirements

### Requirement: Select the environment and workspace

The CLI SHALL keep its state in a per-user config directory overridable with `DIFY_CONFIG_DIR`, and SHALL treat the `DIFY_SERVER`/`DIFY_TOKEN` pair as a complete non-interactive login, with `DIFY_WORKSPACE_ID` overriding the pinned workspace.

#### Scenario: Config directory

- **WHEN** the CLI resolves where to keep its state
- **THEN** the config directory is `${XDG_CONFIG_HOME:-$HOME/.config}/difyctl/` on Linux, `$HOME/.config/difyctl/` on macOS and `%APPDATA%\difyctl\` on Windows unless `DIFY_CONFIG_DIR` overrides it, and config and credential files are written mode `0600` with directories `0700`

#### Scenario: Environment login

- **GIVEN** `DIFY_SERVER=https://dify.example.com` and `DIFY_TOKEN=dfox_example` are set
- **WHEN** the user runs any operation command
- **THEN** the CLI calls `https://dify.example.com` with that bearer token without requiring any saved login file, while a server value alone — without a token — only says where to log in

#### Scenario: Token without server

- **GIVEN** `DIFY_TOKEN` is set but `DIFY_SERVER` is not
- **WHEN** any command runs
- **THEN** the CLI fails with a usage error explaining that `DIFY_TOKEN` requires `DIFY_SERVER` — `DIFY_SERVER` itself must be a valid `http`/`https` URL — before contacting anything

#### Scenario: Workspace selection

- **GIVEN** a saved login pinning workspace `ws-1` and `DIFY_WORKSPACE_ID=ws-2` set
- **WHEN** an operation input is assembled
- **THEN** the pin fills `workspace_id` as `ws-2`, the environment override winning over the saved pin

### Requirement: Sign in using a browser device flow

A new browser login SHALL require `--server <url>` — there is no default server — while `--resume` uses saved pending state. The CLI SHALL sign in through the OAuth device flow: request a device code, present the verification URI and user code, poll for authorization, and store the result.

```text
POST /openapi/v1/oauth/device/code
{"client_id": "difyctl", "device_label": "<hostname> (<first 8 characters of the installation id>)"}

POST /openapi/v1/oauth/device/token
{"device_code": "<device_code>", "client_id": "difyctl"}
```

#### Scenario: Blocking login

- **GIVEN** no saved login
- **WHEN** the user runs `difyctl login --server https://dify.example.com` and approves in the browser
- **THEN** the CLI requests the device code with `client_id` `difyctl` and a `device_label` made of the host's hostname (cut to 64 characters) and the first 8 characters of the config directory's installation id, the code reply carrying `{device_code, user_code, verification_uri, expires_in, interval}`, prints `verification_uri` and `user_code`, opens the URI in the system browser unless `--no-browser` was passed, polls until approval, stores the session and token, and prints `{server, email, account, workspace_id}`

#### Scenario: Poll disposition

- **GIVEN** a pending device authorization
- **THEN** polling uses the interval from the code response (defaulting to 5 seconds), `slow_down` doubles the interval up to 60 seconds, `authorization_pending` continues, `expired_token` fails with `auth_expired`, `access_denied` fails with `access_denied`, `approval_superseded` fails with `auth_expired` and saves nothing, and server 5xx answers retry with backoff from 1 second capped at 16 seconds for at most 5 attempts before failing as a server error; a host not implementing the flow is reported as such rather than looping

#### Scenario: Agent-style deferred login

- **GIVEN** an agent that cannot wait
- **WHEN** it runs `login --server … --no-browser --no-wait`, the user approves, and it later runs `login --resume`
- **THEN** the first command saves a pending login and exits with `{status: "pending", verification_uri, user_code, expires_in}`, the resume prints `{status: "pending"}` until approval, saves the approved login, clears the pending login on approval, denial or expiry, and — when nothing is pending — prints the saved login if its token is still present, or fails `not_logged_in`

#### Scenario: Login completion rules

- **GIVEN** a completed authorization
- **THEN** the approval reply is consumed for `{token, account?, subject_email?, default_workspace_id?}`: the login email derives from the account email or subject email, with a missing email failing as a server error, and the selected workspace becomes `default_workspace_id` or null. An expired operation bearer later produces `auth_expired` without any automatic token refresh. `--insecure` skips TLS verification and permits `http://` for local development. A new login replaces the saved one only once its own token has arrived: the old session is then revoked best-effort, a 401 on that revoke counting as already replaced, and cleared, so an abandoned or failed login keeps the saved one. A 401 on an operation names the possible causes (expired, logged out, or replaced by a newer login) and suggests one retry when another difyctl shares the config directory

#### Scenario: Working login is kept

- **GIVEN** a saved login to `https://dify.example.com` whose token the server still accepts
- **WHEN** the user runs `difyctl login --server https://dify.example.com` without `--force`
- **THEN** no device code is requested; the CLI reports `already logged in as <email>` on stderr and prints `{server, email, account, workspace_id, hints}`, where `hints` holds one `{summary, op: "login", input: {server, force: true}}` whose summary warns that a new login replaces the login of every difyctl sharing the config directory. The check calls `GET /openapi/v1/account` for a `dfoa_` token and the external-SSO app list for a `dfoe_` token; a 401, a missing or unreadable token, or a token of an unknown kind starts a normal login, any other failure fails the command, and `--force` skips the check

#### Scenario: Config directories are separate devices

- **GIVEN** two config directories on one host, each with its own `installation.yml`
- **WHEN** the same account logs in to the same server from each
- **THEN** the two logins send different device labels, so neither replaces the other's session, and each keeps its token in its own keychain entry; processes sharing one config directory share its one login

#### Scenario: Concurrent logins in one config directory

- **GIVEN** two logins running at once in one config directory
- **WHEN** both are approved
- **THEN** each poll that may collect a token and the save that follows it hold one lock in the config directory, and the server refuses a token a later approval replaced, so the saved login carries the live token. This holds while each login still has its device code: a config directory keeps one pending `--no-wait` login, so a second `--no-wait` start replaces the first one's code, and if that first code is then approved last, `--resume` fails with `auth_expired` and the user logs in again

### Requirement: Store or remove a local session

The CLI SHALL save the login in `login.yml` and the token in the OS keychain or a fallback file, never printing it, and `logout` SHALL revoke server-side best-effort before removing all local session state.

#### Scenario: Stored session shape

- **GIVEN** a completed login
- **THEN** `login.yml` in the config directory records `server`, `email`, `token_storage`, `account` (`{id, email, name}` or null), `workspace_id` (or null), `insecure` and `device_id` (the installation id at login, or null for a login saved before device ids), and tokens are never printed and are redacted wherever raw responses appear in error output

#### Scenario: Token storage detection

- **GIVEN** a host whose keychain probe round-trip fails, or Linux without a D-Bus session, or `login --no-keyring`
- **WHEN** the user completes login
- **THEN** the token is written to `tokens.yml` in the config directory and the login records `token_storage` `file` — the keychain is the default, verified at login time with a write/read/remove probe on an entry of its own, keyed by server host, email and the login's `device_id` (a login without one keeps the entry keyed by host and email), and Linux without D-Bus chooses the file outright because keyring contents would not survive the session

#### Scenario: Logout cleans everything local

- **GIVEN** a saved login with pinned workspace and cached catalog
- **WHEN** the user runs `difyctl logout`
- **THEN** the CLI clears any pending login first, sends a best-effort `DELETE /openapi/v1/account/sessions/self` — reporting but not failing on a revoke error — then on ordinary successful cleanup removes the cached catalog, the token and the saved login, answering `{logged_out: true, server}`; with no local login it fails `not_logged_in`

#### Scenario: Environment login is untouchable

- **GIVEN** the login comes from `DIFY_SERVER`/`DIFY_TOKEN`
- **WHEN** the user runs `login`, `logout` or `use workspace`
- **THEN** the command refuses rather than touching the environment-owned session

#### Scenario: Workspace pinning verifies membership

- **GIVEN** a signed-in user
- **WHEN** they run `difyctl use workspace <id>`
- **THEN** the CLI calls the `describe.workspace` operation with that `workspace_id`, requires the reply to carry `{id, name}`, saves the returned id as the pin, prints `{workspace_id, name}`, and refuses while `DIFY_WORKSPACE_ID` is set or the login comes from `DIFY_TOKEN`

### Requirement: Cache the selected server catalog and recover from changes

The CLI SHALL cache the catalog as raw bytes per server and send its fingerprint on authenticated requests. Discovery and explicit maintenance may refresh the catalog. After an operation request, the CLI SHALL retry at most once, only after a 412 `catalog_stale` or a 404 followed by discovery of changed catalog bytes.

#### Scenario: Cache mechanics

- **GIVEN** a signed-in CLI
- **THEN** the cache lives at `<config dir>/catalog/<host>.json` with `:` in the host replaced by `_`, writes replace the file atomically so a reader sees the whole old or whole new document, and an unreadable or invalid cache is a cache miss with a notice — never a dead end — that the next successful fetch replaces

#### Scenario: Fingerprint on the wire

- **GIVEN** any authenticated operation request
- **THEN** the CLI fetches the catalog with `GET /openapi/v1/_catalog` without sending the bearer token when the cache misses, fingerprints the raw bytes as lowercase hex SHA-256, sends that fingerprint in `X-Dify-Catalog`, and every request carries a `User-Agent` identifying the client and `Accept: application/json`

#### Scenario: Stale catalog recovery

- **GIVEN** a cached catalog the server no longer serves
- **WHEN** an operation request answers 412 `catalog_stale`
- **THEN** the CLI refetches the catalog, replaces the cache, rebuilds the request from the new catalog — a new binding of the same assembled input, not a revalidation of it — and retries exactly once, and the user sees the operation's normal result or failure

#### Scenario: 404 without catalog change is real

- **GIVEN** a 404 answer and a catalog refetch whose bytes equal the cache
- **WHEN** the recovery logic runs
- **THEN** the 404 surfaces unchanged with no retry — the retry happens only when the refetched bytes differ — and no other failure kind is ever retried

### Requirement: Run built-in configuration and maintenance commands

The CLI SHALL provide the local commands for version, config, cache, skill installation and self-upgrade described here and in [CLI Self-Upgrade](../cli-self-upgrade/spec.md), with two config keys: `http.timeout` defaulting to 30000 milliseconds, and `upgrade.notice` defaulting to `true`.

#### Scenario: Version

- **GIVEN** a signed-in CLI
- **WHEN** the user runs `difyctl version`
- **THEN** it prints `{client: {version, commit, channel, build_date}, server: {version, edition}}` with the server half from `GET /openapi/v1/_version` — omitted when logged out, and `server: null` with a notice when the server cannot answer

#### Scenario: Config round trip

- **GIVEN** no config file
- **WHEN** the user runs `difyctl set config http.timeout 5000`, then `get config http.timeout`, then `unset config http.timeout`
- **THEN** the set parses the value as JSON when possible and validates before saving, the get prints `5000` — bare `get config` prints the whole config plus the `config.yml` file path, while `set` and `unset` print nothing on stdout — and after unset the effective value is the default `30000` milliseconds, a positive integer; `set config upgrade.notice false` turns the update notice off the same way and accepts only a boolean; unknown keys fail with `config_invalid_key` naming the known keys, and invalid values fail with `config_invalid_value` without being saved

#### Scenario: Timeout bounds headers only

- **GIVEN** `http.timeout` of 1000 and a streaming operation whose server sends headers within a second but streams events for minutes
- **WHEN** the operation runs
- **THEN** the run is not cut off at the timeout: the deadline bounds only the wait for response headers, never the whole exchange

#### Scenario: Proxy and TLS settings

- **GIVEN** a process with HTTP or HTTPS proxy environment variables
- **WHEN** the CLI makes a server, device-flow or release-host request
- **THEN** it uses the configured proxy, honoring `HTTP_PROXY`, `HTTPS_PROXY`, their lowercase variants and `NO_PROXY` bypass rules; without proxy settings it connects directly. Browser login normalizes a bare server name to HTTPS and validates the verification URI before presenting it; HTTP and skipped certificate validation require explicit `--insecure` for browser login.

#### Scenario: Cache and skills maintenance

- **GIVEN** a signed-in CLI
- **WHEN** the user runs `difyctl refresh cache`, `difyctl delete cache` or `difyctl install skills <dir>`
- **THEN** refresh refetches the catalog, replaces the cache and prints `{ops, fingerprint, path}`; delete removes the cache file and prints `{cleared: true}`; install writes the built-in `difyctl` skill into the named skills root — replacing any existing `difyctl` folder whole, working offline with no sign-in needed — and prints `{wrote: [...]}` listing the written paths, with `--from <folder>` installing a local skill folder instead — and a set `DIFY_CACHE_DIR` produces only a notice that the cache follows `DIFY_CONFIG_DIR`

#### Scenario: Reject a symlinked skill entry file

- **GIVEN** an existing `difyctl` skill and a local source folder whose root `SKILL.md` is a symlink to a readable file
- **WHEN** the user runs `difyctl install skills <dir> --from <folder>`
- **THEN** the CLI requires `SKILL.md` to be a regular file, exits with code 2 and `usage_invalid_flag`, and leaves the installed skill unchanged

#### Scenario: End-to-end replay

- **GIVEN** a fresh config directory and a synthetic server publishing `describe.workspace` and `get.widget_record`, where the workspace-describe reply carries `{id, name}`
- **WHEN** the user signs in with `login --server <url>`, pins a workspace with `use workspace <id>`, runs `difyctl help` to see the operation, inspects it with `difyctl help get widget_record`, then runs `difyctl get widget_record --widget-id <id>`
- **THEN** the CLI fetches and caches the catalog once, fills the workspace pin, sends exactly one well-formed widget operation request carrying bearer token and catalog fingerprint — other operations such as the workspace-describe call being separate requests — prints the response as JSON on stdout, and a later `logout` removes the token, cache and login so the next invocation behaves as logged out
