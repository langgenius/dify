# Dify Integration Layer 2 (Evolution): Product-Layer Iteration for Native VoltAgent Capabilities

Back to Overview: [README.md](../../README.md) · Dify Integration Overview: [voltagent_dify_integration/README.md](../README.md) · Layer 1 (Foundation): [foundation/README.md](../foundation/README.md) · Standalone VoltAgent Core Concepts: [voltagent/concepts.md](../../voltagent/concepts.md) · Decision Ledger: [decisions.md](../../decisions.md)

---

## 1. Layer 2 Objectives and Prerequisites

Once [Layer 1 (Foundation)](../foundation/README.md) is complete, all existing Dify products (WebApp / Console Preview & Build / Chatflow / Workflow / Eval / Logs & Monitoring) run smoothly on the standalone **VoltAgent** runtime with zero breaking changes, and `DifyHostAdapter`, `agent_v3_sessions`, `wake-admission`, real-time revocation, and the `api_websocket` edge ingress layer are all in place.

**The goal of Layer 2 (Evolution) is to iterate Dify's product surfaces, interaction paradigm, and open APIs to unlock native VoltAgent capabilities without altering the standalone `voltagent/` kernel boundaries:**

1. **Interaction paradigm upgrade**: Upgrade from Layer 1's "thin synchronous SSE compatibility bridge" to **"fast, idempotent HTTP control writes + a single unified `api_websocket` long-lived connection for real-time reads"**, collapsing underlying runtime complexity externally into four first-class product objects -- **`Agent` / `Channel` / `Participant` / `Machine`** -- and unlocking mid-turn `steer` interjections, message withdrawal, dual-mode cancellation, non-blocking approval cards, tiered observability toggles, and context `compact` / `rebuild` / `fork`;
2. **Real-time multi-Agent collaboration**: Build on the `Channel` primitive -- 100% isomorphic between 1:1 chats and group chats -- to unlock zero-migration promotion of 1:1 conversations into multi-Agent group chats (Multi-Agent `ROOM`), dynamic role management, and optional credit-bucket circuit breaking;
3. **Bidirectional asynchronous Agent <-> Workflow handoff**: Upgrade Layer 1's transitional synchronous `DifyAgentNode` to Graphon `ExternalWait` asynchronous suspension, own the cross-engine `agent_actor_links` graph inside Dify `api` DB, replace synchronous `WorkflowTool` with asynchronous `spawn_workflow` / `resume_workflow`, and establish a deadlock-free bidirectional loop via the 5 unified `ExecutionActor` primitives;
4. **Open APIs and direct managed cloud-computer evolution**: Close the `/openapi/v1` `AppMode.AGENT` and `PAT` model gaps, open direct managed `Machine` interaction to frontends and developers (multi-machine mounting, direct command execution, bounded `keep_awake`, single-machine reset), and reserve a forward evolution path for cross-session persistent personal `Machine`s owned by `CallerScope`.

---

## 2. Layer 2 Document Inventory and Phased Delivery Cadence

| Document | Core Product & Engineering Scope | Affected Repo Paths | Related Decisions |
| --- | --- | --- | --- |
| [01-product-concepts-and-workbench.md](./01-product-concepts-and-workbench.md) | Product-layer concept folding (**`Agent` / `Channel` / `Participant` / `Machine`** + single unified WS `include_execution_steps`), real-time async collaboration workbench interactions (`steer` / withdraw / dual-mode `cancel` / non-blocking approval cards / `compact` / `rebuild` / `fork`), zero-migration promotion from 1:1 to Multi-Agent `ROOM`, and evolution comparison across 6 product entry points | `web/`<br/>`api/controllers/console/agent/`<br/>`api/controllers/web/`<br/>`api/extensions/ext_socketio.py` | **LD-1 / LD-2 / LD-3 / LD-10 / LD-11** |
| [02-workflow-bidirectional-actors.md](./02-workflow-bidirectional-actors.md) | Unified `ExecutionActor` 5-primitive protocol, Dify-owned `agent_actor_links` cross-engine invocation graph in `api` DB (§2.1), deadlock-free bidirectional Agent <-> Workflow suspension loop, upgrading `DifyAgentNode` to Graphon `ExternalWait` (releasing Celery Workers) and 4 Workflow/Chatflow host boundaries, asynchronous `spawn_workflow`/`resume_workflow` replacing synchronous `WorkflowTool`, `actor-callbacks -> enqueue_resume`, cross-App trust boundaries, and `credit_pool_group_id` propagation | `api/core/workflow/nodes/agent_v2/agent_node.py`<br/>`api/core/tools/workflow_as_tool/tool.py`<br/>`api/controllers/inner_api/agent/`<br/>`api/adapters/external_agents/` | **LD-2 / LD-11 / LD-12** |
| [03-openapi-and-persistent-machines.md](./03-openapi-and-persistent-machines.md) | `/openapi/v1` `AppMode.AGENT` and v3 routes, full `PersonalAccessTokenPolicy` coverage, `pat_resource_type` migration adding `'agent'`; direct managed `Machine` product experience (`exec` / `keep_awake` / M:N mounting / single-machine `retire` rebuild); future optional `owner_type = CALLER_SCOPE` cross-session persistent personal `Machine`s (`0` Channels + explicit cross-group mounting) and unified `Agent` Memory boundaries | `api/controllers/openapi/app_run.py`<br/>`api/models/personal_access_token.py`<br/>`api/controllers/console/app/agent_app_sandbox.py`<br/>`web/` | **LD-7 / LD-8 / LD-12** |

### Recommended Phased Rollout Order

1. **Phase 2A (Real-Time Async Workbench & Multi-Agent Collaboration Rooms)**: Deliver [01-product-concepts-and-workbench.md](./01-product-concepts-and-workbench.md) first, switching Console Preview/Build and WebApp frontends to `WS /ws/agent/v3` + fast HTTP control writes, and launching `steer`, approval cards, and 1:1-to-group-chat promotion;
2. **Phase 2B (Unified Bidirectional Async Workflows)**: Deliver [02-workflow-bidirectional-actors.md](./02-workflow-bidirectional-actors.md), introducing `agent_actor_links` in `api` DB, eliminating synchronous Celery Worker blocking from `DifyAgentNode` and `WorkflowTool`, and launching the bidirectional `handoff`/`resume` loop;
3. **Phase 2C (OpenAPI v3 Ecosystem & Advanced Managed Machine Capabilities)**: Deliver [03-openapi-and-persistent-machines.md](./03-openapi-and-persistent-machines.md), opening the full `/openapi/v1` v3 contract and direct `Machine` experience, and enabling `CALLER_SCOPE`-level cross-session persistent `Machine`s as product demand requires.
