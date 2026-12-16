# VoltAgent Runtime Design 02: Single-Thread Persistent Agent Loop Kernel

Back to VoltAgent Overview: [README.md](./README.md) · Core Concepts: [concepts.md](./concepts.md) · Global Decision Ledger: [../decisions.md](../decisions.md) (Related: **LD-2 / LD-3 / LD-5 / LD-6 / LD-7 / LD-9 / LD-12 / LD-13**)

---

## 1. Responsibilities and Minimal 4-State Machine

The default built-in Agent Loop runs inside the `voltagent-worker` process pool on `pydantic-ai` and `pydantic-ai-harness`, while a **Thread Runtime control shell** manages leases, checkpoints, non-blocking waits, the standalone `EgressGate`, on-demand `Machine` mounting, and config version switching. For external coding-agent harnesses (Claude Code / Codex / OpenCode / Pi), the same control shell drives **OAR** inside a designated `Machine` over the standalone Reverse-H2 Transport Channel ([06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §3).

### 1.1 `Thread` (Stable Logical Identity) vs. `Checkpoint / Harness Session` (Disposable Physical Execution State)

Following the conceptual layering in [concepts.md](./concepts.md) §2, VoltAgent explicitly separates a `Thread`'s **stable logical execution identity** from its **disposable, replaceable physical execution state**:

| Layer | Backing Entities & Data | Stability and Mutation Semantics |
| --- | --- | --- |
| **`Thread` (Stable Logical Identity)** | `voltagent_threads` (immutable `channel_id`, `resource_group_id`, optional opaque `profile_id`, `last_config_hash`), `Lease + fencing_token`, `voltagent_thread_machines` mounts, explicit `voltagent_channel_members` role, `last_consumed_channel_seq`, and continuous monotonic `voltagent_thread_events` | **`thread_id` remains stable across turn-boundary runtime config changes, cold context rebuilds, and underlying harness switches** -- mounted `Machine`s, `default_responder`, and downstream subscriptions remain intact |
| **`Checkpoint / Harness Session` (Disposable Physical Execution State)** | `voltagent_thread_checkpoints` with two physical localities: **`control_plane`** (Pydantic AI `ContinuableSnapshot` in PG, `host_machine_id = NULL`) or **`machine_local`** (OAR private session directory on a designated `rw` `host_machine_id`, with PG storing only pointer metadata; see [06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §3.3) | **Must be persisted within a turn** to protect tool side effects and crash recovery; **across turns, treated as a disposable, replaceable hot cache projection** -- on cold-GC expiry, corrupted-context reset, `host_machine_id` retirement/detachment/loss, or an underlying harness switch (e.g., Pydantic AI <-> Machine-hosted OAR), the old physical session is invalidated and a fresh baseline is rebuilt from `Channel` within the same `thread_id` per §2.3 (recording a `context_rebuilt` / `harness_session_rebuilt` / `harness_switched` audit event in `voltagent_thread_events`) |

### 1.2 Minimal 4-State Machine

Per **LD-2**, VoltAgent **completely eliminates** `CallDeferred` / `ApprovalRequired` and the blocking `waiting_deferred` state, leaving `Thread` with only 4 orthogonal states:

```mermaid
stateDiagram-v2
    [*] --> idle
    idle --> running : "deliver(wake) or approved PendingAction + acquire lease"
    running --> idle : "turn finished (@to reply / DONE) or cooperative cancel"
    running --> interrupted : "force cancel / worker crash / lease expired / worker draining"
    interrupted --> running : "resume (repair history + inject recovery notice)"
    idle --> archived : "resource_group retire / channel or thread archive / tombstone"
    interrupted --> archived : "resource_group retire / channel or thread archive / tombstone"
```

> Question-based HITL, high-risk tool approvals (`PendingAction`), Subagents, external orchestrators, and background jobs all follow the non-blocking pattern: tool calls close immediately upon dispatch, the Thread returns normally to `idle` (releasing its turn-scoped in-memory `MachineLease` and Thread Lease), and remains open to new messages, `steer`, or cancellation throughout the wait.

---

## 2. Continuous Checkpoints, `ToolEffect` Ledger, and Interruption/Rebuild Mechanisms

### 2.1 Checkpoint Granularity and Two-Phase Side-Effect Ledger

The runtime evaluates reusing the core abstractions of `pydantic_ai_harness.step_persistence` (`StepEvent`, `ContinuableSnapshot`, `ToolEffectRecord`), with every write guarded by a conditional `fencing_token` check:

1. **Consumption watermark against objective `Channel` history (`last_consumed_channel_seq`)**: `voltagent_channel_messages` is a multi-party, never-compacted objective fact log, whereas `voltagent_thread_checkpoints` (`ContinuableSnapshot`) is the subjective working memory of a single Thread evolving under compaction. After ingesting unread visible channel messages at turn start and at step-boundary `steer` points, the Worker atomically advances `voltagent_threads.last_consumed_channel_seq` and persists the Checkpoint with `fencing_token`, guaranteeing lossless catch-up after dormancy and zero duplicate injection after crash recovery.
2. **Model response persistence**: Each complete `ModelResponse` returned by the LLM is synchronously written to `voltagent_thread_events` (replies committed through `EgressGate` are atomically persisted to `voltagent_channel_messages`).
3. **Two-phase tool side-effect ledger (`voltagent_tool_effects`)**:
   - **Before** tool execution: synchronously insert `ToolEffect(tool_call_id, tool_name, idempotency_class, status="started")`;
   - **After** tool execution: persist `ToolReturnPart`, atomically update `ToolEffect.status = "completed" | "failed"`, and save the latest `ContinuableSnapshot(state="complete")`.
4. **Honest recording on abnormal exit**: Whether terminated by a tool exception, forced cancellation (`force`), process crash, or `worker_draining` timeout release, any persisted `ToolEffect(status="started")` objectively preserves the fact that "the call was dispatched and its outcome was not observed" and never fabricates a success or failure result; drafts not yet committed through `EgressGate` remain solely inside this Thread's `interrupted` Checkpoint and never pollute the `Channel`.

### 2.2 Interruption Recovery and System-Injected Notices

When an `interrupted` Thread is woken again to resume execution:

1. **Provider protocol validity repair (`is_provider_valid`)**: Scan the tail of the latest snapshot for unpaired `ToolCallPart` entries (corresponding to `ToolEffect.status == "started"` or forced truncation). Synthesize a matching `ToolReturnPart` (marked `interrupted_without_observed_result`) for each dangling call to satisfy OpenAI / Anthropic / Gemini message pairing constraints.
2. **Structured interrupt recovery notice**: Before the recovery turn starts, inject an explicit system recovery message into model context:

```text
[system:recovery]
The previous execution was interrupted at 2026-12-15T05:10:02Z (reason: worker_crash | force_cancelled | worker_draining).
The following tool calls had been dispatched before interruption and their outcomes were not recorded:
- call_id=tc_042 tool=shell_run (side effects may already have occurred)
Verify current state before retrying any non-idempotent action.
```

3. **`Machine` change notice (coordinated with LD-7 / LD-12)**: If a mounted `Machine` was explicitly retired or detached while the Thread was dormant, explicitly replaced by the host, or unilaterally reclaimed by the underlying cloud platform so that `acquire` raises `MachineLostError`, inform the model on wake or tool invocation via a structured notice/error (e.g., `[system:machine_detached] Machine "default" was detached or replaced; verify current environment before continuing.`), never silently fabricating an empty machine to proceed. Phase 1 does not implement cross-sleep physical reboot detection.
4. **Recovery policy**: Never blindly replay undecided non-idempotent tool calls automatically; configurable by policy to either continue running with the recovery notice above (so the model inspects state before acting) or pause awaiting human/upstream confirmation.

### 2.3 Cross-Turn Context Rebuildability (`Channel Replay Projection`)

Intra-turn execution relies on persisted `voltagent_thread_checkpoints` and `voltagent_tool_effects` to prevent replaying side effects after crashes. From a **cross-turn / long-term perspective**, however, as stated in §1.1, `Checkpoint / Harness Session` is **disposable, replaceable physical execution state** inside the same logical `Thread` identity and can be deterministically rebuilt from `voltagent_channel_messages` at any time. This supports: (1) cold Checkpoint pruning for long-dormant conversations; (2) one-click self-healing reset for corrupted context (`POST /v3/threads/{id}/rebuild-context`); (3) transparent recovery when a `machine_local` OAR Checkpoint's `host_machine_id` is retired, replaced, detached, or lost ([06-transport-mcp-and-oar.md](./06-transport-mcp-and-oar.md) §3.3); (4) seamless underlying harness switching within the same `thread_id` (e.g., Pydantic AI <-> Machine-hosted OAR, without changing `thread_id` or remounting `Machine`s); and (5) a new `Thread` joining or taking over an existing `Channel`.

The rebuild pipeline consists of 4 fixed steps:
1. **Fetch `voltagent_channel_messages` by Router visibility (up to the latest `seq = N`)**: `member | moderator` roles fetch channel-level `chat | action_card | system` records plus their own `from/to` records, while `direct` roles fetch only their own `from/to` records. If history exceeds the context window, retain the latest `K` records verbatim and run one pass of `SummarizingCompaction` over older records.
2. **Role mapping and provider alternation normalization**: For a cold rebuild of the same Thread, map `from == self` to `ModelResponse(TextPart("@to: ...\n<content>"))` and all other parties to `[from: ... | seq: ...]` `UserPromptPart` entries. When a brand-new Thread joins or takes over a channel, fold all historical replies into speaker-annotated context blocks (never impersonating hidden tool calls made by a previous Thread). Merge adjacent `UserPromptPart` entries to satisfy strict alternation constraints.
3. **Inject an honest rebuild notice**: Insert `[system:context_rebuilt]` (or `[system:channel_catchup]`) explicitly stating that context was rebuilt from `Channel` history up to `seq=N` and that raw intermediate tool outputs from earlier completed turns were omitted, preventing the model from hallucinating prior tool details (if the Thread was `interrupted` and its Checkpoint was corrupted or lost, also merge a summary of any unresolved `voltagent_tool_effects(status='started')`).
4. **Atomically commit the new baseline**: Persist the new `voltagent_thread_checkpoints` record with `fencing_token` and advance `voltagent_threads.last_consumed_channel_seq = N`; subsequent turns hit Prompt Cache directly without rebuilding again.

> **Single-Channel Immutability and Cross-Channel Context Continuation**: `voltagent_threads.channel_id` is **immutable** after creation -- a single `Thread` is never allowed to migrate across `Channel`s carrying implicit Checkpoint state (otherwise rebuilding from the destination `Channel` would permanently lose prior history from the original `Channel` and break both `voltagent_thread_events` ownership and `ResourceGroup` synchronized retirement boundaries). To carry conversation context into a new `Channel C2`, use **`Fork / Handoff`**: create a **new `Thread`** on `C2` and write a `message_kind="system"` summary/background seed at the start of `C2`, keeping `C2` 100% self-contained and rebuildable from a single source.

---

## 3. Fully Non-Blocking Durable Wait Model (LD-2)

Every tool invocation that must safely suspend the Agent Loop while waiting for an external result converges on a single pattern: **"close `ToolReturnPart` (returning a handle) + wake via delivery to the owning `Channel`"**:

### 3.1 Unifying Three Categories of Waits

| Wait Type | `ToolReturnPart` on Dispatch | Thread State While Waiting | Wake Return Path |
| --- | --- | --- | --- |
| **Question / Form HITL** | No special tool needed; the Agent emits a question/form message to its owning `Channel` (`@to: channel:<id>`, or implicit direct reply in pure 1:1 / `reply_to`) and finishes with `DONE` | `idle` (releases local `MachineLease`) | The human reply is written to that `Channel` (`message_kind="chat"`), waking the Thread |
| **High-Risk Tool Gate Approval (`PendingAction`)** | `{"status": "pending_approval", "action_id": "act_42"}` | `idle` (open to `steer` / cancellation at any time) | Persists a `message_kind="action_card"` approval card in the owning `Channel`; the approver's decision writes a high-priority inbox item `execute_approved_action` / `action_denied` to wake the Thread |
| **Long-Running External `ExecutionActor` (Subagent / External Orchestrator / Background Job)** | `{"status": "dispatched", "actor_id": "external_actor:job_9"}` | `idle` (releases lease; can concurrently handle other inputs or mid-flight `handoff`) | Mid-flight `handoff` or terminal `report` from the child actor is delivered as `message_kind="actor_signal"` (`to=thread:<self>`) to the parent Thread's owning `Channel` for targeted wake |

### 3.2 Three Engineering Guardrails for High-Risk Tool Approval (`PendingAction`)

For privileged tools that require human approval (or approval with edited arguments) before execution (e.g., `delete_db`, high-risk `shell_run`):

1. **Argument freezing and in-lease serial execution (preventing TOCTOU and concurrency conflicts)**:
   - The tool-gate interceptor validates and freezes arguments upon invocation: `voltagent_pending_actions(action_id, thread_id, tool_name, validated_args, args_hash, status="pending")`, while persisting a `message_kind="action_card"` approval card in the owning `Channel` for uniform frontend rendering;
   - When the approver calls `approve` (optionally with `override_args` and `answered_by`), **the approval API never touches a `Machine` directly**; instead, it records the decision and enqueues a high-priority inbox item `execute_approved_action(action_id)` for the Thread;
   - The Worker holding the Thread's exclusive lease (`fencing_token`) re-verifies permissions and the latest configuration via the `AdmissionProvider` SPI (see §6) before entering the next LLM step, then calls `acquire` on the target `Machine` on demand, executes the tool using the frozen `validated_args` (or explicit approver `override_args`, never letting the model regenerate arguments), records `ToolEffect`, and feeds the real execution result into the model as an inbound event.
2. **Duplicate approval deduplication**:
   - Deduplicates `pending` records by `(thread_id, tool_name, args_hash)`. If the model repeatedly invokes the same tool with identical arguments, the runtime returns the existing `action_id` instead of spamming duplicate approval cards.
3. **Optional hard-stop policy (`yield_turn_on_pending`)**:
   - Strictly gated tools can set `yield_turn_on_pending = true`: immediately after closing `ToolReturnPart(pending_approval)`, the loop policy ends the current turn and returns to `idle`. This prevents weak models from attempting alternate tools to bypass the gate or wasting another LLM call, while keeping `ToolCallPart` closed so subsequent user `steer` messages remain unblocked.

---

## 4. Dual-Mode Cancel, Steer, and Single-Thread Internal Loop Guardrails

### 4.1 Cooperative vs. Force Cancel

After persisting `voltagent_control_signals`, the Gateway nudges the lease-holding Worker via `voltagent:thread:{thread_id}:control`:

| Mode | Trigger Scenarios | Worker Behavior | Final Checkpoint |
| --- | --- | --- | --- |
| **`cooperative`** | Gracefully stop at a safe boundary while minimizing half-finished side effects | 1) Immediately close new tool admission so no further tool calls launch;<br/>2) If streaming text, abort the upstream LLM stream immediately; if executing a tool, wait within a bounded grace period (e.g., 15-30s) for the current tool to finish and persist its result;<br/>3) Release the turn's in-memory `MachineLease` and Thread Lease, and record `cancelled(mode=cooperative)` | Preserves `complete` whenever possible; automatically degrades to `force` if the grace period expires |
| **`force`** | Immediate stop-loss (hard stop, timeout, revocation, `ResourceGroup` retirement) | 1) Immediately cancel the `asyncio.Task`, abort the LLM HTTP stream, terminate only this `Thread`'s active `Machine` command / OAR runner process group, and destroy only this `Thread`'s isolated `TransportTunnel` (`DELETE /v1/tunnels/{tunnel_id}`, **on a shared `Machine`, never disturbing peer `Thread`s' processes or tunnels**);<br/>2) In `finally`, release the turn's in-memory `MachineLease` and Thread Lease; unfinished tools retain `ToolEffect(status="started")`;<br/>3) Record `cancelled(mode=force)` | `interrupted` (automatically injects the interrupt notice on next resume) |

### 4.2 OAR-Style `deliver` and Steer Delivery Semantics

Unifies every entry point that delivers input to a Thread (because there is no blocking `waiting_deferred` state, all waiting periods are `idle`, avoiding blocking conflicts by construction):

| `when` Policy | Thread Is `idle` / `interrupted` | Thread Is `running` |
| --- | --- | --- |
| **`now` (default)** | Wakes the Thread and starts a new turn | Writes to `voltagent_inbox_deliveries`; the lease-holding Worker drains the inbox in batch at the **next safe step boundary** (after `CallToolsNode` / before `before_model_request`) and injects messages as `steer` `UserPromptPart` entries prefixed with `[from: ...]` into the current turn |
| **`after_turn`** | Wakes the Thread and starts a new turn | Queues the delivery to trigger the next turn with priority once the current turn finishes naturally |
| **`when_idle`** | Wakes the Thread and starts a new turn | Delivers only after the current turn and all higher-priority queued inputs drain and the Thread returns to `idle` (suited for low-priority background notifications) |
| **`interrupt`** | Wakes the Thread and starts a new turn | If streaming from the LLM, aborts the in-flight model request (discarding uncommitted drafts while retaining already-delivered `reply_to` outputs); if executing a tool, performs a bounded wait or interrupts it, then merges the new input and starts the next step immediately |

- Every delivery carries an idempotent `input_id` and may be revoked before model consumption via `withdraw(input_id)`.
- If queued input goes unconsumed due to forced cancellation, crash, or `admission_denied`, the event stream explicitly records `input_dropped(input_id, reason)` so messages are never silently dropped.

### 4.3 Single-Thread Internal Loop Guardrails

Distinct from cross-agent anti-loop policies (**LD-11**, see [03-egress-and-messaging.md](./03-egress-and-messaging.md) §5), runaway loops **within a single Thread** (such as repeatedly calling a failing tool or exceeding step limits) are bounded directly by the loop kernel:
- Reuses `pydantic-ai` `UsageLimits(request_limit=...)` and a per-turn wall-clock timeout budget;
- Evaluates reusing `pydantic-ai-harness` built-ins `detect_loops`, `wrap_up_at_limits`, and `report_remaining_budget` to steer convergence and produce an explicit terminal outcome before exhausting step budgets inside a single Thread.

---

## 5. Compaction Semantics and Prompt Cache Protection

VoltAgent uses two-tier `TieredCompaction` (`ClearToolResults` + `SummarizingCompaction`) designed for the dual-track egress protocol ("direct plain-text `@to:` + `reply_to` + `deliver_draft`", **LD-3**):

1. **Direct plain-text replies**:
   - Kept **verbatim** in model conversation history as `ModelResponse(TextPart("@to: <target>\n<content>"))` (preserving provider Prompt Cache prefix stability while reinforcing `@to:` compliance through in-context bootstrapping);
   - Frontend rendering and `voltagent_channel_messages` store only the stripped clean body alongside the structured `to` field.
2. **Treating `reply_to` (and `deliver_draft`) as formal replies rather than disposable tool calls**:
   - **Tier 1 (`ClearToolResults`)**: Configures `exclude_tools=frozenset({"reply_to", "deliver_draft"})` so reply bodies stored in `ToolCallPart.args` are protected from being cleared like ordinary tool outputs.
   - **Tier 2 (`SummarizingCompaction` / history window trimming boundary)**: **Performs normalization only when compaction actually triggers** (never rewriting prior messages in place on every step, protecting Prompt Cache hit rates), folding delivered `reply_to(to, content)` call-plus-receipt pairs and `(held_draft -> private correction -> deliver_draft)` triples into equivalent `@to: <target>\n<content>` formal reply records for summary generation and retention-window calculation.

---

## 6. Intra-Turn Config Lock, Change Detection, and Cross-Provider History Sanitization (LD-9)

Before starting a new turn from `idle` / `interrupted` or executing an approved `PendingAction`, the Worker calls the `AdmissionProvider` SPI ([05-interfaces.md](./05-interfaces.md) §3) with `(namespace, resource_group_id, thread_id, profile_id, last_config_hash, purpose)` to obtain the effective Turn execution configuration `(config_hash, runtime_config, ephemeral_credentials)`. Any host-side version release or pinning policy is resolved entirely inside the host's `AdmissionProvider` — VoltAgent enforces only the runtime-intrinsic Turn invariants below:

1. **Strict intra-turn lock & turn-boundary change detection**:
   - **Strict intra-turn lock**: Throughout an entire turn (including mid-turn `steer` injections), strictly lock the `runtime_config` captured at turn start and never switch mid-turn;
   - **Change audit**: If `config_hash` returned by `AdmissionProvider` differs from `voltagent_threads.last_config_hash`, update `last_config_hash` before entering the turn and record a `config_changed(from_hash, to_hash)` audit event in `voltagent_thread_events`.
2. **Re-validation of queued `PendingAction` under the effective config**:
   - Before executing an approved `PendingAction` inside the lease, re-check against the turn's effective `runtime_config` that the tool is still enabled and policy-compatible. If the new config disabled or removed the tool, set `voltagent_pending_actions.status = 'rejected_by_config_change'` and inject a `tool_removed_in_new_config` outcome into the model, preventing stale approvals from bypassing deprecations.
3. **Cross-model-provider history sanitization**:
   - If the new configuration switches the underlying model provider (e.g., Anthropic -> OpenAI / Gemini), the loop loads Checkpoint message history and automatically strips provider-private opaque fields (`provider_details`, thinking signatures, encrypted reasoning blocks, etc.) so the new provider API does not return HTTP 400;
   - A provider/prompt change incurs a Prompt Cache miss only on the **first turn** after the change; subsequent turns regain steady cache hits on the new system prefix.
4. **Decoupling runtime config from mounted `Machine` seeds**:
   - Execution settings (prompt / model / tools / budgets) take effect directly at turn boundaries. Updating `snapshot_ref` in `runtime_config` **never automatically destroys or recreates existing mounted `Machine`s** (protecting in-progress `/workspace` state); newly provisioned `Machine`s use the requested `snapshot_ref`, while any host that wants a breaking environment rebuild compares `machine.base_snapshot_id` and explicitly rotates the `Machine` via `retire` + `create` + `mount` (see [04-machine-and-stub.md](./04-machine-and-stub.md) §2.4).
