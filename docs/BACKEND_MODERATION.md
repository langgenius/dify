# Strict moderation for model invocations

`ModerationService.check` is a reusable use case for the existing `keywords`,
`openai_moderation`, and `api` capabilities. It receives an admitted
`AppRequestContext`, a `ModerationRule`, text, and an `input` or `output` phase.
It does not depend on Flask, persistence models, or app queue managers.

For an explicit policy, an enabled phase returns only after approval. Any
flagged verdict raises `ModerationRejectedError`, including API verdicts requesting
replacement rather than rejection. Explicit backend failures propagate.
Disabled phases perform no moderation I/O. Strict policies are selected when
assembling models. For a direct app invocation, an admitted Cloud AI-credit LLM
uses platform moderation. An app OpenAI rule can supply replacement text without
scheduling another OpenAI check. Other direct app invocations use tenant
moderation only for the configured app phases.

## Automatic platform moderation

`HOSTED_MODERATION_ENABLED` controls automatic platform moderation in Cloud and
defaults to false. It takes effect only when `DEPLOYMENT_EDITION=CLOUD`, matching
the edition boundary used to assemble AI Credits quotas. Non-Cloud deployments
ignore the switch. When disabled or outside Cloud, no automatic policy is
constructed or injected. Explicit model policies and app-level keyword/API
moderation remain available in every edition.

When enabled,
Cloud LLMs using a system provider with a current `TRIAL` or `PAID`
credit-pool quota automatically receive input and output moderation.
This includes `CREDITS` and legacy `TIMES` quotas, which reserve one credit per call.
This applies to manager-created models, credential-cache hits, and direct `ModelInstance`
construction, including exhausted or unlimited credit quotas. Cloud custom-key,
non-LLM, and token-based quota modes do not receive this automatic policy.

To enable platform moderation:

```dotenv
DEPLOYMENT_EDITION=CLOUD
HOSTED_MODERATION_ENABLED=true
HOSTED_OPENAI_API_KEY=<server-owned-api-key>
```

The platform calls OpenAI's `omni-moderation-latest` directly using the server-owned
key and optional `HOSTED_OPENAI_API_ORGANIZATION`. It posts an `input` array to
`/v1/moderations` on `HOSTED_OPENAI_API_BASE` (default host `https://api.openai.com`),
adding the `/v1` suffix to the base URL when absent. API and worker processes need
HTTPS egress to this endpoint through the SSRF-protected client. Requests use TLS
verification and do not follow redirects.

Platform moderation does not need a tenant plugin, tenant API key, or a hosted
OpenAI trial/paid provider. It never falls back to a plugin or tenant key. The
moderation service does not reserve or deduct user credits; the target LLM retains
normal accounting, including charges for consumed usage when its output is rejected.

An explicitly supplied policy supplements enabled platform moderation rather
than disabling it. When the switch is off, only the explicit model policy applies
at model assembly.

### Batch transport and verdict cache

The service deduplicates exact segments, looks up existing verdicts, and sends
only misses. API and worker processes accept these positive integer settings:

| Environment variable | Default | Scope |
| --- | ---: | --- |
| `MODERATION_NON_STREAM_SEGMENT_SIZE` | 2000 | Characters per input or non-streaming output segment. |
| `HOSTED_MODERATION_BATCH_MAX_ITEMS` | 32 | Segments per platform moderation request. |
| `HOSTED_MODERATION_BATCH_MAX_TEXT_BYTES` | 131072 (128 KiB) | Combined UTF-8 text bytes per platform batch, excluding JSON overhead. |
| `HOSTED_MODERATION_BATCH_CONCURRENCY` | 1 (serial) | Maximum in-flight batches per check and shared fan-out workers per API/worker process (1–16). |
| `HOSTED_MODERATION_REQUEST_TIMEOUT_MS` | 5000 | Maximum time (1–120000 ms) for one admitted batch POST, including transport dispatch and reading its response body. |
| `HOSTED_MODERATION_CHECK_TIMEOUT_MS` | 15000 | One remote-check deadline (1–120000 ms) shared by all miss batches, including queueing, RPM admission, HTTP and reading the response bodies. |

These are local limits, not OpenAI limits. Batching never cuts a segment again:
an individually oversized segment is sent alone. Results must contain one
strict boolean per input, in input order. A true verdict rejects the invocation;
a missing or malformed result is an unavailable check, not approval. Streaming
checks and releases each existing buffer independently.

With concurrency above 1, multiple miss batches can call the synchronous
moderations endpoint in parallel. Each completion frees one slot without queuing
all remaining batches. Single batches (including streaming buffers) bypass the fan-out pool.
They send HTTP directly with cooperative sockets. With native sockets the caller waits on its
hub thread pool only until the deadline. Cache reads and writes stay on the caller. Each worker
process has its own pool, so concurrency alone does not limit fleet RPM or TPM. Each batch response
must still fit the client's 256 KiB cap. For a 500k-token input taking 30 s across 11 serial requests,
start in staging with concurrency 3, 128 items / 512 KiB per batch and a 15000 ms check
budget. Four waves of equally slow batches would take about 11 s; this is not a p95 estimate.
Each enabled check logs `elapsed_s` (caller wait in seconds, including verdict-cache I/O) and
`batch_count` (moderation POST attempts, including HTTP failures). Cache hits, denied RPM slots
and cancelled queued batches do not count. Parallel batches share one timing record; each
streaming buffer gets its own. Measure cold-cache latency, skips and HTTP 429s before tuning the budget.
At concurrency 1 a 15 s budget will not finish the same 30 s workload.

Redis stores only HMAC-SHA256 digests scoped to the tenant, credential,
endpoint, organization, and requested model, plus the boolean verdict. Positive
and negative verdicts expire after `HOSTED_MODERATION_CACHE_TTL` seconds
(default 600; 0 disables caching without disabling batching). Cache hits do not
refresh the TTL. Provider failures are never cached. Failed cache reads are misses;
concurrent or repeated misses can trigger another check if RPM admission succeeds.
After an OpenAI alias update, older verdicts can be reused until expiry.
The cache and batch transport do not apply to tenant-configured app rules.

### Shared RPM admission

Every hosted `/v1/moderations` POST, including single streaming buffers, must first obtain
one slot in a rolling 60-second Redis window. Cache hits consume no slots; a sent request
still counts if the provider rejects it. Admission is independent of verdict caching and
never counts individual segments or tokens.

| Environment variable | Default | Scope |
| --- | ---: | --- |
| `HOSTED_MODERATION_RPM_LIMIT` | 5000 | Positive shared request budget for API and worker processes using the same Redis database and key prefix. |

Use the same RPM setting across processes sharing a counter. Separate Redis databases or
prefixes **do not** share a counter: if deployments share a 5000 RPM upstream quota, split
that budget between them and leave headroom for any other clients. RPM is independent of TPM.

Both admission paths reuse the application's Redis client and connection pool. With gevent-patched
sockets, the sending greenlet queries Redis directly. With blocking sockets (e.g. Celery prefork),
it offloads the query, not the quota retry wait, to its hub thread pool. A query can occupy a thread until
Redis I/O finishes. There is no separate RPM timeout: pool queueing, Redis and retries spend the same
`HOSTED_MODERATION_CHECK_TIMEOUT_MS` budget as HTTP. A Redis stall can consume all the remaining time.
If the next slot would arrive too late, the check skips immediately instead of sleeping until expiry.

If admission fails or the check budget expires, Dify skips
unchecked platform moderation without sending an unmetered request or caching an approval.
The guard logs the reason. A stalled Redis operation can conservatively consume an unused
slot after timeout, but it cannot send a late POST. Admission never adds a fresh HTTP budget:
HTTP pool, connect, write and read use the smaller of the remaining check budget and the per-request budget.
The request budget starts after RPM admission. A timeout makes the batch unavailable; no retry or
approval is cached. Native fan-out workers may remain blocked until their current I/O returns,
but they discard late verdicts. The check clock starts after verdict-cache lookup; cache I/O keeps its own Redis timeouts. Each streaming
buffer gets a separate check, not a new deadline for each batch within that check.

### Platform backend unavailability

A recognized platform failure (missing credentials, RPM admission failure, invalid
endpoint, timeout, HTTP error, or invalid response) logs a scoped warning and lets generation or
delivery proceed for unclassified segments. A skip is not an approval and does
not populate the cache. A verified cached or live rejection still blocks.

Input and non-streaming checks stop submitting new batches in that phase once
a rejection or failure is observed. Queued work is cancelled where possible;
already running calls are collected only until the shared deadline. A blocking POST already in
flight may finish after its caller stops waiting. It cannot cache a late verdict or start another
request. Supervised native batch workers keep their executor slots until their I/O ends.
An unavailable batch does not mask a timely rejection from another in-flight batch.
On a streaming output failure, the rest of that stream
checks cached flags only, including its final partial buffer, so it does not
wait for repeated upstream timeouts. A new invocation can try OpenAI again.
Unexpected internal errors and explicit or tenant-configured policy failures
still propagate.

## App-level ownership and replacement

Chatbot, Completion, and legacy Agent Chat use their resolved model bundle to
select OpenAI moderation. App input and output handling use the same admission
check as model guard binding:

| Direct app invocation | Platform checks | App OpenAI rule |
| --- | --- | --- |
| Cloud, switch on, AI-credit LLM | Input and output, even without an app rule | No independent check; can supply a phase-specific preset |
| Cloud, switch on, other LLM | None | Tenant OpenAI for enabled phases |
| Cloud, switch off | None | Tenant OpenAI for enabled phases |
| Non-Cloud, either switch value | None | Tenant OpenAI for enabled phases |

Tenant OpenAI requires a workspace OpenAI plugin and custom credentials for
`omni-moderation-latest`. Its model resolution does not fall back to system
credentials or the platform gateway, even if the workspace prefers a system
OpenAI provider for other calls. Disabling an app rule or phase does not disable
mandatory platform checks. Each invocation enforces the available verdicts,
including those reused by the batch service.

Chatflows, Workflows, and remote Agent apps do not have a single local model
bundle representing their response. Per-model guards still apply to eligible
LLM calls at model assembly (including calls through the Agent LLM gateway).
This change does not add tenant checks to individual nodes or remote calls.
App-level OpenAI checks, where supported by those app types, continue to defer
when the Cloud switch is on; otherwise they use the tenant backend.

App checks and reply selection are stateless functions of admitted app
configuration. Startup injects a stateless policy port. There is no execution
record, context variable, failure queue, or model-to-response side channel.
Every model invocation still enforces its own policy before generation.

App input verdicts are handled before generation: direct-output rejection returns
the preset as a normal reply, while overrides continue with rewritten inputs.
App output verdicts are handled by the response consumer, not as node failures.
They replace the answer through normal message events and persist the replacement.

Internal model failures remain Graphon's responsibility. Retries, default values,
error branches, node events, and terminal status are not changed. A handled model
rejection or unavailable check never overrides a recovered answer. A later failure
is not reclassified using an earlier moderation outcome. Failed workflows retain
Graphon's native error contract; no exception type is reconstructed from text or
historical node events. This does not require changing Graphon or its dependency.

Keyword and API app rules still use `ModerationService.evaluate` and retain their
direct-reply and text-override semantics. They are independent policies, not
duplicate OpenAI checks, and cannot bypass platform moderation. Input backends
receive only string-valued variables and the query. Files, file lists, and other
non-text values are neither inspected nor sent to API extensions; they remain
unchanged for generation, including when an API overrides textual inputs.
File names, URLs, metadata, and binary contents are not moderation text.
Output checks run
sequentially on the response consumer without a worker or evaluation lock.
Streaming checks inspect only new segments; completion checks only an unchecked
tail, never the whole stream again. Direct replies replace the whole answer;
API overrides replace the flagged segment while retaining preceding output and
later deltas. Blocking output uses the non-stream segment size. Segments have no
overlap or cross-boundary context. Unchecked stream text is buffered rather than
displayed or sent to speech synthesis. A final short segment is checked before
delivery. Only already approved prefixes may be visible before a later replacement.
Before a Chatflow pauses for human input, its pending output tail is checked and
delivered before `workflow_paused`. The pause snapshot stores the approved or
replaced answer, so resumption does not lose buffered text or recheck the prefix.

Application entry points call the same stateless app adapters; no request wrapper
is required to enable the correct behavior. Standalone kernel callers without an
application container retain the factory fallback for keyword, API, and OpenAI
rules not deferred to the platform. If the caller has no resolved app model
bundle, only the Cloud deployment switch determines whether to defer OpenAI.

The plugin `/invoke/app` entry uses the same app generator behavior. Invocation
validates tenant ownership before model work. Nested or subsequent requests have
no accumulated moderation state to inherit.

Remote Agent LLM gateway calls do not transport local workflow node error types.
App response handling cannot infer a typed remote verdict from text. Other
configured app rules remain independent. A client-provided approval flag must
never skip platform checks.

In Cloud, for direct Chatbot and legacy Agent Chat generation, an enabled app
OpenAI rule uses its nonblank phase-specific preset when the platform rejects
the invocation.
These chat modes use the English default `This message can’t be processed.` when
no matching preset is configured, including when app moderation or its phase is disabled.
The default is resolved at runtime, not written into the app configuration.
Other app moderation backends retain their own verdict and replacement rules;
their presets are not reused for a separate platform rejection.

Chat replies use the existing `message` or `message_replace` event followed by
`message_end`, without exposing the rejected segment. A replacement covers the
entire answer, including any previously delivered prefix, and the stored answer
matches the replacement. Rendering it does not invoke a model or estimate token
usage again. Chatflow has no platform-exception-to-preset branch: model-node
rejections follow their configured node error strategy. Its own keyword/API
input and output verdicts still use normal App replacement handling, without
forcing an internal node failure over the workflow's own result.

A skipped platform check produces neither a content verdict nor an error reply.
Direct App check failures and unhandled typed model failures produce a safe
`moderation_unavailable` error. Internal workflow errors keep Graphon's native
projection. Historical unavailability cannot change a successful response or
reclassify an unrelated terminal failure.
No unavailable check becomes a preset or default chat reply.
Explicit non-platform model policy failures are also preserved. Completion,
Workflow, RAG, and other non-chat paths retain the normal moderation error when
there is no matching preset. Remote New Agent errors retain their existing
transport handling; arbitrary upstream errors are not inferred to be platform
rejections from their text.

Platform rejections emit warning logs containing tenant, app, and phase.
Moderated content and API keys are not included.

## Observability and tracing

Moderation checks emit OpenTelemetry spans under the `dify.moderation` tracer
when OpenTelemetry is enabled (and remain no-op spans otherwise):

- `moderation.llm.check`: wraps each LLM guard check (`dify.moderation.scope`
  is `platform` or `explicit`; `dify.moderation.phase` is `input` or `output`;
  `dify.moderation.mode` is `non_stream` or `stream`). Records
  `dify.moderation.outcome`, `dify.moderation.segment_count`, and on input
  checks `dify.moderation.message_count`. On rejection, records
  `dify.moderation.flagged_segment_indices`, `dify.moderation.flagged_categories`,
  `dify.moderation.flagged_message_indices`, `dify.moderation.flagged_message_roles`,
  and `dify.moderation.flagged_segments` (bounded JSON array with each flagged
  segment's position, role, text, source, categories, and scores). When a
  platform outage fails open, it records `dify.moderation.outcome=skipped_unavailable`
  and a `moderation.platform_unavailable_skipped` event.
- `moderation.hosted.check`: wraps `BatchedHostedModerationService.check_segments`,
  parenting Redis verdict-cache spans and batch spans. Records segment counts,
  `dify.moderation.cache_hit_count`, `dify.moderation.cache_miss_count`,
  `dify.moderation.batch_count`, `dify.moderation.rejection_source`
  (`cache` or `live`), `dify.moderation.flagged_count`,
  `dify.moderation.flagged_categories`, `dify.moderation.flagged_segment_indices`,
  and `dify.moderation.flagged_segments`. Cache read/write errors add
  `moderation.cache.error` events to the active span.
- `moderation.hosted.batch`: wraps each `OpenAIHostedModerationClient.moderate`
  batch call (including concurrent fan-out worker threads via copied trace
  context), parenting RPM limiter and HTTPX spans. Records
  `dify.moderation.model`, `dify.moderation.batch_item_count`,
  `dify.moderation.batch_text_bytes`, `dify.moderation.in_batch_worker`,
  `dify.moderation.rpm_wait_count`, `dify.moderation.rpm_wait_ms`,
  `dify.moderation.http_status_code`, `dify.moderation.flagged_count`,
  `dify.moderation.flagged_categories`, and `dify.moderation.flagged_segments`
  (with per-segment OpenAI `categories` and relevant `category_scores`).
- `moderation.evaluate`: wraps enabled `ModerationService.evaluate` calls for
  app-level and explicit tenant rules (`keywords`, `openai_moderation`, `api`),
  recording `dify.moderation.rule_type`, `dify.moderation.phase`,
  `dify.moderation.flagged`, `dify.moderation.action`,
  `dify.moderation.flagged_segments` (when flagged), and `dify.moderation.outcome`.

Spans never record credentials or unsanitized third-party gateway error
messages. Flagged segment text in `dify.moderation.flagged_segments` is capped
in count and length and respects `ENTERPRISE_INCLUDE_CONTENT` (when disabled in
Enterprise, `text` is omitted while indices, roles, categories, and scores are
still recorded).

## App errors

Model-bound guards adapt moderation failures to the existing `AppGenerateError`
contract, so task error handling preserves them and response converters emit
the usual SSE `error` event. Console clients use their existing error toast:

Application errors carry stable moderation identifiers and safe messages, not
HTTP status codes or response payloads. HTTP handlers and the SSE response
converter convert them to dedicated HTTP exceptions only after reply replacement
has been considered. Those HTTP exceptions own the status, public error code,
and description, keeping HTTP and SSE mappings consistent. App input and output
backend failures (including missing tenant OpenAI credentials) use the same
unavailable error; private diagnostics remain in the cause and server logs,
never in the client-facing response.

| Condition | Code | Event status | Message |
| --- | --- | --- | --- |
| Content rejected | `moderation_rejected` | 400 | The configured rejection message, or the phase-specific fallback |
| Check unavailable or failed | `moderation_unavailable` | 503 | This message can’t be processed right now. Please try again later. |

These statuses describe the SSE error payload, not the HTTP status of an already
opened stream. Non-streaming requests on Console, Service API, and Web API return
the same codes and messages with the corresponding HTTP status. Check failures
retain their original cause in backend logs but
never expose platform credentials or backend diagnostics to clients. Provider
generation failures retain their existing classification. When an error is
surfaced, approved segments remain visible; neither error delivers the rejected
or unchecked segment.
Chat apps may render a platform rejection using a matching preset or the default
reply described above instead of returning this error payload.

App output evaluation failures use the same `moderation_unavailable` contract.
The response consumer immediately stops consuming queued output, persists the
message's error status, and emits the existing error event. The handler retains
the first failure without locks; completion cannot retry it into approval.
Already delivered app-level output is not retracted by this error; platform
model guards continue to check segments before delivery.

## Model invocation

Obtain the service from the composition root and bind the policy during model
assembly. Individual model invocations never accept a moderation override:

```python
from core.plugin.impl.model_runtime_factory import create_plugin_model_assembly
from extensions.application_services.moderation import build_llm_moderation_guard
from extensions.ext_application_services import application_services
from graphon.model_runtime.entities.model_entities import ModelType
from machinery.context import AppRequestContext
from services.moderation_service import ModerationRule

guard = build_llm_moderation_guard(
    AppRequestContext(tenant_id=tenant_id, app_id=app_id),
    service=application_services().moderation,
    rule=ModerationRule(
        type="keywords",
        config={
            "keywords": "blocked phrase\nanother phrase",
            "inputs_config": {"enabled": True, "preset_response": "Input rejected"},
            "outputs_config": {"enabled": True, "preset_response": "Output rejected"},
        },
    ),
)

assembly = create_plugin_model_assembly(tenant_id=tenant_id, moderation=guard)
model_instance = assembly.model_manager.get_model_instance(
    tenant_id=tenant_id,
    provider=provider,
    model_type=ModelType.LLM,
    model=model_name,
)
result = model_instance.invoke_llm(prompt_messages=prompt_messages, stream=False)
```

Use the same configuration shape as app moderation. OpenAI uses
`type="openai_moderation"`; API extensions use `type="api"` with
`api_based_extension_id` scoped to the admitted tenant. An empty `app_id` is
allowed for non-app invocations; API extensions receive it unchanged. The guard
snapshots the configuration so later caller mutations cannot disable its checks.

`ModelManager.for_tenant(..., moderation=guard)`,
`create_plugin_model_manager(..., moderation=guard)`, and direct
`ModelInstance(..., moderation=guard)` construction support the same binding.
The policy follows every manager-created LLM, including cached credentials and
default-model resolution. It is exposed read-only on the instance, and mismatched
tenant bindings fail before credential resolution. Non-LLM capabilities do not
inherit LLM policies, so moderation-model calls do not recursively moderate themselves.

The assembly owner supplies a trusted scope for explicit policies. Automatic
selection uses trusted deployment and provider quota configuration, never
caller-provided request metadata. Raw plugin runtime/client interfaces remain
infrastructure, not moderated business entry points.

Both segment limits are required when constructing a guard. Production assembly
always provides the configured positive limits; there is no alternate unbounded
whole-stream buffering mode selected by an omitted limit.

## Guarantees and trade-offs

- Input checks precede model invocation and quota reservation. When the backend
  is available, all prompt roles, text parts of multimodal messages, and assistant
  tool arguments are inspected as independent non-stream segments without sending
  one oversized moderation request. Each platform-checked prompt message
  has its own segment sequence. The batch transport may reuse verdicts for exact
  segments, but it never changes message or segment boundaries. Platform-owned
  app response handling does not schedule another moderation request.
- Opaque Agent gateway dictionaries are inspected through validated copies. The
  original payload and provider-specific extension fields are forwarded unchanged.
- Output checks inspect completion text, tool arguments, and native structured
  payloads even when their message text is empty. Binary image, audio,
  video, and document content is not inspected by these text moderation backends.
- Tool names are checked in both streaming and non-streaming output, including
  name-only deltas. Streaming name fields are collected separately so repeated
  tool metadata cannot split the argument text being checked.
- Non-stream output is checked in independent segments of
  `MODERATION_NON_STREAM_SEGMENT_SIZE` characters before returning the original
  result, subject to the platform availability policy above.
- Streaming output is buffered until it reaches
  `MODERATION_BUFFER_SIZE` characters, then checked before its original
  chunks are released. The final partial segment is also checked before release.
  Provider chunks are kept intact, so a segment can exceed the configured threshold.
  A later rejection stops the stream and preserves earlier delivered segments;
  current model-level consumers cannot retract those bytes.
- Segmentation is the moderation boundary: each segment is checked independently,
  without carrying text across segment boundaries or rechecking the full document
  at completion. Content requiring cross-segment context may not be detected.
  Defaults are 2000 characters for input and non-stream output, and a 300-character
  buffering threshold for streaming output in both app-level and model-level moderation.
- Consumed model usage is settled before output checking, including rejected
  completions. A provider or moderation error is not an approval or a model retry.
- Structured output automatically uses the policy of its model instance. Workflow
  polling applies that same policy before task submission and to successful terminal
  results, after settling usage. Rejected inputs neither submit a task nor reserve
  model quota; rejected successful outputs do not refund consumed quota.
- The guard protects returned results, not provider-level observer callbacks.
  Callbacks must not independently publish unmoderated model content.
- Models outside enabled automatic platform moderation retain their existing invocation and
  streaming behavior unless an explicit policy is supplied.

The API adapter loads tenant-scoped extension records in a short repository
session, then decrypts credentials and performs HTTP outside that session. It
requires an explicit boolean `flagged` field in every API verdict.

## RAG failure handling

`ModerationInvocationError` identifies model moderation failures without exposing
application-service dependencies to RAG consumers. Rejection and any
unavailability propagated by a strict policy or an unexpected failure remain
terminal, not best-effort empty results. Recognized platform outages are handled
at the model guard, not by RAG. Input failures precede model usage; output
failures retain consumed model charges.

QA formatting propagates moderation failures in preview and indexing mode.
Bounded worker futures return failures to the indexing coordinator, which marks
the document as errored instead of completing an empty or partial QA index.
Workers retain ten-chunk batches, so a failed batch does not submit subsequent
batches or incur further model calls for them.
Ordinary QA generation failures retain their existing best-effort handling.

Function-call dataset routing also propagates moderation failures. Ordinary
routing failures may still yield no selected dataset, but moderation failure
must never be interpreted as a successful empty retrieval.

Automatic metadata filtering in both legacy RAG and KnowledgeFS stops on
moderation failures instead of continuing with no automatic conditions.
KnowledgeFS emits a failed node event with the moderation exception type and
does not issue a retrieval request. Ordinary extraction and parsing failures
keep their existing fallback behavior.

Paragraph and parent-child summary previews preserve moderation failures from
their worker futures. Indexing-estimate adapters and application services pass
the shared moderation error contract through unchanged, so existing HTTP
handlers return `moderation_rejected` (400) or `moderation_unavailable` (503)
instead of a generic indexing-estimate error. Ordinary preview failures keep
their existing aggregated error messages.

Background summary generation records `ERROR` on the affected summary and does
not save or vectorize the failed LLM output. Other segments can still finish;
the original document's indexing status is independent of its summary status.
