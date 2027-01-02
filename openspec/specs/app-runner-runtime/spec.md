# App Runner and Runtime Host

## Purpose

Define the observable behavior of Dify's isolated App Runner and App Runtime Host execution boundary: how workflow, chatflow, pipeline, evaluation, and Studio draft runs are admitted and executed outside the API process; how runs delegate privileged capabilities (model invocation, tools, knowledge retrieval, sandbox compute, file access, and persistence) back to the Runtime Host without exposing database credentials or plaintext tenant secrets to the runner; how cooperative stop, replay attachment, and pause/resume behave; and how run-scoped KMS authentication (`RunToken` + JWKS) enforces least-privilege, per-run identity with zero-downtime key rotation across Docker Compose and Kubernetes deployments.

## Requirements

### Requirement: Admit and execute runs on the standalone App Runner

When the standalone App Runner is configured, the system SHALL dispatch eligible workflow, chatflow, pipeline, evaluation, trigger, and Studio draft runs to the runner while supporting blocking, streaming, and fire-and-forget admission modes. The runner SHALL reject malformed requests, enforce bounded concurrency, and refuse new admissions while draining.

#### Scenario: Published workflow or chatflow runs to completion on the standalone runner

- **GIVEN** a published workflow or chatflow revision and a healthy App Runner connected to the Runtime Host
- **WHEN** an authorized caller invokes the app in blocking or streaming mode
- **THEN** the runner admits the run, executes the graph against the authorized revision snapshot, streams or returns ordered execution events and final outputs, and settles terminal run state on the Runtime Host

#### Scenario: Studio draft and single-node executions honor caller scope

- **GIVEN** an authorized Studio debugger caller running a draft workflow or a single node
- **WHEN** the caller invokes the draft or single-node execution on the runner
- **THEN** the runner executes only the authorized draft or target node scope and returns detailed node execution results without persisting published run artifacts outside the draft scope

#### Scenario: Saturated runner rejects admission without disrupting active runs

- **GIVEN** all runner worker slots and admission queue capacity are occupied by active runs
- **WHEN** a new run admission request arrives
- **THEN** the runner rejects the new request with a resource-exhausted error while active runs continue unaffected

#### Scenario: Draining runner rejects new admissions while finishing in-flight runs

- **GIVEN** a runner instance has entered drain mode
- **WHEN** a new run or resume request arrives
- **THEN** the runner rejects the new request as unavailable while allowing already admitted runs to finish or settle cleanly

### Requirement: Isolate runner execution from tenant secrets and direct database access

The App Runner SHALL operate without direct database credentials or plaintext tenant integration secrets. All external side effects and secret-bearing operations SHALL be delegated to the Runtime Host, and disconnecting a client observer SHALL NOT cancel an admitted run.

#### Scenario: Secret variables remain redacted on the runner

- **GIVEN** a workflow containing secret-typed environment variables or integration credentials
- **WHEN** the workflow executes on the App Runner and invokes a host-mediated HTTP, tool, model, or sandbox capability
- **THEN** the runner receives only opaque secret handles and never plaintext secret values, and the Runtime Host expands secret handles only inside the authorized outbound operation

#### Scenario: Disconnecting an observer does not abort an admitted run

- **GIVEN** a run has been admitted and is streaming events to an observer
- **WHEN** the observer disconnects before completion
- **THEN** the runner continues executing the run to completion and settles its terminal state on the Runtime Host

### Requirement: Bind every runtime callback to its authorized run scope

For every run-scoped capability call from the runner to the Runtime Host, the host SHALL verify that the referenced tenant, environment, application, revision, generation, run identifier, and actor match an authorized run owned by that tenant, rejecting any cross-tenant, cross-app, or unapproved resource reference.

#### Scenario: Cross-tenant or cross-app resource access is denied

- **GIVEN** an active run belonging to tenant A and app A
- **WHEN** a runtime callback attempts to read files, conversation history, knowledge bases, or variables owned by tenant B or app B
- **THEN** the Runtime Host rejects the call and returns no tenant B or app B data

#### Scenario: Unauthorized or missing revision publication is rejected

- **GIVEN** a run referencing a revision identifier or generation that is not published or does not belong to the specified app and tenant
- **WHEN** the runner requests revision artifacts or starts the run on the Runtime Host
- **THEN** the Runtime Host rejects the request with a not-found or precondition failure

### Requirement: Authenticate run-scoped runtime callbacks with short-lived KMS tokens

The system SHALL authenticate run-scoped Runtime Host callbacks with short-lived, KMS-signed asymmetric (`ES256`) run tokens (`RunToken`) verified locally against the KMS JWKS endpoint. Each `RunToken` SHALL bind the run's immutable identity, audience (`app-runtime`), and scope (`run:execute`). The Runtime Host SHALL support `legacy`, `dual`, and `enforce` modes, defaulting to `enforce` when KMS is configured.

#### Scenario: Enforced mode accepts valid KMS-signed run tokens

- **GIVEN** the Runtime Host is running in `enforce` mode with a configured KMS JWKS verifier
- **WHEN** the runner or worker calls a run-scoped Runtime Host operation with a valid, unexpired `RunToken` whose claims match the request's run identifier and identity
- **THEN** the Runtime Host authenticates and admits the operation without requiring a static shared API key on the run-scoped call

#### Scenario: Enforced mode rejects static shared keys and missing bearer tokens

- **GIVEN** the Runtime Host is running in `enforce` mode
- **WHEN** a caller invokes a run-scoped Runtime Host operation with only the static shared inner key or without a bearer token
- **THEN** the Runtime Host rejects the request as unauthenticated

#### Scenario: Enforced mode rejects cross-run or cross-tenant token replay

- **GIVEN** a valid `RunToken` minted for run R1 in tenant T1
- **WHEN** a caller presents that token on a Runtime Host call specifying a different `run_id`, `tenant_id`, `app_id`, `revision_id`, `generation`, or `user_id`
- **THEN** the Runtime Host rejects the request as unauthenticated

#### Scenario: Dual mode does not fall back to static keys when a bearer token is invalid

- **GIVEN** the Runtime Host is running in `dual` mode
- **WHEN** a caller presents an expired, malformed, or forged bearer token alongside a valid static inner key
- **THEN** the Runtime Host rejects the request as unauthenticated rather than falling back to the static key

#### Scenario: Runtime Host fails closed when enforced mode lacks a JWKS verifier

- **GIVEN** the Runtime Host is configured with `enforce` mode
- **WHEN** no KMS JWKS verifier is configured at startup
- **THEN** initialization fails with a configuration error rather than starting unauthenticated

#### Scenario: Runner rejects malformed run tokens at admission

- **GIVEN** an invocation or resume request carrying a `run_token` containing whitespace, control characters, or exceeding the maximum token length
- **WHEN** the App Runner validates the request
- **THEN** the runner rejects the request as an invalid argument before dispatching a worker

### Requirement: Rotate KMS signing keys without interrupting active runs

The KMS service SHALL manage signing keys using a three-stage Zero-401 rotation lifecycle (`PRE_PUBLISH`, `ACTIVE`, `VERIFY_ONLY`, `RETIRED`), persist signing keys encrypted at rest and active sessions in its dedicated database when persistence is enabled, and allow verifiers to refresh unknown key identifiers safely.

#### Scenario: Three-stage Zero-401 rotation preserves in-flight token verification

- **GIVEN** KMS has an `ACTIVE` signing key `v1` that signed an in-flight `RunToken`
- **WHEN** key rotation pre-publishes `v2` (`PRE_PUBLISH`), activates `v2` (`ACTIVE`, demoting `v1` to `VERIFY_ONLY`), and later retires `v1` (`RETIRED`)
- **THEN** during pre-publish both `v1` and `v2` appear in JWKS while new tokens still use `v1`; during activation new tokens use `v2` while `v1` tokens continue to verify; and after retirement `v1` is removed from JWKS and `v1` tokens are rejected

#### Scenario: Unknown key identifier triggers rate-limited JWKS refresh

- **GIVEN** the Runtime Host has cached JWKS containing only `v1` and KMS has rotated to `v2`
- **WHEN** a request arrives carrying a `RunToken` signed with `v2`
- **THEN** the verifier performs a singleflight JWKS refresh to fetch `v2` and verifies the token, while rate-limiting repeated refreshes for forged unknown key identifiers

#### Scenario: Signing keys and active sessions survive KMS restart

- **GIVEN** KMS is configured with a dedicated PostgreSQL database and master encryption key
- **WHEN** KMS generates its active signing key, encrypts the private key at rest, issues a session token, and restarts
- **THEN** KMS reloads the same active signing key and previously issued session token without invalidating in-flight callers or tokens

### Requirement: Authenticate callers to KMS across Docker Compose and Kubernetes

The KMS service SHALL authenticate callers before signing JWTs using environment-appropriate credentials and enforce least-privilege role ACLs on requested audience and scope.

#### Scenario: Docker Compose services authenticate via AppRole credentials

- **GIVEN** a Docker Compose deployment where `kms-init` provisions per-service AppRole credentials into a shared memory-backed volume
- **WHEN** `api` or `worker` logs in with its AppRole credentials
- **THEN** KMS issues a short-lived session token bound to that service's role policy, which the client caches and proactively renews before expiry

#### Scenario: Kubernetes workloads authenticate via projected ServiceAccount tokens

- **GIVEN** a Kubernetes deployment with KMS Kubernetes authentication enabled and namespace/ServiceAccount role bindings configured
- **WHEN** a workload presents its kubelet-rotated projected ServiceAccount token (`audience: dify-kms`)
- **THEN** KMS validates the token via the Kubernetes TokenReview API, maps the verified namespace and ServiceAccount to its role policy, and issues a short-lived session token

#### Scenario: Unauthorized audience or scope signing request is denied

- **GIVEN** an authenticated KMS caller whose role policy permits only audience `app-runtime` and scope `run:execute`
- **WHEN** the caller requests a JWT for a different audience or scope, or attempts to override reserved JWT claims
- **THEN** KMS denies the request as forbidden or invalid

### Requirement: Support cooperative cancellation, event replay, and pause/resume

The App Runner and Runtime Host SHALL support cross-replica cooperative stop, ordered event replay attachment, and durable pause/resume for scheduled and human-in-the-loop checkpoints.

#### Scenario: Cooperative stop cancels an active run across replicas

- **GIVEN** an active run executing on a runner replica
- **WHEN** a stop request is recorded for that run
- **THEN** the executing runner detects the stop intent, cancels graph execution, and settles the run in a terminal stopped state on the Runtime Host

#### Scenario: Observer replays ordered events by sequence number

- **GIVEN** a run that has emitted ordered execution events
- **WHEN** an observer attaches to the event stream after an earlier sequence number
- **THEN** the runner delivers subsequent events in sequence order without duplicating already-observed events

#### Scenario: Paused run resumes with a fresh run token and new attempt

- **GIVEN** a workflow run paused on a human-in-the-loop form or scheduled checkpoint
- **WHEN** an authorized caller resumes the run
- **THEN** the API mints a fresh `RunToken` for the resumed execution, the runner claims the checkpoint on the Runtime Host with that token, and execution continues under a new attempt identifier

### Requirement: Isolate worker state and bound worker reuse

Each Graphon worker process SHALL clear per-run credentials when a run completes and SHALL retire immediately after any failed, cancelled, timed-out, or dirty execution so state or credentials never leak across runs.

#### Scenario: Clean worker reuse clears run-scoped credentials between runs

- **GIVEN** a runner configured with worker reuse enabled (`worker_max_runs > 1`)
- **WHEN** a worker completes a clean run with `RunToken` A and accepts a subsequent run with `RunToken` B
- **THEN** `RunToken` A is cleared immediately when the first run exits and cannot be sent on any callback belonging to the second run

#### Scenario: Dirty or failed run retires the worker process immediately

- **GIVEN** a worker process executing a run that fails, is cancelled, times out, leaks threads, or exceeds its memory ceiling
- **WHEN** the run finishes
- **THEN** the supervisor retires that worker process immediately and replaces it with a clean worker
