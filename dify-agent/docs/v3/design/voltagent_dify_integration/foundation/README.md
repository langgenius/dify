# Dify Integration Layer 1 (Foundation): Product Layer Unchanged, All Existing Products Running on the VoltAgent Foundation

Back to Dify Integration Overview: [../README.md](../README.md) · Standalone VoltAgent Product: [../../voltagent/README.md](../../voltagent/README.md) · Global Decision Ledger: [../../decisions.md](../../decisions.md)

---

## 1. Layer 1 Goals and Core Principles

Layer 1 (**Module 3: `foundation/`**) focuses on **"zero-breakage replacement of the v2 runtime foundation"** -- seamlessly migrating all existing Dify Agent product capabilities onto the standalone **VoltAgent** (API v3) runtime foundation without forcing immediate rewrites of existing frontend pages, end-user interaction flows, or legacy Service APIs:

1. **Zero regression in existing product experience**: Console Preview / Build debugging, the Sandbox file panel, WebApp / Explore chat, Service API `/v1/chat-messages`, Console log listing/search/CSV export/metrics dashboards, Workflow / Chatflow `DifyAgentNode`, and Evaluation runs all continue operating without disruption;
2. **Immediate realization of core VoltAgent foundation benefits**: multi-replica Gateway/Worker process decoupling and lossless rolling deployments, dedicated PostgreSQL persistent state (14 core tables) with intra-turn crash recovery, zero message-body dual-writes (no writing back to legacy `api.messages`), physically transparent logical `Machine`s (shared `OpenSolMachineBackend` plus Dify's registered `EnterpriseMachineBackend` plugin) with background GC, zero static credentials, and real-time revocation;
3. **Ready-made groundwork for Layer 2 product evolution**: this layer brings `DifyHostAdapter`, the thin `agent_v3_sessions` index, Dify-owned config version pinning and `env_generation` release policies, the `api_websocket` edge tier, and `docker-compose` / Nginx orchestration online in parallel, enabling new product capabilities in Layer 2 ([../evolution/README.md](../evolution/README.md)) to ship incrementally without reworking the underlying foundation.

---

## 2. Layer 1 Document Inventory

| Document | Target Repository Paths | Core Contents | Related Decisions |
| --- | --- | --- | --- |
| [01-host-adapter-and-auth.md](./01-host-adapter-and-auth.md) | `api/models/agent.py`<br/>`api/services/agent/difyctl_pat_service.py`<br/>`api/controllers/inner_api/agent/`<br/>Dify `VOLTAGENT_INTEGRATION` adapter | Implementation of the 5 outbound SPIs in `DifyHostAdapter` (plus `/host/*` reverse OpenAPI mount and `EnterpriseMachineBackend` registration), `Agent` entity identity and `CallerScope` 100% encapsulated inside `api/`, mandatory Agent-bound PAT (health gating / admin rotation / dual-principal auditing), Workspace RBAC, `wake-admission` and dual-path real-time revocation push, Dify-owned `config_version_policy` (`upgrade_on_turn_boundary \| pinned`) & Agent-to-`ResourceGroup` tombstone fan-out (§5.1), and `env_generation` rotation policy & dynamic `base_snapshot_id` staleness (§5.2) | **LD-6 / LD-8 / LD-9** |
| [02-existing-products-and-storage.md](./02-existing-products-and-storage.md) | `api/models/` (new `agent_v3_sessions`)<br/>`api/services/agent/console_runtime.py`<br/>`api/services/agent/build_session_service.py`<br/>`api/controllers/{console,web,service_api}/`<br/>`api/core/workflow/nodes/agent_v2/`<br/>`api/tasks/` | Zero message dual-write boundary, ownership mapping of all existing product hosts -> `ResourceGroup`, thin compatibility bridges for legacy synchronous SSE `/chat-messages` and synchronous `DifyAgentNode`, thin `agent_v3_sessions` index, Console logs/search (including `message_kinds`)/export/monitoring and Sandbox file panel proxying, business `retire`, `tombstones` (`namespace \| resource_group`) fan-out, Dify's proprietary `EnterpriseMachineBackend` plugin (§6.1), and legacy Dify v2 `dify-agent` / `agent-stub` / `shellctl` migration cutover deltas (§6.2) | **LD-4 / LD-7 / LD-12 / LD-13** |
| [03-ws-edge-and-deployment.md](./03-ws-edge-and-deployment.md) | `api/extensions/ext_socketio.py` / `api_websocket`<br/>`docker/docker-compose.yaml`<br/>`docker/nginx/conf.d/default.conf.template` | Reusing `api_websocket` (`GeventWebSocketWorker`) as the public-facing v3 WS edge authentication and multiplexing proxy (Option B2), splitting `docker-compose` into `voltagent-gateway` / `voltagent-worker` services with a dedicated PG database, and Nginx `/ws/agent/v3` routing with zero internal network exposure | **LD-1 / LD-5 / LD-10** |
