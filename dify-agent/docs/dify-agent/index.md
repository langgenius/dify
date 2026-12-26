# Dify Agent runtime

Dify Agent hosts native Pydantic AI runs behind FastAPI. Implementations remain
under `src/dify_agent`; there is no separate agent composition framework.

Each module declares Pydantic `Config`, `State`, and exactly one native
`Capability` or `Toolset`. The server registry maps a name to a module. Names
identify configuration, state and instances; aliases can use the same module
with independent state. New instances are created for every run.

`ctx.deps.layers[name]` contains JSON `config` and `state`. Config is read-only
within a run and comes from the current request. State belongs to its module;
validated models are copies, so mutations require explicit
`entry["state"] = state.model_dump(mode="json")` writeback. Stateful tools that
read and modify across awaits execute sequentially.

Limited Dify operations reserve from one event-loop-local counter store owned by
that native run, not lifespan Services or Redis. The owner closes admission when
it observes cancellation and seals a detached reservation summary after native
cleanup. Only this final summary enters terminal events for logs and history;
session snapshots never restore or share counters. Redis still owns ordinary
run/events/cancellation/idempotency persistence. Active execution and counters
have no crash-recovery or cross-process handoff contract.

`deps.services` borrows lifespan clients and server settings. `deps.resources`
holds only operation leases, shell sessions and temporary credentials. The
capability that acquires a resource releases it in `wrap_run` using `finally`,
including failures and cancellation. The API owns durable Binding/Workspace
retirement and saves snapshots in the owning session.

Registered production names are `agent_soul_prompt`, `workflow_node_job_prompt`,
`workflow_user_prompt`, `agent_app_user_prompt`, `execution_context`, `runtime`,
`shell`, `config`, `history`, `llm`, `tools`, `core_tools`, `knowledge`, `output`, `read_media`,
plus `prompt` and `user_prompt` convenience names. HTTP input cannot supply an
import path. Cross-module references live in Config, for example
`execution_context`, `runtime`, and `shell`; the loader validates their targets
before I/O. Instruction ordering is unspecified. Native capability ordering
preserves Runtime → Shell → Config resource scopes.

An enabled Local runtime requires a nonblank deployment auth token matching
shellctl. When shellctl path isolation is enabled, Landlock setup errors abort
the job before its user script executes. Deployment settings may explicitly
disable path isolation. See the [operations guide](guide/index.md) for setup.

If a referenced Local Home Snapshot is missing from the sandbox filesystem,
creating a Binding starts with an empty Home and logs a warning. This does not
restore lost files or change how an existing Binding is acquired.

Model, output type, current user content and initial history use explicit runner
assembly and native Agent arguments. Knowledge eager results stay in the user
role through a native model-request hook.

Set `signal_repeated_results` to `true` on the knowledge layer to append a repeat
hint such as “1 of 5 new” for overlapping generated-query results within one run (default `false`). Comparison
uses the displayed snippet and source labels, ignoring query, order and score.
When an attachment has a nonblank file ID, its signed source_url is ignored.
Other changes to returned file descriptors count as fresh evidence. This
does not attach files to the model request. Eager results are excluded. Fully
rendered observations seed the next comparison; clipped observations do not.
Hints are omitted when they would displace results. No lookup is skipped.

Tool dispatch, instructions and
capability hooks use native Pydantic AI interfaces.

`read_media` attaches image, audio, video or document content only when the model
explicitly calls it with a Dify `file` mapping or a workspace `path`. Tool media
outputs expose copyable handles in text. The LLM config's `supported_modalities`
declares `vision`, `audio`, `video` and/or `document`; an omitted or empty list
disables attachment. Authoritative download-request metadata controls format,
access and size checks. Runtime messages contain URLs or managed references;
managed files are resolved at the API model gateway. Remote URLs pass through
unchanged. Unsupported/inaccessible files become text observations, and a
provider content rejection before the first chunk retries once with text.
Only the latest four attachments remain active within a run; historical
attachments become locator-bearing text when the next run loads history,
including when the model or enabled modules change.

The sandbox's installed `dify-agent` CLI can read the saved Agent Soul system
prompt with `dify-agent config prompt pull [--to PATH]`. It writes UTF-8 text to
`./.dify_conf/prompt.md` by default and prints the file's absolute path. The text
includes raw, unexpanded mention markers; whitespace and line endings are preserved.
The prompt is fetched separately and is not included in the config manifest.

To persist an edit, use `dify-agent config prompt push [PATH|-]`. Omitting PATH
reads the default file; `-` reads stdin. Push fully replaces the prompt and prints
`{"prompt": "saved text"}` as JSON. Empty text clears it. A missing file, invalid
UTF-8, missing prompt field, or JSON null is an error. Local edits alone do not
change Agent configuration.

Authenticated `GET/PUT /agent-stub/config/prompt` exchange `{"prompt": "raw text"}`
with `GET/PUT /inner/api/agent-config/<agent_id>/prompt`. The Stub derives tenant,
agent, user, and version scope solely from the signed execution context. Reads
follow snapshot, shared-draft, and personal build-draft access rules. Writes are
allowed only to the current account's build draft and only replace
`AgentSoulConfig.prompt.system_prompt`. Later requests built from that draft use
the saved prompt and resolve its mentions; already-built requests keep their
prompt. Draft merge and publication retain their existing lifecycle.

See [run lifecycle](concepts/run-lifecycle/index.md),
[resources](concepts/runtime-resources/index.md), and the
[operations guide](guide/index.md).

## API-issued delegation

The optional `agent_call` capability exposes `call_agent`, `continue_agent_call`,
`query_agent_call`, `wait_agent_call`, `supplement_agent_call`, and
`stop_agent_call`. Its API-prepared Config contains an opaque capability,
safe versioned candidate Cards and a temporary-creation grant. Models select
stable target IDs; display names grant no authority. URL, inner key, Parent
scope and idempotency keys are never tool arguments. The layer borrows the
server's configured inner-API transport and uses the actual backend run ID.

When calling `call_agent` with `selector="temporary"`, the Parent can supply
an optional `task_name` such as `Quote comparison`. Thinking and Call logs use
the trimmed name, limited to 64 characters. A blank name leaves the Call
unnamed. Continuations inherit the original name. Configured Agent targets
ignore this field.

Both configured Dify children and temporary children can call
`deliver_agent_call_file` with a workspace `path` or a stored `reference`.
To name a single output, pass `variable_name="report"` and `variable_type="file"`.
To deliver an array, call the tool once per member with the same name,
`variable_type="array[file]"` and an explicit zero-based `variable_index`
from 0 to 9999. Names are trimmed and limited to 128 characters. Omit all
three fields for an unnamed file. The returned receipt is unchanged.

Questions and ready results enter the next model request, sharing one delivery
ledger with explicit waits. A question is counted as seen only after its
trusted update or wait result reached a successful model request. If that
question is still open, `wait_agent_call` returns `already_in_context` on the
first check without repeating its text. A new question or a terminal result
takes precedence. After an answer, refusal or expiry the same wait can receive
the next update. A proactive
supplement can carry new information or files. To answer a particular question,
pass its `question_sequence` to `supplement_agent_call`. Set `unavailable=true`
when the Parent cannot answer a Dify or temporary child's question. External
Agents use their original Task's supported input. After the user supplies
missing information, `continue_agent_call` can resume the context of a
finished or confirmed stopped Call. If stop confirmation is still pending,
the runtime allows up to three seconds for the previous Call to finish.
It reuses the original continuation key only after a definite refusal.
Expired input requests are informational and cannot accept a supplement.

A Dify or temporary child checks for unread supplements before submitting its
answer. When new input is waiting, the same Call reviews that input in order
and discards the provisional answer without repeating completed tools. If the
child seals its input first, the Parent receives a refusal even while the
terminal result is still in transit. An accepted supplement confirms admission
to that Call. It does not guarantee a successful answer if execution is
cancelled, times out or exceeds its limits. A child can perform at most eight
additional reviews.

Dify and temporary children can use `request_parent_input` with a question,
`completed_work` and any partial artifacts. Use `deliver_agent_call_file` for
actual file delivery. A reply to this question resumes the same Call. A
timeout (30 seconds by default, 60 maximum) or an explicit refusal ends the
child with the known work, missing input, artifacts and reason. It does not
run a model to infer an answer. Declared output formats still apply.

When this tool supplies the final result, the native `run_succeeded` event
also includes `data.agent_call_input_gap_reason`. Its values distinguish a
confirmed timeout (`parent_input_timeout`), an explicit refusal
(`parent_input_unavailable`) and an unconfirmed response
(`parent_input_unconfirmed`). The output retains the work, missing input,
artifacts and reason. Ordinary replies omit this marker even if they contain
identical JSON. Continuing a child starts a fresh run without the marker.

When the child has committed to this outcome, the Parent allows up to five
seconds for the terminal result to arrive before closing the remaining work.

When a Parent has delegated work, it checks for unseen questions before
publishing a final answer. While it decides, prospective answer text and
structured output stay private. Ordinary tool activity continues to stream.
A pending question redirects the same run to another model request, keeping
completed tool results and discarding the draft. The run fails if the check
cannot be completed or eight additional reviews do not suffice. The original
run deadline, cancellation and step limits apply throughout. A late question
cannot reopen a committed answer.

A wait timeout leaves the Call running. An execution deadline returns an
`ended` observation for that Call so the Parent can keep working while stop
confirmation is pending. A closed Parent cancels the native run
without another model request. Normal completion leaves lifecycle closure to
the API; native failure/cancellation makes a bounded best-effort close request.

Transport delivery tokens never enter model messages. Successful actual model
requests append private `agent_call` State receipts containing `call_id` and
`delivery_token`, together with `run_id`. These are checkpoint-eligible records,
not acknowledgements: the API must persist the SessionSnapshot before ACK and
close. A failed model request produces no eligible receipt. State contains no
capability or configuration. Child execution and file handoff belong to their
separate adapters; this layer does not submit directly to arbitrary recipients.
