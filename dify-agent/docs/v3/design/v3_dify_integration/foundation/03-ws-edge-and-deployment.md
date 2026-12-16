# Layer 1 - 03: `api_websocket` Edge Access Tier and Docker / Nginx Deployment Orchestration

Back to Layer 1 Overview: [README.md](./README.md) · Dify Integration Overview: [../README.md](../README.md) · `v3` Core Concepts: [../../v3/concepts.md](../../v3/concepts.md) · Global Decision Ledger: [../../decisions.md](../../decisions.md) (Related: **LD-1 / LD-5 / LD-6 / LD-10**)

---

## 1. `api_websocket` Native Auth Edge Tier (LD-10 Option B2)

### 1.1 Why Neither "Direct Frontend Connection to `dify-agent-gateway`" Nor "`api_websocket` Reading `v3` Redis Directly"

- **No direct connection to `dify-agent-gateway` (Option A rejected)**: Dify operates 5 product authentication systems (Console Cookie/CSRF, WebApp Passport, Service API `app-`/`sk-`, OpenAPI `dfoa_`/`dpat_`/`dfoe_`, plus EE RBAC and `WebAppAccessMode`). Multiplexed WebSockets allow clients to dynamically send new `subscribe(channel_id)` frames over a single connection -- if `dify-agent-gateway` faced browsers directly, it would not only expose an internal-only service through public Nginx, but would also require orchestrating per-channel tickets or calling back to `api` for authorization before every new `subscribe`.
- **No direct reads of `v3` Redis from `api_websocket` (Option B1 rejected)**: Reading internal Redis across service boundaries violates encapsulation (`DIFY-EXT-01/02`), forces both services to share the same Redis instance and internal frame protocol, and forces `api_websocket` to reimplement the complex "subscription buffering -> HTTP history catch-up -> `seq`-deduplicated seamless switch to live" state machine.

Therefore, **Option B2** is adopted: reuse Dify's existing standalone `api_websocket` service (`GeventWebSocketWorker`, supporting 1,000 concurrent long-lived connections per worker by default; see `docker/docker-compose.yaml` and `api/extensions/ext_socketio.py`) as the public-facing WS edge authentication and fan-out tier, connecting into the internal-only `dify-agent-gateway` over a small number of multiplexed internal WS connections per worker:

```text
Browser / External Client
    |  WS (Console Cookie / WebApp Passport / first-frame auth Bearer, via Nginx -> api_websocket)
    v
api_websocket (Dify's existing standalone GeventWebSocketWorker pool)
    |  - Natively executes all 5 Dify auth schemes in-process and real-time RBAC on every subscribe (DIFY-SEC-01/03)
    |  - Enforces role-based narrowing of message_kinds and include_execution_steps
    |  - Zero browser ticket orchestration; dify-agent stays 100% internal-only with no cross-service Redis/DB coupling
    |  - Maintains only a few multiplexed internal WS connections per worker (Authorization: Bearer DIFY_AGENT_API_TOKEN)
    v
dify-agent-gateway (internal-only, stateless)
    |  - Single implementation of the PG after_seq replay -> replay_end -> Redis Live deduplicated handoff state machine
    v
dify-agent-worker (pushes coalesced deltas and committed events via Redis Pub/Sub)
```

### 1.2 Client Authentication and Dynamic `subscribe` Authorization (`DIFY-SEC-03/10`)

1. **Handshake and first-frame authentication**:
   - **Console browser**: Directly reuses in-process Cookie / Passport authentication (aligned with `PassportService` + `load_user` in `api/controllers/console/socketio/workflow.py`);
   - **WebApp / Service API / OpenAPI clients**: Presents credentials via the handshake `Authorization` header or a **first-frame `auth` frame** immediately after connection establishment; subscriptions are accepted only after `auth_ok` is returned;
   - **Hard security rule (`DIFY-SEC-10`)**: Long-lived tokens must never be passed in URL query strings, preventing leakage into Nginx or gateway access logs.
2. **Per-subscription real-time RBAC verification and tiered view narrowing**:
   - Whenever a client sends `{ "type": "subscribe", "sub_id": "...", "target": { "kind": "channel | thread", "id": "..." }, "after_seq": ... }`, `api_websocket` queries `agent_v3_sessions` locally in-process and runs real-time RBAC / membership / `CallerScope` checks (no decision caching, satisfying `DIFY-SEC-03`);
   - If verification fails, it immediately returns `{ "type": "error", "sub_id": "...", "code": "forbidden" }`; if verification succeeds, it forcibly narrows the permitted `message_kinds` and `include_execution_steps` for that `sub_id` according to caller privileges (for example, Console/developers may subscribe to all `chat | action_card | actor_signal | system` kinds with `include_execution_steps = true` to receive execution steps from all `Participant`s and dynamic Subagents on the same stream, whereas external EndUsers are hard-locked to `include_execution_steps = false` and permitted only `chat | action_card`, hiding internal Subagent/workflow prompts and tool traces), assigns an internal mapped `upstream_sub_id`, forwards the subscription over the multiplexed internal connection to `dify-agent-gateway`, and fans upstream frames back out under the client's `sub_id`.

### 1.3 Real-Time Revocation Disconnect and Backpressure Isolation

1. **Revocation disconnect (`DIFY-SEC-04`)**:
   - `api_websocket` subscribes to `api`'s internal revocation broadcast channel; upon receiving a member-removal, RBAC-change, token-revocation, or `ResourceGroup` retirement/Tombstone event:
     - Account/Token-level revocation: immediately closes affected client WS connections with `4003 permission_revoked` and sends `unsubscribe` for all associated `upstream_sub_id`s to `dify-agent-gateway`;
     - Single-channel / single-`ResourceGroup` retirement or revocation: sends `error(sub_id, code="forbidden | retired")` to affected clients (or closes the connection as needed) and sends `unsubscribe` upstream;
   - Also consumes defensive per-subscription `error(upstream_sub_id, code="revoked | retired")` frames from upstream `dify-agent-gateway` to clean up client subscriptions synchronously, **never closing the shared internal long-lived connection because of a single user's revocation**.
2. **Slow-consumer isolation**:
   - `api_websocket` maintains a bounded outbound queue per end-client; when a single slow client's queue fills up, it actively disconnects that client with `4008 slow_consumer` and sends `unsubscribe` upstream so the client can reconnect and catch up losslessly from its latest `seq`, without impacting other clients on the same worker or the shared internal connection;
   - Upon receiving `1001 going_away` from an upstream `dify-agent-gateway` during a rollout, `api_websocket` automatically reconnects to a healthy Gateway instance and transparently resumes each active subscription from its last confirmed `seq`.

---

## 2. Docker Compose Service Orchestration Updates (`docker/docker-compose.yaml`)

Compared to the current `docker/docker-compose.yaml` (line 339 attaches `api_websocket` only to the `collaboration` profile; line 788 runs `dify-agent` as a single service with no DB), enabling the v3 foundation requires three orchestration changes:

1. **Include `api_websocket` in the standard deployment set**:
   - Lift the restriction that binds `api_websocket` solely to the `collaboration` profile (or enable it by default alongside Agent v3), ensuring production and standard self-hosted deployments always have a dedicated `GeventWebSocketWorker` pool serving frontend long-lived connections without consuming main HTTP `api` worker slots;
   - Inject `DIFY_AGENT_INTERNAL_WS_URL` (pointing to the internal-only `dify-agent-gateway`) and `DIFY_AGENT_API_TOKEN` into `api_websocket`.
2. **Split `dify-agent` service roles by `MODE` (LD-5)**:
   - **Recommended production / K8s topology**: Split the single `dify-agent` image into two independently deployed services:
     - `dify-agent-gateway` (`MODE=gateway`): attached to the internal network, connecting to `v3` PostgreSQL and Redis; **not exposed via public Nginx and not attached to `Machine` backend networks by default**;
     - `dify-agent-worker` (`MODE=worker`): connects to `v3` PostgreSQL, Redis, `DIFY_AGENT_INNER_API_URL`, and `Machine` backend networks (Local `shellctl` / `agent_sandbox_network` / E2B / OpenShell / Enterprise); **exposes no inbound ports**;
   - **Single-node development / lightweight deployment**: Continues to support running in a single container with `MODE=all` in-process to keep the local development barrier low.
3. **Dedicated PostgreSQL logical database and Alembic migration entrypoint**:
   - Create a dedicated logical database for `dify-agent` in the `docker-compose.yaml` initialization script (e.g., `dify_agent`; Cloud/EE points to a standalone PG instance), and run its own Alembic migrations independently during the `dify-agent` startup/upgrade pipeline (following the repository convention of keeping `docker/.env.example` limited to required manual settings and placing optional parameters in the matching `docker/envs/*.env.example` files).

---

## 3. Nginx Routing Configuration Updates (`docker/nginx/conf.d/default.conf.template`)

Compared to the current `docker/nginx/conf.d/default.conf.template` (which currently enables WS Upgrade only on `/socket.io/`):

1. **Add an Agent v3 WebSocket entrypoint route** (e.g., `/ws/agent/v3`), reverse-proxying to the `api_websocket` upstream (**never directly proxying to `dify-agent-gateway`**):
   - Enable HTTP/1.1, `Upgrade $http_upgrade`, and `Connection "upgrade"`;
   - Configure an appropriate long-connection read timeout (paired with client/server `ping`/`pong` keepalive heartbeats);
   - Disable response buffering (`proxy_buffering off`) so `ephemeral_delta` frames reach the browser with sub-100ms latency.
2. **Maintain zero public exposure for `dify-agent-gateway`**: No public Nginx `location` block may ever route directly to `dify-agent-gateway` or `dify-agent-worker`.
