# Dify Backend API

## Setup and Run

[`uv`](https://docs.astral.sh/uv/), Docker Compose, and the Node.js and pnpm versions pinned in the root `package.json` are required. Run the commands below from the repository root, with each long-running service in its own terminal.

### Using scripts (recommended)

1. Run setup for a new checkout (copies env files and installs dependencies). This overwrites `api/.env`, `web/.env.local`, and `docker/middleware.env`; preserve existing configuration before rerunning it.

   ```bash
   ./dev/setup
   ```

1. Review `api/.env`, `web/.env.local`, and `docker/middleware.env` values (see the `SECRET_KEY` note below).

1. Start middleware (PostgreSQL/Redis/Weaviate).

   ```bash
   ./dev/start-docker-compose
   ```

1. Start backend (runs migrations first).

   ```bash
   ./dev/start-api
   ```

1. Start Dify [web](../web) service.

   ```bash
   ./dev/start-web
   ```

   `./dev/setup` and `./dev/start-web` install JavaScript dependencies through the repository root workspace, so you do not need a separate `cd web && pnpm install` step.

1. Set up your application by visiting `http://localhost:3000`.

1. Start the worker service (executes queued async tasks).

   ```bash
   ./dev/start-worker
   ```

1. Start Celery Beat when scheduled tasks are needed. This is required when
   `KNOWLEDGE_FS_LIFECYCLE_WORKER_ENABLED=true` so provisioning and deletion
   outbox commands are dispatched to the lifecycle worker.

   ```bash
   ./dev/start-beat
   ```

### Environment notes

> [!IMPORTANT]
>
> When the frontend and backend run on different subdomains, set COOKIE_DOMAIN to the site’s top-level domain (e.g., `example.com`). The frontend and backend must be under the same top-level domain in order to share authentication cookies.

Leave `SECRET_KEY` empty to let Dify generate a persistent key in the storage directory. To manage it explicitly, generate a value with `openssl rand -base64 42` and set `SECRET_KEY` in `api/.env`.

### Hosted AI credits (Cloud)

`HOSTED_<PROVIDER>_TRIAL_MODELS` and `HOSTED_<PROVIDER>_PAID_MODELS` accept comma-separated model IDs. A workspace uses only its plan's list. `HOSTED_MODEL_CREDIT_CONFIG` sets prices by the same IDs (default: 1 credit); a price does not grant access.

For example, with OpenAI hosting credentials configured:

```dotenv
HOSTED_OPENAI_TRIAL_ENABLED=true
HOSTED_OPENAI_TRIAL_MODELS=gpt-4o-mini
HOSTED_OPENAI_PAID_ENABLED=true
HOSTED_OPENAI_PAID_MODELS=gpt-4o
HOSTED_MODEL_CREDIT_CONFIG=gpt-4o:0
```

A paid workspace can use hosted `gpt-4o` even with no remaining credits. A trial workspace cannot use it on hosted credentials, regardless of balance. To offer a model to both plans, include its ID in both lists. An empty list means **no name restriction** on the provider's hosted models; to close a bucket, turn off its `*_ENABLED` flag.

### Timezones and local-time conversion

The backend uses `zoneinfo` with the system IANA timezone database, falling back to the explicitly required `tzdata` package. `LOG_TZ` is validated when configuration loads. Valid names and aliases are accepted, and differently cased names such as `utc` and `asia/shanghai` are resolved to their canonical spelling when needed. Unknown nonempty values are rejected; they never silently fall back to UTC. Explicit `None` and empty-string values retain their existing unset behavior.

When parsing a local time without an explicit UTC offset, `parse_time_range` and the Time conversion tools apply these rules:

- A repeated time resolves to its **later occurrence**.
- A nonexistent time shifts **forward by the actual size of the timezone transition**, preserving its position within the gap. The returned local time is normalized to a real wall-clock time.

The `pytz` migration intentionally changes the repeated-hour choice in `Europe/Dublin`: `2024-10-27 01:30` now resolves to `01:30Z` (`01:30+00:00`), whereas the previous `is_dst=False` policy selected `00:30Z` (`01:30+01:00`). Both instants exist; the new policy consistently chooses by chronological order rather than by the timezone database's DST label. New York's existing later-occurrence behavior is preserved.

## CPython GC metrics

Enable `ENABLE_OTEL` and configure the existing OTLP metric endpoint. The standard
`SystemMetricsInstrumentor` supplies `cpython.gc.collections`,
`cpython.gc.collected_objects` and `cpython.gc.uncollectable_objects`, by generation.
GC metrics are independent of trace sampling and follow the existing worker-local
OTel initialization and `OTEL_METRIC_EXPORT_INTERVAL` (milliseconds, default 60000).
Preserve the existing `process.pid` and container resource identity when aggregating.

The small GC callback adapter adds:

| Metric | Meaning |
| --- | --- |
| `cpython.gc.count` | Scheduling counters, not live object counts |
| `cpython.gc.threshold` | Active GC thresholds |
| `cpython.gc.enabled` | Whether automatic cyclic GC is enabled |
| `dify.gc.duration` | Collection histogram in seconds, by generation and startup/runtime phase |
| `dify.gc.duration_samples_dropped` | Duration samples overwritten before collection, by generation |
| `dify.gc.startup_frozen_objects` | Cached startup snapshot; zero if freeze is disabled |

The GC callback only timestamps events and appends to a bounded 4096-sample buffer per
generation, so frequent young collections cannot overwrite full-collection durations.
An OTel observable callback publishes those samples into the histogram during the
existing SDK collection cycle. This avoids reentering SDK aggregation locks from GC,
without introducing a publisher thread, exporter or additional collection timer.
Check dropped samples when interpreting histograms. Native counters remain available
if the duration buffer overflows. The `startup` phase identifies the explicit
collection before freeze; the frozen-count gauge is absent until that decision.

Metric collection never calls `gc.collect()`, `gc.get_objects()` or
`gc.get_freeze_count()`; the last function walks the permanent generation in CPython
3.13. The startup helper reads it once and reuses the snapshot. This adapter targets
the GIL-enabled CPython runtime used by Dify.

With standard OTLP-to-Prometheus name translation:

```promql
# Full-GC wall-clock seconds per second, retaining worker labels.
rate(dify_gc_duration_seconds_sum{generation="2", phase="runtime"}[5m])

# Full-GC p95 across workers; sparse windows may contain too few observations.
histogram_quantile(0.95, sum by (le) (
  rate(dify_gc_duration_seconds_bucket{generation="2", phase="runtime"}[5m])
))
```

Correlate collection duration and frequency with CPU, RSS and request latency.
These metrics exclude ordinary reference-counting destruction; an uncollectable
count of zero does not reveal cycles retained by startup freeze.

## Testing

Test real production behavior with real objects. Do not use mocks, `SimpleNamespace`, or other shortcuts that bypass real testing.

Backend unit-test directories must exactly mirror the production code's relative directory structure, and filenames must match the production filenames with a `test_` prefix. For example, `api/libs/schedule_utils.py` maps to `api/tests/unit_tests/libs/test_schedule_utils.py`.

Apply the same rule to provider-local suites: `<provider>/src/<package>/module.py` maps to `<provider>/tests/unit_tests/src/<package>/test_module.py`.

Run from the repository root:

```bash
uv sync --project api --group dev
make test
make test TARGET_TESTS=./api/tests/unit_tests/<path>
make lint
make type-check
```

`make test` includes provider unit tests and runs controller tests separately. Integration suites are CI-only and are not expected to run locally. Test environment defaults live in `api/pyproject.toml` under `tool.pytest_env`; see the backend [agent guide](AGENTS.md) for package conventions.

## API contracts

Service API requests that resolve an EndUser are forbidden when the app's current
published workflow declares EndUser tool authentication. A caller-supplied `user`
identifier is not proof of personal authorization. This applies to both app API
keys and resource access tokens, before any EndUser is provisioned or logged in.
App/account-only operations remain available, and unpublished draft requirements
do not change access to the current publication.
Execution also checks the selected workflow version, including explicit historical
versions and graphs reloaded by queued or resumed tasks. These paths cannot bypass
the restriction by selecting a different publication after app-level admission.
An empty or malformed published graph blocks EndUser admission because the
Service API cannot determine the workflow's authentication requirements.

Service API audio requests validate input before provisioning an EndUser.
For speech synthesis, omit `user` when no identifier is available. A supplied
`user` must be a string. Supply nonblank `text` or a valid `message_id` UUID.
An empty UUID string is invalid even with text. A voice selection cannot enable
disabled speech synthesis. For transcription, missing, unsupported or oversized
uploads return the upload error before the speech feature check.

The [API schema guide](controllers/API_SCHEMA_GUIDE.md) owns schema changes and verification. Generate the OpenAPI specifications and TypeScript/Zod contracts through the workspace script:

```bash
pnpm -C packages/contracts gen-api-contract
```

Refresh the checked-in Markdown reference with:

```bash
uv run --project api python api/dev/generate_swagger_markdown_docs.py \
  --swagger-dir packages/contracts/openapi --markdown-dir api/openapi/markdown --keep-swagger-json
```

Update the backend schema owner and regenerate contracts instead of converting types manually or editing generated files.
