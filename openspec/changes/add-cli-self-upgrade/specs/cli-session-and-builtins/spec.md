# Spec Delta

## MODIFIED Requirements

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

#### Scenario: End-to-end replay

- **GIVEN** a fresh config directory and a synthetic server publishing `describe.workspace` and `get.widget_record`, where the workspace-describe reply carries `{id, name}`
- **WHEN** the user signs in with `login --server <url>`, pins a workspace with `use workspace <id>`, runs `difyctl help` to see the operation, inspects it with `difyctl help get widget_record`, then runs `difyctl get widget_record --widget-id <id>`
- **THEN** the CLI fetches and caches the catalog once, fills the workspace pin, sends exactly one well-formed widget operation request carrying bearer token and catalog fingerprint — other operations such as the workspace-describe call being separate requests — prints the response as JSON on stdout, and a later `logout` removes the token, cache and login so the next invocation behaves as logged out
