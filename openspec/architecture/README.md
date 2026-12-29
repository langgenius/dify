# Architecture and coding standards

Start with the resource, interaction or service boundary that changes. The
[frontend index](frontend/README.md) groups 39 rules by topic. The
[backend and cross-service list](#all-rules) covers 85 rules for the Python backend,
service contracts, deployment and CI.

Product behaviour belongs in the [capability specifications](../specs/). Keep package
conventions in their own guides. For frontend and design system changes, follow
[web/AGENTS.md](../../web/AGENTS.md) and [packages/dify-ui/AGENTS.md](../../packages/dify-ui/AGENTS.md).

## Index

| Topic                                                                 | Rules | Use when reviewing                                                            |
| --------------------------------------------------------------------- | ----: | ----------------------------------------------------------------------------- |
| [Layering and types](backend-layering-and-typing.md)                  |    12 | Dependency direction, decision ownership, validation, time and stored formats |
| [Data access and concurrency](data-access-and-concurrency.md)         |    21 | Transaction scope, query cost, locking, caches, leases and recovery           |
| [Security and authorisation](security-and-authorization.md)           |    16 | Access decisions, credentials, untrusted input and disclosure                 |
| [External services and contracts](external-services-and-contracts.md) |    16 | Interface changes, failure handling, deadlines, retries and compatibility     |
| [Deployment and runtime](deployment-and-runtime.md)                   |     9 | Configuration, readiness, storage, workers, resource budgets and telemetry    |
| [Testing and continuous integration](testing-and-ci.md)               |    11 | Test design, isolation, selection, build checks and release provenance        |
| [Frontend](frontend/README.md)                                        |    39 | Navigation, editing, asynchronous work, interaction, rendering and testing    |

## How to use a rule

- **Rule** states when the constraint applies and what the implementation must guarantee.
- **Why** explains how a failure happens and what a caller or operator would observe.
- **Evidence** supports the explanation with selected changes. A single case shows
  that a failure is possible. Independent fixes show recurrence. A fix and its follow-up
  together explain a trade-off. The number of links alone cannot establish which applies.
- **Check** describes a test case with inputs and an observable result. Use it in review
  or turn it into a regression test. Verify existing coverage in the adopting system.

For reuse in another system, keep the condition, required outcome and failure mechanism.
Choose the local implementation and try the check against it. Keep the ID when citing the
original rule. Record any narrower scope or exception with its reason and compensating check.

## Reviews that cross topics

- **Batching database reads.** Preserve [ownership](data-access-and-concurrency.md#dify-data-01)
  and [page order](data-access-and-concurrency.md#dify-data-08). Increase the number of
  references while keeping the [distinct keys](data-access-and-concurrency.md#dify-data-09)
  fixed. Compare [both the result and the work performed](testing-and-ci.md#dify-test-04).
- **Retrying after a lost response.** Establish [whether replay is safe](external-services-and-contracts.md#dify-ext-14),
  confirm [who can still publish](data-access-and-concurrency.md#dify-data-18) and reconcile
  [reserved capacity](deployment-and-runtime.md#dify-ops-06) before admitting more work.
- **Changing a data format.** Read [older input](external-services-and-contracts.md#dify-ext-15)
  and compare [saved values](backend-layering-and-typing.md#dify-arch-12) across versions.
  Interrupt the [migration](data-access-and-concurrency.md#dify-data-16) and run it again.
- **Retrying a form submission.** Prevent [duplicate submissions](frontend/interaction-and-focus.md#dify-fe-ui-02),
  identify [which steps committed](frontend/async-and-streaming.md#dify-fe-async-06) and
  verify the service's [replay guarantee](external-services-and-contracts.md#dify-ext-14).

## Maintaining the standards

1. Start with a real failure or an enforced convention. Read the change, its tests and later
   corrections. For an optimisation, identify what work disappeared and what stayed equivalent.
   Count a backport and its original as one example.
2. State the constraint without product names, endpoints, repository paths or local defaults.
   Try it against a second module with different data. If only the original feature can violate
   it, describe the behaviour in the [capability specification](../specs/) instead.
3. Follow the [review workflow](../README.md#workflow). When a change relies on a rule
   or needs an exception, citing its ID can help reviewers. Keep routine fixes and rollout
   notes in the pull request. Update these standards when a durable constraint changes.
   Prefer an automated check when a test or linter can enforce it.
4. Add a permanent ID only for a distinct decision. Use the next number in its topic and
   update the index. Link the relevant guides in the topic introduction. When adding
   evidence, verify it against integrated history. Never reuse a retired number.

The KnowledgeFS service maintains its own rules in the knowledge-fs repository under
`openspec/architecture/`. For changes that depend on both services, cite the applicable
`KFS-…` and `DIFY-…` rules together.

## All rules

Open the [frontend rule list](frontend/README.md#all-rules) or expand a backend or
cross-service topic below. Links use the permanent ID so a title can change without
breaking references.

<details>
<summary>Backend layering and typing (12)</summary>

- [DIFY-ARCH-01 — Point dependencies towards the application core](backend-layering-and-typing.md#dify-arch-01)
- [DIFY-ARCH-02 — Translate failures once at the protocol boundary](backend-layering-and-typing.md#dify-arch-02)
- [DIFY-ARCH-03 — Split modules along independent responsibilities](backend-layering-and-typing.md#dify-arch-03)
- [DIFY-ARCH-04 — Model closed choices with enums and alternative shapes with tagged unions](backend-layering-and-typing.md#dify-arch-04)
- [DIFY-ARCH-05 — Make runtime values satisfy their declared types](backend-layering-and-typing.md#dify-arch-05)
- [DIFY-ARCH-06 — Distinguish omission, null and explicit empty values](backend-layering-and-typing.md#dify-arch-06)
- [DIFY-ARCH-07 — Validate boundary data before coercion or side effects](backend-layering-and-typing.md#dify-arch-07)
- [DIFY-ARCH-08 — Represent instants in UTC and keep the zone of a local schedule](backend-layering-and-typing.md#dify-arch-08)
- [DIFY-ARCH-09 — Apply one availability policy and preserve authorised recovery](backend-layering-and-typing.md#dify-arch-09)
- [DIFY-ARCH-10 — Keep managed rows and sessions inside the persistence boundary](backend-layering-and-typing.md#dify-arch-10)
- [DIFY-ARCH-11 — Give each invariant one owner and pass it explicit facts](backend-layering-and-typing.md#dify-arch-11)
- [DIFY-ARCH-12 — Preserve the meaning of saved values across format changes](backend-layering-and-typing.md#dify-arch-12)

</details>

<details>
<summary>Data access and concurrency (21)</summary>

- [DIFY-DATA-01 — Scope every read and write to the full ownership chain](data-access-and-concurrency.md#dify-data-01)
- [DIFY-DATA-02 — Give one caller ownership of each atomic transaction](data-access-and-concurrency.md#dify-data-02)
- [DIFY-DATA-03 — Release database connections and write locks before slow work](data-access-and-concurrency.md#dify-data-03)
- [DIFY-DATA-04 — Defer side effects until the outer transaction commits by default](data-access-and-concurrency.md#dify-data-04)
- [DIFY-DATA-05 — Make the write and its precondition atomic](data-access-and-concurrency.md#dify-data-05)
- [DIFY-DATA-06 — Arbitrate concurrent creation on the logical key](data-access-and-concurrency.md#dify-data-06)
- [DIFY-DATA-07 — Resolve known keys directly and follow complete scans to their end](data-access-and-concurrency.md#dify-data-07)
- [DIFY-DATA-08 — Use a total order and count the same eligible set](data-access-and-concurrency.md#dify-data-08)
- [DIFY-DATA-09 — Batch related reads and writes without changing the result](data-access-and-concurrency.md#dify-data-09)
- [DIFY-DATA-10 — Preserve storage semantics across supported engines and versions](data-access-and-concurrency.md#dify-data-10)
- [DIFY-DATA-11 — Select maintenance targets by exact type and guarantee progress](data-access-and-concurrency.md#dify-data-11)
- [DIFY-DATA-12 — Make background work safe to redeliver](data-access-and-concurrency.md#dify-data-12)
- [DIFY-DATA-13 — Record one terminal outcome and reject late updates](data-access-and-concurrency.md#dify-data-13)
- [DIFY-DATA-14 — Isolate mutable request state from shared objects](data-access-and-concurrency.md#dify-data-14)
- [DIFY-DATA-15 — Match cache identity and lifetime to the result](data-access-and-concurrency.md#dify-data-15)
- [DIFY-DATA-16 — Design migrations for live data and interrupted upgrades](data-access-and-concurrency.md#dify-data-16)
- [DIFY-DATA-17 — Prove shared data is unused before deleting it](data-access-and-concurrency.md#dify-data-17)
- [DIFY-DATA-18 — Verify lease ownership at publication and release](data-access-and-concurrency.md#dify-data-18)
- [DIFY-DATA-19 — Hold each concurrency slot for the lifetime of the work](data-access-and-concurrency.md#dify-data-19)
- [DIFY-DATA-20 — Separate resumable state from signals specific to one attempt](data-access-and-concurrency.md#dify-data-20)
- [DIFY-DATA-21 — Establish event delivery before starting the producer](data-access-and-concurrency.md#dify-data-21)

</details>

<details>
<summary>Security and authorisation (16)</summary>

- [DIFY-SEC-01 — Authorise each operation by its effect](security-and-authorization.md#dify-sec-01)
- [DIFY-SEC-02 — Authorise and execute the same validated request](security-and-authorization.md#dify-sec-02)
- [DIFY-SEC-03 — Recheck permissions when protected work begins](security-and-authorization.md#dify-sec-03)
- [DIFY-SEC-04 — Revoke the entire grant and invalidate derived credentials](security-and-authorization.md#dify-sec-04)
- [DIFY-SEC-05 — Bind each credential to its intended audience and scope](security-and-authorization.md#dify-sec-05)
- [DIFY-SEC-06 — Derive trusted origins from configuration](security-and-authorization.md#dify-sec-06)
- [DIFY-SEC-07 — Apply atomic rate limits per caller and across the service](security-and-authorization.md#dify-sec-07)
- [DIFY-SEC-08 — Enforce destination policy and bound reads before buffering](security-and-authorization.md#dify-sec-08)
- [DIFY-SEC-09 — Scope lists, aggregates and errors to visible records](security-and-authorization.md#dify-sec-09)
- [DIFY-SEC-10 — Limit public errors and diagnostics to approved fields](security-and-authorization.md#dify-sec-10)
- [DIFY-SEC-11 — Encode values for the grammar that consumes them](security-and-authorization.md#dify-sec-11)
- [DIFY-SEC-12 — Separate secret edits from masked displays](security-and-authorization.md#dify-sec-12)
- [DIFY-SEC-13 — Preserve the selected credential across handoffs](security-and-authorization.md#dify-sec-13)
- [DIFY-SEC-14 — Verify authority before issuing or renewing a file link](security-and-authorization.md#dify-sec-14)
- [DIFY-SEC-15 — Bind callbacks to the initiating authorisation](security-and-authorization.md#dify-sec-15)
- [DIFY-SEC-16 — Audit delegated operations through their final outcome](security-and-authorization.md#dify-sec-16)

</details>

<details>
<summary>External services and contracts (16)</summary>

- [DIFY-EXT-01 — Route calls through a typed client with explicit operations](external-services-and-contracts.md#dify-ext-01)
- [DIFY-EXT-02 — Let the service that owns the state apply the change](external-services-and-contracts.md#dify-ext-02)
- [DIFY-EXT-03 — Preserve failures as validated, machine-readable outcomes](external-services-and-contracts.md#dify-ext-03)
- [DIFY-EXT-04 — Generate public schemas from runtime contracts](external-services-and-contracts.md#dify-ext-04)
- [DIFY-EXT-05 — Regenerate derived artefacts with their sources](external-services-and-contracts.md#dify-ext-05)
- [DIFY-EXT-06 — Isolate failures of optional dependencies](external-services-and-contracts.md#dify-ext-06)
- [DIFY-EXT-07 — Bound outbound waits and release each response](external-services-and-contracts.md#dify-ext-07)
- [DIFY-EXT-08 — Coordinate backend app-invocation entry-point changes with the SaaS proxy](external-services-and-contracts.md#dify-ext-08)
- [DIFY-EXT-09 — Preserve the authorised scope and deadline across full-text searches](external-services-and-contracts.md#dify-ext-09)
- [DIFY-EXT-10 — Authorise tenant storage separately from admitting each write](external-services-and-contracts.md#dify-ext-10)
- [DIFY-EXT-11 — Invalidate affected tenant credentials only after the binding change commits](external-services-and-contracts.md#dify-ext-11)
- [DIFY-EXT-12 — Resolve transferred references in the destination before writing](external-services-and-contracts.md#dify-ext-12)
- [DIFY-EXT-13 — Decode streamed records independently of network chunks](external-services-and-contracts.md#dify-ext-13)
- [DIFY-EXT-14 — Retry only when both the input and the effect are replayable](external-services-and-contracts.md#dify-ext-14)
- [DIFY-EXT-15 — Translate supported versions at the boundary](external-services-and-contracts.md#dify-ext-15)
- [DIFY-EXT-16 — Preserve input identity across batch operations](external-services-and-contracts.md#dify-ext-16)

</details>

<details>
<summary>Deployment and runtime (9)</summary>

- [DIFY-OPS-01 — Give each setting one default and verify the value in use](deployment-and-runtime.md#dify-ops-01)
- [DIFY-OPS-02 — Require a successful probe before starting dependent work](deployment-and-runtime.md#dify-ops-02)
- [DIFY-OPS-03 — Initialise each persistent volume before its first writer starts](deployment-and-runtime.md#dify-ops-03)
- [DIFY-OPS-04 — Match every queue to a capable worker and reserve capacity for recovery](deployment-and-runtime.md#dify-ops-04)
- [DIFY-OPS-05 — Stop admission before draining work and releasing resources](deployment-and-runtime.md#dify-ops-05)
- [DIFY-OPS-06 — Reserve capacity when admitting work and reuse the reservation on retry](deployment-and-runtime.md#dify-ops-06)
- [DIFY-OPS-07 — Count reported work once across retries, aggregation and cancellation](deployment-and-runtime.md#dify-ops-07)
- [DIFY-OPS-08 — Isolate telemetry by invocation and keep logging free of lookups](deployment-and-runtime.md#dify-ops-08)
- [DIFY-OPS-09 — Bound memory before allocation and throughout expansion](deployment-and-runtime.md#dify-ops-09)

</details>

<details>
<summary>Testing and continuous integration (11)</summary>

- [DIFY-TEST-01 — Run every applicable check and preserve each failure](testing-and-ci.md#dify-test-01)
- [DIFY-TEST-02 — Make test doubles preserve the behaviour under test](testing-and-ci.md#dify-test-02)
- [DIFY-TEST-03 — Test the observable outcome at the boundary that owns it](testing-and-ci.md#dify-test-03)
- [DIFY-TEST-04 — Reproduce the failure and check the guarantees a change must preserve](testing-and-ci.md#dify-test-04)
- [DIFY-TEST-05 — Control time and wait for the event that proves completion](testing-and-ci.md#dify-test-05)
- [DIFY-TEST-08 — Fix the finding or narrow the exception to its cause](testing-and-ci.md#dify-test-08)
- [DIFY-TEST-10 — Require explicit check results on every path to deployment](testing-and-ci.md#dify-test-10)
- [DIFY-TEST-11 — Link each specified outcome to the test that demonstrates it](testing-and-ci.md#dify-test-11)
- [DIFY-TEST-12 — Isolate mutable fixtures and stop their users before teardown](testing-and-ci.md#dify-test-12)
- [DIFY-TEST-13 — Preserve test coverage when selecting and splitting CI work](testing-and-ci.md#dify-test-13)
- [DIFY-TEST-14 — Trace each release to the reviewed source and tested revision](testing-and-ci.md#dify-test-14)

</details>
