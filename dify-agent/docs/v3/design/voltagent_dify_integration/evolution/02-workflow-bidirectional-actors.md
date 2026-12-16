# Layer 2 (02): Asynchronous Workflows and Unified `ExecutionActor` Bidirectional Coordination

Back to Overview: [README.md](../../README.md) · Layer 2 Overview: [evolution/README.md](./README.md) · External Product Concepts: [01-product-concepts-and-workbench.md](./01-product-concepts-and-workbench.md) · Layer 1 Transitional Baseline: [foundation/02-existing-products-and-storage.md](../foundation/02-existing-products-and-storage.md) · VoltAgent Core Concepts: [voltagent/concepts.md](../../voltagent/concepts.md) · Decision Ledger: [decisions.md](../../decisions.md) (related: **LD-2 / LD-11 / LD-12**)

---

## 1. Objective: Eliminate Synchronous Blocking and Unify Nested Agent, Subagent, and Workflow Collaboration

During Layer 1 (Foundation), to avoid modifying the existing Workflow executor, `DifyAgentNode` temporarily consumes VoltAgent through a synchronous compatibility bridge (see [foundation/02-existing-products-and-storage.md](../foundation/02-existing-products-and-storage.md) §3), while `WorkflowTool` remains synchronous and disallows pausing. Layer 2 removes synchronous blocking altogether and connects all three isomorphic nested asynchronous collaboration scenarios in Dify using one shared protocol:

1. **Agent invokes Subagent**: Delegate a subtask, follow up or steer mid-flight, and collect results asynchronously;
2. **Workflow node invokes Agent**: When a Workflow reaches `DifyAgentNode`, it dispatches work to the Agent and **immediately releases the Celery Worker** (even if the Agent runs for a long time or pauses for human approval), then asynchronously advances the Workflow upon completion;
3. **Agent invokes Workflow, and the Workflow suspends mid-run to hand off back to the Agent**: The Agent launches a Workflow and yields -> the Workflow pauses at a node and hands off a decision request to the Agent -> the Agent wakes, processes the request, and resumes the Workflow -> the Workflow reaches a terminal state and wakes the Agent with its final report.

By unifying `Thread` (Subagent), `WorkflowRun`, and `HITL / PendingAction` under a single **`ExecutionActor`** abstraction with a unique `actor_id` (`thread:<id>`, `workflow_run:<id>`, `hitl:<id>`), all three scenarios run on one 5-primitive protocol without bespoke glue code between Agents and Workflows.

> **Wire mapping onto host-agnostic VoltAgent**: When Dify delivers `WorkflowRun` messages into VoltAgent's `POST /v3/channels/{channel_id}/deliver`, `DifyHostAdapter` encodes `workflow_run:<id>` under VoltAgent's generic `external_actor` participant kind (`from.kind = "external_actor"` / `to.kind = "external_actor"`, `id = "workflow_run:<id>"`), keeping VoltAgent's `MessageEnvelope` schema free of Dify-specific workflow types.

---

## 2. Unified `ExecutionActor` Five-Primitive Protocol

| Primitive | Direction | Cross-VoltAgent / `api` Semantics |
| --- | --- | --- |
| **`spawn(spec, parent_actor_id)`** | Parent -> Child | Creates and starts a child actor, **immediately returns** `actor_id` (non-blocking), records the parent-child ownership edge in Dify `api` DB (`agent_actor_links` / `WorkflowRun` parent reference; see §2.1) and causal chain (`correlation_id`), and propagates `credit_pool_group_id` |
| **`handoff(request_id, pause_token, payload)`** | Child -> Parent | When a child actor pauses mid-execution, delivers a structured coordination request to the parent actor's `Channel` (`message_kind=actor_signal`, `to=parent_actor_id`, carrying `pause_token`) |
| **`resume(actor_id, pause_token, payload)`** | Parent -> Child | Parent actor responds to `handoff` and resumes the paused child actor (for a Subagent, equivalent to `deliver(reply)`; for a Workflow, equivalent to CAS-claiming `WorkflowPause` + `enqueue_resume`) |
| **`report(actor_id, outcome, outputs)`** | Child -> Parent | When a child actor reaches a terminal state (`succeeded` / `failed` / `cancelled`), delivers a structured `ExecutionReport` to the parent (via the `ActorCallbackSink` SPI or `POST /v3/channels/{id}/deliver`) |
| **`cancel(actor_id, mode, reason)`** | Parent -> Child | When the parent actor is cancelled or times out, Dify `api/` propagates cancellation to active child actors according to the Dify-owned `agent_actor_links` cascade policy (see §2.1) |

### 2.1 Dify-Owned Cross-Actor Invocation Graph (`agent_actor_links` in `api` DB)

VoltAgent PostgreSQL deliberately stays at **14 host-agnostic tables** and stores **no** polymorphic `actor_links` table (cross-group send authorization converges solely on `voltagent_channel_members(role="external_sender")` per VoltAgent Invariant #3 in [voltagent/concepts.md](../../voltagent/concepts.md) §5, credit sharing uses `voltagent_resource_groups.credit_pool_group_id`, same-group Subagents are already reclaimed by `ResourceGroup.retire`, and keeping `workflow_run:*` edges out of VoltAgent DB preserves single-write ownership under `DIFY-EXT-02`).

Instead, Dify `api` DB holds sole write ownership of cross-engine parent-child invocation edges between `Thread`s, `WorkflowRun`s, and external actors:

| Table (`api` DB) | Key Columns & Indexes | Responsibility |
| --- | --- | --- |
| `agent_actor_links` *(or `dify_actor_links`)* | `(parent_actor_kind, parent_actor_id, child_actor_kind, child_actor_id)` UNIQUE; `(tenant_id, parent_actor_id, status)`; `(tenant_id, child_actor_id, status)` | Records parent-child invocation edges across heterogeneous Dify actors (`thread` / `workflow_run` / `hitl`), `correlation_id`, `credit_pool_group_id` propagation metadata, and active/terminal edge state for cascading cancellation |

**Interaction contract between Dify's `agent_actor_links` and clean VoltAgent primitives**:

| Orchestration Scenario | How Dify `api/` Drives Clean VoltAgent |
| --- | --- |
| **`spawn` (`WorkflowRun` spawns `Thread`, or `Thread` spawns `WorkflowRun`)** | 1. Dify `api/` writes the parent-child edge into `agent_actor_links` in `api` DB (propagating `credit_pool_group_id` when creating a child `ResourceGroup` via `POST /v3/resource-groups`);<br/>2. If direct cross-channel `EgressGate` delivery between two VoltAgent `Channel`s is needed, Dify `api/` explicitly registers `external_sender` on the target `Channel` via `POST /v3/channels/{target_channel_id}/members`. |
| **`handoff` / terminal `report` (Child `Thread` -> Parent `WorkflowRun`)** | VoltAgent emits `Thread` lifecycle and outbound `actor_signal` events (`turn_ended`, `cancelled`, `archived`, `handoff`) through `ActorCallbackSink` (`POST /inner/api/agent/v3/actor-callbacks`) keyed by `(namespace, resource_group_id, channel_id, thread_id, correlation_id)`. Dify `api/` looks up the parent `WorkflowRun` in `agent_actor_links` / `agent_v3_sessions` and calls `enqueue_resume` on Graphon `ExternalWait`. |
| **Cascading `cancel` on `retire` or `cancel`** | - When Dify `api/` retires a parent `ResourceGroup` (`POST /v3/resource-groups/{id}/retire`) or cancels a parent `Thread`/`WorkflowRun`, `api/` queries active child edges in `agent_actor_links`:<br/>  - Child is a VoltAgent `Thread` -> calls `POST /v3/threads/{child_thread_id}/cancel(mode="force")`;<br/>  - Child is a Dify `WorkflowRun` -> aborts the `WorkflowRun` natively in `api/` (whose terminal hook independently calls `retire` on the child's `ResourceGroup`).<br/>- If a VoltAgent `Thread` is cancelled or archived independently, VoltAgent notifies `ActorCallbackSink`, allowing `api/` to cascade-cancel any active child `WorkflowRun`s recorded under that `thread_id`. |
| **Same-group Subagent (`Thread A` -> `Thread S`)** | Both live in the same `ResourceGroup` and primary `Channel` (`S` with `channel_role="direct"`). Messaging (`to=thread:S` / `to=thread:A`) and group-level `retire` work natively in VoltAgent with zero `agent_actor_links`; if Dify wants single-Thread cancel of `A` to cascade to `S`, `api/` records `(thread:A -> thread:S)` in `agent_actor_links` (or cancels `S` explicitly). |

---

## 3. End-to-End Sequence: Deadlock-Free Bidirectional Agent <-> Workflow Suspension Loop

Because **LD-2** eliminates blocking `CallDeferred` altogether (see [voltagent/02-agent-loop.md](../../voltagent/02-agent-loop.md) §3), `spawn_workflow` immediately returns a closed `ToolReturnPart(actor_id)` upon dispatch. This eliminates the LLM protocol deadlock where a Workflow waits for an Agent response to resume while the Agent is stuck waiting for an unclosed `ToolCallPart` to complete:

```mermaid
sequenceDiagram
    participant U as User
    participant A as Agent Thread (voltagent-worker)
    participant Bus as Gateway / DB (VoltAgent)
    participant API as Dify API / Graphon (api/)
    participant WF as Workflow Run (Child Actor)

    U->>Bus: deliver(to=thread:A, "Start procurement approval workflow")
    Bus->>A: wake Thread A
    A->>API: Reverse-H2 /host/difyctl -> OpenAPI: spawn_workflow(wf_id, parent=thread:A, credit_pool_group_id)
    API->>API: Record (thread:A -> workflow_run:wf_run_9) in agent_actor_links
    API->>WF: start WorkflowRun (wf_run_9)
    API-->>A: ToolReturn {status: "dispatched", actor_id: "workflow_run:wf_run_9"}
    A->>Bus: reply_to(user, "Approval workflow wf_run_9 started; awaiting progress")
    A-->>A: DONE -> save Checkpoint, release Thread Lease, enter idle

    Note over WF: Workflow executes several nodes...<br/>Hits pause node (ExternalWait / HITL)
    WF->>API: PauseRequestedEvent(reason=ExternalWait/HitlRequired)
    API-->>API: Persist WorkflowPause (pause_token=p_77), release Celery Worker
    API->>Bus: deliver(from=external_actor:workflow_run:wf_run_9, to=thread:A, kind=handoff, pause_token=p_77)

    Bus->>A: wake Thread A (refresh short-lived credentials via wake-admission)
    A-->>A: Read handoff message, reason/call tools/confirm with user if needed
    A->>API: tool: resume_workflow(actor_id="workflow_run:wf_run_9", pause_token="p_77", payload={...})
    API->>WF: CAS-claim WorkflowPause -> enqueue_resume(wf_run_9)
    API-->>A: ToolReturn {status: "resumed"}
    A-->>A: DONE -> release Lease, re-enter idle

    Note over WF: Workflow resumes and runs to completion
    WF->>API: GraphRunSucceededEvent(outputs={...})
    API->>Bus: deliver(from=external_actor:workflow_run:wf_run_9, to=thread:A, kind=report, outcome=succeeded, outputs={...})

    Bus->>A: wake Thread A
    A->>Bus: @to: user:... "Workflow completed; final results..."
    A-->>A: Save Checkpoint, release Lease, enter idle
```

---

## 4. `api/` Code Implementation Checklist and Four Workflow Host Boundaries (LD-12)

### 4.1 Four Workflow / Chatflow Host Lifecycle Boundaries After Async Upgrade

Aligned with `api/core/workflow/nodes/agent_v2/session_store.py`, `workspace_retirement_layer.py`, and `api/services/app_task_service.py`, the asynchronous `DifyAgentNode` strictly preserves Layer 1's flat `ResourceGroup` ownership matrix (see [foundation/02-existing-products-and-storage.md](../foundation/02-existing-products-and-storage.md) §2) and enforces four critical boundaries:

1. **Standard Workflow (including Trigger / Pipeline, no `conversation_id`): `1 WorkflowRun = 1 ResourceGroup` (sharing 1 primary `Channel`)**
   - Every `DifyAgentNode` executed in the Run (sequential loops reuse the same `Thread`; parallel iterations isolate distinct `Thread`s by `session_branch`) and all of their spawned subagents belong to that `WorkflowRun`'s `ResourceGroup` and primary `Channel` (explicitly registered with `channel_role="direct"`; the Router wakes and isolates context strictly on targeted `to = thread:<self>`, giving the entire Run a single `seq` event source of truth; nodes in the same group mount independent `Machine`s by default, or may be configured to mount the same group `Machine` to hand off work);
   - **Never `retire` while `PAUSED` (`ExternalWait` / `HITL`)** (`Thread` returns to `idle`, physical `Machine` dormancy is handled transparently by backend inactivity TTL, and logical state remains `active`);
   - When the Run reaches a terminal state (`Succeeded / PartialSucceeded / Failed / Aborted`) **or is manually stopped by a user while `PAUSED`** (matching `app_task_service.py:299-309`), immediately call `POST /v3/resource-groups/{group_id}/retire` to destroy all `Machine`s and stop billing while preserving read-only execution logs for Workflow Run Logs;
   - Single-step node preview (no `workflow_run_id`) uses `node_execution_id` as its owner and calls `retire` as soon as the preview finishes.
2. **Chatflow (`ADVANCED_CHAT`, with `conversation_id`): Unified under the `Conversation`'s `ResourceGroup` and primary `Channel`**
   - An entire Chatflow conversation always maps to **1 `ResourceGroup` and 1 primary `Channel` owned by `Conversation`**, never splitting groups based on per-node toggles:
     - `continue_agent_session = True` (default): Reuses persistent `Thread`s (`channel_role="direct"`, targeted routing) and `Machine`s under the primary `Channel` across turns keyed by `hash({node_id}:{binding_id}:{session_generation}[:branch])` (incrementing `session_generation` starts a new `Thread`, and the old `Thread` may be archived individually);
     - `continue_agent_session = False`: Creates an ephemeral per-turn `Thread` under the same primary `Channel` (plus an exclusive temporary `Machine` on demand, optionally also mounting a persistent node's `Machine` read-only). When that turn's `WorkflowRun` ends or is force-stopped, only that ephemeral `Thread` is archived via `POST /v3/threads/{thread_id}/archive` (cascading `retire` to its exclusive temporary `Machine`) without retiring the `Conversation`'s group or primary `Channel`;
   - Deleting the Chatflow `Conversation` triggers `retire + tombstone` on the whole group, reclaiming all persistent and in-flight resources in one step.
3. **Nested `Workflow-as-Tool` (`workflow_tool_invocation_id != None`): Independent `ResourceGroup` and independent primary `Channel` (flat, no parent-child group hierarchy)**
   - Regardless of whether the caller is a Chatflow or another VoltAgent `Thread`, the invoked child Workflow always gets its **own independent `ResourceGroup` and independent primary `Channel`** scoped to that child `WorkflowRun` (distinguished by `workflow_tool_invocation_id`), never attaching to the outer `Conversation` (enforcing cross-App `Machine` and permission isolation);
   - There is no parent-child hierarchy between `ResourceGroup`s: when Dify `api/` retires an outer group, it calls `POST /v3/resource-groups/{id}/retire` to force-cancel the group's own `Thread`s and propagates `cancel` to active child `WorkflowRun`s through Dify's `agent_actor_links` (§2.1); once the child `WorkflowRun` reaches a terminal state (including `Aborted`), its own host lifecycle triggers `retire` on its independent `ResourceGroup` to destroy child `Machine`s. Only boundary `handoff` / `report` messages cross groups back into the parent `Channel` (while recording an outbound `actor_signal` mirror in the source `Channel` within the same transaction; see [voltagent/03-egress-and-messaging.md](../../voltagent/03-egress-and-messaging.md) §4.3), while inheriting the parent's `credit_pool_group_id` for the optional credit bucket.
4. **Cross-actor notifications to external resident Agents / Rooms (not instantiated as workflow nodes)**:
   - If a Workflow node delivers a message (`deliver`) to an already-existing central resident Agent `Thread` or shared Room, the target resident Agent remains inside its own long-lived `ResourceGroup` and is never retired when the `WorkflowRun` finishes.

### 4.2 Three Focused Code Changes (Reusing Graphon `ExternalWait` and `WorkflowPause`)

| Existing Component & Code Path | Layer 1 / Current Baseline | Layer 2 Asynchronous Upgrade |
| --- | --- | --- |
| **`DifyAgentNode`**<br/>`api/core/workflow/nodes/agent_v2/agent_node.py` | Synchronously invokes `create_run` + `stream_events` (or Layer 1's thin sync bridge), holding a Celery Worker throughout and emitting no pause events | Model after BYOA `ExternalAgentNode` (`api/adapters/external_agents/workflow_node.py`): resolve or create `ResourceGroup`, primary `Channel`, and `Thread` per §4.1 ownership (recording Dify's `config_version_policy="pinned"` in `agent_v3_sessions` per [foundation/01-host-adapter-and-auth.md](../foundation/01-host-adapter-and-auth.md) §5.1, recording the edge in `agent_actor_links` per §2.1, and setting `channel_role="direct"` on VoltAgent so it receives only targeted `to=thread:<self>` messages), dispatch the task, then emit `PauseRequestedEvent(reason=ExternalWait(wait_type="dify.agent_v3", wait_id=...))` to persist `WorkflowPause` and release the Celery Worker immediately |
| **Async Workflow trigger & resume (replacing sync `WorkflowTool`)**<br/>`api/core/tools/workflow_as_tool/tool.py` + `/openapi/v1` | `WorkflowTool._invoke` runs synchronously with `pause_state_config=None, allow_human_input=False` hardcoded, raising `ToolInvokeError` on any pause | Expose asynchronous `spawn_workflow` and `resume_workflow` actor endpoints in `/openapi/v1` (see [03-openapi-and-persistent-machines.md](./03-openapi-and-persistent-machines.md) §1) and their async tool adapters: allow the target Workflow to pause normally via `WorkflowPause`, record the edge in `agent_actor_links`, and wrap `HitlRequired` / `ExternalWait` pause events carrying `parent_actor_id` into `actor_signal(handoff)` deliveries routed back to the parent Agent's `Channel` |
| **`POST /inner/api/agent/v3/actor-callbacks`**<br/>`api/controllers/inner_api/agent/` (activating `DifyHostAdapter.ActorCallbackSink`) | Disabled or no-op in Layer 1 | Receives terminal `report`s (or Workflow-forwarded `handoff`s) pushed by `voltagent-worker` via the `ActorCallbackSink` SPI (see [voltagent/05-interfaces.md](../../voltagent/05-interfaces.md) §3), looks up `agent_actor_links` / `agent_v3_sessions`, idempotently CAS-claims the matching `WorkflowPause(wait_type="dify.agent_v3")`, and calls Celery `enqueue_resume` to advance downstream nodes; on Workflow-side cancellation, calls `POST /v3/threads/{thread_id}/cancel` to cascade-cancel child `Thread`s |

---

## 5. Cross-App Permission Boundaries and Optional Credit-Bucket Propagation (LD-11)

1. **Trust and authorization boundary for cross-App nested pauses**:
   - Following BYOA architectural constraints (`api/services/external_agents/README.md`), when an Agent invokes another App's Workflow and permits mid-run pause/resume, the root-App ownership contract must remain explicit;
   - Every `spawn_workflow` and `resume_workflow` call goes through `/openapi/v1` with real-time `PersonalAccessTokenPolicy` and target-App permission checks (`DIFY-SEC-03`). Holding a `pause_token` must never bypass target Workflow invocation authorization.
2. **Optional anti-loop credit-bucket propagation and timeout budget**:
   - When an Agent spawns a child Workflow, `api/` records and propagates `credit_pool_group_id` to downstream `DifyAgentNode`s (if the parent `ResourceGroup` has the optional `auto_wake_credit_limit` enabled, automatic wakes across `Agent -> Workflow -> Agent` share a single atomic credit bucket; if `NULL` on the parent group, enforcement remains disabled; see [voltagent/03-egress-and-messaging.md](../../voltagent/03-egress-and-messaging.md) §5.2);
   - The Workflow side continues applying logical timeout protection similar to BYOA `ExternalWorkflowBudgetLayer` alongside parent-to-child cancellation propagation via `agent_actor_links` (§2.1) to prevent orphaned suspensions.
