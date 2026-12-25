# Agent Call backend acceptance — 2026-12-07

The first Agent Call backend release was checked against PRD revision 161 and interactive prototype revision 212. This report covers the backend data, lifecycle and access checks for those flows. [DIFY-3094](https://linear.app/dify/issue/DIFY-3094)

## Exact-source Agent dev run

The isolated candidate ran `868f99df815ba3be5863a13007af49c5d501ad3a` at Alembic `a3093tr1207`. Agent App and published Workflow used normal Console and Service APIs, the real Native runtime, Celery, Beat, Redis and PostgreSQL. Deterministic inference programs supplied repeatable model decisions. BYOA used an owned HTTPS A2A peer and the actual Langfuse SDK sent OTLP to a controlled receiver. Core run `b33d6a8fe15547819efdff68e5a14b99` passed 16 checks and 152 HTTP requests. The read-only ledger joined 18 successful Calls in six roots, 10 unique Native usage facts and six explicitly reported External usage facts. Both direct Message examples had no remote Task ID.

Each row joins the published source, exact Call, actual execution and retained context. The two frozen root IDs were `a90f4555-c31b-50c3-8cc8-52fb24b43e8d` and `93d759e8-c5ea-43fd-8df3-ca194dc5fd25`.

| Parent | Target | Call | Pinned version | Actual execution |
| --- | --- | --- | --- | --- |
| Agent App | Published Dify Agent | `01a24e37-ba5e-723c-90f2-a6ec77c87f80` | `01a24e37-b180-7373-bd24-b1ded342bea1` | Native `30f46156-28c8-4ede-b6e7-dcc85b84a1cf` |
| Agent App | Temporary | `01a24e37-bb23-7044-a969-4b35b7f8e558` | `a90f4555-c31b-50c3-8cc8-52fb24b43e8d` (Parent capture) | Native `e6ba4e59-1786-42b9-bf1e-3dd9ade0514d` |
| Agent App | External Task | `01a24e37-bbed-7715-9740-29c1600f129d` | `01a24e37-aa30-7e31-b840-6f82b536107b` | Task `95abf224-7c14-47e8-a633-8b3d1c717cda` |
| Workflow | Published Dify Agent | `01a24e38-1b59-7a66-8e0c-67005547e2c0` | `01a24e38-0c09-7c5b-8745-99ba8b8807b5` | Native `1e1ba447-7335-4b24-b42f-ef9ee038ae3c` |
| Workflow | Temporary | `01a24e38-1be5-7464-b3ff-d72ff9663a82` | `72d99955-1e1b-56bd-bb69-bc361bfddaf1` (Parent capture) | Native `555e5fbb-f188-4876-afdc-278b7ca69b0b` |
| Workflow | External Task | `01a24e38-1c90-7c2c-a6d5-e51a9f10e245` | `01a24e38-0967-7af1-8fda-d1164eb93f54` | Task `5f54057a-c571-45a4-9164-5b56bacf45a5` |

The Native rows were observed by the child runtime and published-version ledger. The Temporary rows used the captured Parent configuration and a separate Native execution. Each External Task row had one initial Send, at least one Get, and one supplement tied to the original Task. Workflow and Agent App also each returned a separate direct Message with no Task ID. Both root traces retained the correct hierarchy and permissions. External zero usage stayed zero, absent usage stayed unknown, and provider step tokens were excluded from totals.

## Waiting, stopping and concurrency

The race run `66686357572746cfbb7d05e97c99fd85` covered 20 root executions, 27 checks and 71 HTTP requests on the same source. Both entrypoints ran actual Native `request_parent_input` with a previously delivered sandbox file and actual A2A `input-required` with the provider's prior artifact. B completed while the model waited on A. A's original Call accepted the supplement and later delivered a separate final result. When A's terminal arrived first, it won the wait. When the Parent finished normally or through the user stop route first, the stored question stayed in history without a late offer or an output rewrite. In both External cancel orders, the receiver saw one Cancel on the original Task. A cancellation confirmation stayed `Stopped`, and an authoritative successful result retained its output without a false stop confirmation.

The Call deadline is recorded at admission as the earlier of the configured Call budget and the Parent deadline. Queuing uses that same budget. Wait timeouts affect the matching wait only. A lost response keeps the original association and reservation until an authoritative terminal or the recovery policy resolves it. File egress remains subject to the admitted target, and in-flight revocation is enforced on future operations and reads. Material already sent to the peer remains outside that boundary.

The cycle run `45c5f10306d24bd7bfddc88111417e83` passed nine checks and 41 HTTP requests over four actual root runs. Both entrypoints published A → B → A and admitted the recurring A with its own Call, execution and context under B. With a one-slot isolated workspace and a 12-second Call budget, the recurring child borrowed B's slot. The positive runs completed normally. In the deadline runs, B hit its deadline and both actual child executions confirmed stop and released their context claims, while the root returned its independent final output. The recurring A could receive stop intent from B's closure as well as the inherited deadline.

Exact-source lost-receipt run `b7c70f60d43c427c8ea3cbab3d2d38c0` passed 5 checks and 29 HTTP requests. On both entrypoints the HTTPS peer accepted one Send and dropped that response. Recovery observed the original uncertain Invocation without resending. The old Call refused continuation. An explicit independent Call returned a direct Message successfully.

## PRD §6 and §7 evidence index

| Area | Evidence |
| --- | --- |
| Config, candidates, `@Agent`, legacy config and publication | Direct candidate and Card checks, invalid references, Workflow Checklist incomplete, and Composer concurrency records. The explicit remove and old Add replay remained intact in both Composer entrypoints. [Config](https://linear.app/dify/issue/DIFY-3082) · [Targets](https://linear.app/dify/issue/DIFY-3083) · [Publication](https://linear.app/dify/issue/DIFY-3085) |
| Context, supplements, versions and retained input | Exact-source race and ledger evidence above. Native version pin and old-context continuation, Temporary context isolation and capture, and External connection rotation have linked end-to-end records. [Native](https://linear.app/dify/issue/DIFY-3088) · [Temporary](https://linear.app/dify/issue/DIFY-3086) · [External](https://linear.app/dify/issue/DIFY-3090) |
| Queue, delivery, stop, revocation and loss | PostgreSQL contention, close and offer boundaries, one successful result per Call, original Task cancellation and archived worker restart, lease/deadline and stop-unconfirmed cases. [Durable Call](https://linear.app/dify/issue/DIFY-3084) · [Parent delivery](https://linear.app/dify/issue/DIFY-3087) · [Scheduler](https://linear.app/dify/issue/DIFY-3089) |
| Files, evidence projection, and permissions | Protected file transfer and retention, cross-actor and cross-tenant controls, separate Parent and target Logs, scoped Internal trace, provider export and once-per-execution usage. [Files](https://linear.app/dify/issue/DIFY-3092) · [Logs](https://linear.app/dify/issue/DIFY-3091) · [Tracing](https://linear.app/dify/issue/DIFY-3093) |

The linked implementation runs record their own source and execution windows. For example, the earlier controlled-peer BYOA run correlated 36 deliveries with 36 unique Send requests, and the Native scheduling run correlated 31 actual child runs with 31 create requests. These are historical fault and concurrency observations alongside the current candidate runs.

## Migration and emergency policy

Disposable PostgreSQL 15.20 applied `f3091ab12106 → a3093tr1207 → f3091ab12106 → a3093tr1207` using normal Alembic commands. Durable concurrency run `5a2db32674814fdeb136f459e94ec39f` passed 46 checks across App and Workflow using independent processes and real locks. The downgrade and re-upgrade preserved the identity and status digest of 22 Calls, 20 contexts and six messages. The new usage table and freeze fields are removed on downgrade and recreated on re-upgrade. The scratch proof contains no historical usage rows to restore.

With `EXTERNAL_AGENTS_ENABLED=false` and `EXTERNAL_AGENTS_DRAIN_WHILE_DISABLED=true`, the exact application composition rejected fresh External admission and pre-dispatch against an otherwise available asset. Beat still configured recovery, command drain and maintenance on `external_agents` and the trace queue route remained configured. This proof samples policy and routing. Live draining of an active Task in the target deployment is part of the outstanding rollout check.

Compatibility run `385c6aa9cf794a68a010b03f2665b9fe` passed 6 checks and 49 HTTP requests. It replayed the unmanaged Agent payload, the non-delegating Agent App and Workflow Agent v2, and the existing BYOA Overview Test, External Node debug, published Workflow and Monitoring. Live Celery replies confirmed the configured queues and registered work. Beat configuration was captured independently.

## Local and pipeline verification

The scoped API run passed 2,815 cases, including pre-existing Agent App configuration, Agent v2, Call ownership, scheduling, publication, logging, tracing, A2A compatibility, and queue controls. Four added unit cases cross the first authoritative A2A terminal with open versus closed Parent states. The prior source commit's pipeline passed, including PostgreSQL and MySQL migration jobs. The current PR check runs cover the follow-up test and this report. [PR #47716](https://github.com/langgenius/dify/pull/47716)

## Release gate

The isolated provider validates A2A behavior and receiver counts. The shared Agent dev rollout was still observed at `5ec488b94f1431581c1341c6e99d22e7434242ec`. Its dedicated `external_agents` consumer is useful historical environment evidence. That deployed revision predates the Agent Call External worker task, Call Logs endpoint and candidate schema. A version-matched Alpha Web build and target environment BYOA proof with actual delegation, Task Get and Cancel are still pending. The coordination cards currently have no assigned owners. [Frontend Alpha](https://linear.app/dify/issue/DIFY-3069) · [BYOA environment](https://linear.app/dify/issue/DIFY-3042) · [BYOA release acceptance](https://linear.app/dify/issue/DIFY-3043)
