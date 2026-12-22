# Explore Recommendations and Trials

## Purpose

Define the observable contract for Explore discovery and trial execution: recommended app and Learn Dify catalog querying and source fallback, Explore banners, recommended app details and published Agent package exports, read-only app and workflow template previews, and quota-governed trial execution and file/audio support.

## Requirements

### Requirement: Discover Explore recommended apps and Learn Dify catalogs

Listing Explore recommended apps and `learn-dify` SHALL normalize unsupported `language` values to `en-US` and route to `remote`, `db`, or `builtin`. In `remote` mode, fetch or decode errors SHALL fall back to `builtin` (and an empty recommended list SHALL fall back to `builtin` `en-US`). In `db` mode, unlisted, non-public, and site-less apps SHALL be omitted, missing languages SHALL fall back to default, and categories SHALL preserve a valid configured string sequence or sort lexicographically.

#### Scenario: Remote catalog unavailability falls back to built-in catalog and unsupported languages default to en-US

- **GIVEN** the recommended catalog source is configured as `remote` and the remote catalog endpoint is unreachable
- **WHEN** an authenticated user requests Explore apps with unsupported language `"xx-YY"`
- **THEN** the query normalizes the language to `"en-US"` and serves results from the built-in catalog

### Requirement: Compute trial eligibility and list Explore banners

Each recommended entry SHALL set `can_trial` to true only when trial execution is enabled globally, a trial record exists, and (for `agent` mode) an active runnable workflow-callable snapshot exists. Listing Explore banners SHALL return an empty list when banners are disabled, and otherwise return enabled banners ordered by `sort` for the requested supported language (falling back to `en-US` when empty).

#### Scenario: Agent trial eligibility requires an active runnable snapshot and disabled banners return empty

- **GIVEN** trial execution is enabled, a listed `agent` app has a trial record without an active runnable snapshot, and Explore banners are disabled
- **WHEN** an authenticated user lists Explore recommended apps and Explore banners
- **THEN** the `agent` app reports `can_trial: false` and the Explore banner list is empty

### Requirement: Inspect recommended app details and export published Agent templates

Recommended app detail SHALL query the active catalog (in `remote` mode, authoritative non-success responses return not found without falling back to `builtin`) and return `can_trial`, `export_data` (DSL for non-Agent apps; empty string for `agent`), and `version_id` or `package_url`. Exporting an `agent` template (`ifpkg` or `yaml`) SHALL require a public, listed Agent in a non-archived workspace whose active runnable snapshot matches `version_id`, returning an uncached response (`no-store`).

#### Scenario: Stale version or unlisted Agent template export is rejected as not found

- **GIVEN** a listed public Agent template whose active published snapshot ID is `V2`
- **WHEN** a caller requests package export with a stale `version_id` `V1`, or for an unlisted Agent app
- **THEN** the export is rejected as recommended app not found

### Requirement: Preview recommended and trial app definitions without consuming quota

Preview endpoints (site, parameters, detail, agent composer, workflow, datasets) SHALL admit normal-status catalog or trial apps regardless of trial enablement or quota. Site preview SHALL reject missing sites or archived owners; detail SHALL mask tool secrets, list deleted tools, and preserve `agent-chat` compatibility without mutation; workflow preview SHALL mask secret environment variables and display Agent routes; dataset preview SHALL require non-empty `ids`.

#### Scenario: Preview succeeds when trial quota is exhausted while archived owner and empty dataset IDs fail

- **GIVEN** a recommended app whose trial execution allowance is exhausted or disabled, and another previewable app whose owning workspace is archived
- **WHEN** a user previews the first app's parameters, workflow (with secret environment variables), and datasets without `ids`, and previews the archived app's site
- **THEN** parameters and workflow preview succeed with secret environment variables masked, dataset lookup without `ids` is rejected, and the archived owner's site preview is rejected

### Requirement: Enforce trial app quotas and execute trial apps

Trial apps MUST be enabled for execution, audio, suggestions, uploads and stop. Stop bypasses quota. Execution and audio SHALL reserve quota before model calls and refund early failures or missing speech results. Stream consumption does not affect usage. Execution SHALL enforce mode and force `auto_generate_name: false`. Uploads use the app's workspace. Every voice requires published TTS to be enabled.

#### Scenario: Concurrent requests compete for the last trial

- **GIVEN** an account with a single trial remaining
- **WHEN** two requests compete for that trial
- **THEN** only one invokes a model and the other fails with the trial limit error

#### Scenario: A member can stop their last trial workflow

- **GIVEN** a member has used their last trial on a running workflow
- **WHEN** the member stops it and attempts another run
- **THEN** their own workflow can be stopped and the next run is refused
- **AND** another member cannot stop that workflow

#### Scenario: Zero-limit trial permits first use then blocks second use while stop bypasses quota

- **GIVEN** a trial app configured with `trial_limit = 0` and an authenticated account with no prior trial usage record
- **WHEN** the account runs a chat generation, then attempts a second chat generation, and then stops an active task
- **THEN** the first generation succeeds and increments usage to `1`, the second generation is rejected as trial limit exceeded, and task stop is admitted without quota rejection

#### Scenario: Trial audio requires a normal app

- **GIVEN** a listed trial app whose status is no longer normal
- **WHEN** a member requests transcription or speech synthesis
- **THEN** the app is unavailable and no model is invoked

#### Scenario: A voice cannot enable disabled trial speech

- **GIVEN** a trial app whose published text-to-speech feature is disabled
- **WHEN** the caller requests speech with or without a voice
- **THEN** the request fails before model invocation and the caller retains the same quota

#### Scenario: Early audio MIME or provider failure does not consume trial quota

- **GIVEN** a trial app with remaining quota where the provider returns zero audio bytes, MIME inspection fails or provider credentials are uninitialized
- **WHEN** an authenticated account invokes text-to-audio or generation
- **THEN** the failure is returned and the account's trial usage count is not incremented

#### Scenario: Leading empty chunks precede valid speech

- **WHEN** a trial speech provider sends empty chunks followed by valid audio
- **THEN** the listener receives the complete audio and the account uses one trial

#### Scenario: Unavailable speech does not consume a trial

- **WHEN** a caller requests speech for a missing, inaccessible or blank reply
- **THEN** the response is JSON null and the model is not called
- **AND** the caller retains their remaining trials
