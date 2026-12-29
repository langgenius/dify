# Frontend architecture

Use these 39 rules to review frontend behaviour and the tests that verify it.
Each rule links to changes that demonstrate the failure or its fix.
A **Check** describes a case to verify. See [how to use a rule](../README.md#how-to-use-a-rule)
and [how to maintain the standards](../README.md#maintaining-the-standards).

## Index

| Topic                                                     | Rules | Use when reviewing                                                                        |
| --------------------------------------------------------- | ----: | ----------------------------------------------------------------------------------------- |
| [Data and navigation](data-and-navigation.md)             |     9 | Read failures, writes, sessions, optimistic recovery, policy gating, links and base paths |
| [State and editing](state-and-editing.md)                 |     5 | Preferences, corrupt storage, drafts, typed values, masked secrets and validation         |
| [Asynchronous work and streaming](async-and-streaming.md) |     6 | Operation identity, polling, task outcomes, replay and partial writes                     |
| [Interaction and focus](interaction-and-focus.md)         |     7 | Confirmation, submission, dialog sessions, focus, nested controls, browser APIs and IME   |
| [Rendering and lifecycle](rendering-and-lifecycle.md)     |     4 | Deferred/consent-gated loading, streaming cost, interaction continuity and cleanup        |
| [Frontend testing](testing.md)                            |     8 | Browser runtimes, accessible queries, native input, contract fakes, determinism and a11y  |

## Reviews that cross topics

- **Saving while a refresh is pending.** Keep the [newer draft](state-and-editing.md#dify-fe-state-02)
  when the save completes. Release the [older read](data-and-navigation.md#dify-fe-data-02)
  last and verify that another reader still sees the saved version. In the test,
  [synchronise on the transition](testing.md#dify-fe-test-06).
- **Deleting a row from a menu.** Verify the [current impact](interaction-and-focus.md#dify-fe-ui-01),
  check that cancelling cannot [open the row](interaction-and-focus.md#dify-fe-ui-05) and
  inspect [keyboard focus](interaction-and-focus.md#dify-fe-ui-04) after the row disappears.
  Check [where the next key goes](testing.md#dify-fe-test-03) in a browser.
- **Reconnecting during a run.** Match [replayed results](async-and-streaming.md#dify-fe-async-05)
  to their calls, preserve the [active control](rendering-and-lifecycle.md#dify-fe-render-03)
  and ignore [events from the old subscription](async-and-streaming.md#dify-fe-async-04).
- **Editing credentials across workspace switches.** Keep [masked secrets](state-and-editing.md#dify-fe-state-04)
  out of submissions and account autofill, [isolate each dialog session](interaction-and-focus.md#dify-fe-ui-03)
  and [discard tenant-scoped state](data-and-navigation.md#dify-fe-data-07) on switch or sign-out.

## Related guidance

- [Capability specifications](../../specs/) define product behaviour. The
  [architecture index](../README.md) covers backend and cross-service guarantees, including
  [security and authorisation](../security-and-authorization.md),
  [external services and contracts](../external-services-and-contracts.md),
  [empty values](../backend-layering-and-typing.md#dify-arch-06),
  [time zones](../backend-layering-and-typing.md#dify-arch-08) and
  [general testing standards](../testing-and-ci.md).
- [Web](../../../web/AGENTS.md) owns app conventions, including localisation.
  [Dify UI](../../../packages/dify-ui/AGENTS.md) owns shared components and public interfaces.
- Follow the [component guide](../../../.agents/skills/how-to-write-component/SKILL.md)
  and [data fetching guide](../../../.agents/skills/frontend-data-fetching/SKILL.md)
  for implementation choices.
- For test environments and tooling, follow the [Web test policy](../../../web/docs/test.md)
  or the [Dify UI testing guide](../../../packages/dify-ui-docs/content/contributing/testing/index.mdx).

## All rules

Use the permanent ID when linking to a rule. Expand a topic to find its checks and evidence.

<details>
<summary>Data and navigation (9)</summary>

- [DIFY-FE-DATA-01 — Show an empty result only when the read confirms it](data-and-navigation.md#dify-fe-data-01)
- [DIFY-FE-DATA-02 — Prevent an earlier read from undoing a confirmed write](data-and-navigation.md#dify-fe-data-02)
- [DIFY-FE-DATA-03 — Search and locate records across the full result set](data-and-navigation.md#dify-fe-data-03)
- [DIFY-FE-DATA-04 — Update records by stable identity without overwriting unmodified fields](data-and-navigation.md#dify-fe-data-04)
- [DIFY-FE-DATA-05 — Restore explicit navigation state before applying preferences](data-and-navigation.md#dify-fe-data-05)
- [DIFY-FE-DATA-06 — Resolve each destination against its deployment base once](data-and-navigation.md#dify-fe-data-06)
- [DIFY-FE-DATA-07 — Isolate or discard client state across account and workspace boundaries](data-and-navigation.md#dify-fe-data-07)
- [DIFY-FE-DATA-08 — Roll back optimistic writes selectively and recover cleanly from failures](data-and-navigation.md#dify-fe-data-08)
- [DIFY-FE-DATA-09 — Gate views, queries and entry points on authoritative policy](data-and-navigation.md#dify-fe-data-09)

</details>

<details>
<summary>State and editing (5)</summary>

- [DIFY-FE-STATE-01 — Keep unset preferences distinct and tolerate corrupt client storage](state-and-editing.md#dify-fe-state-01)
- [DIFY-FE-STATE-02 — Preserve edits made after the last saved revision](state-and-editing.md#dify-fe-state-02)
- [DIFY-FE-STATE-03 — Preserve exact identity, type and empty-value semantics across round trips](state-and-editing.md#dify-fe-state-03)
- [DIFY-FE-STATE-04 — Keep masked secrets out of submissions, copy actions and account autofill](state-and-editing.md#dify-fe-state-04)
- [DIFY-FE-STATE-05 — Validate the action against its current revision and dependencies](state-and-editing.md#dify-fe-state-05)

</details>

<details>
<summary>Asynchronous work and streaming (6)</summary>

- [DIFY-FE-ASYNC-01 — Apply a result only to the operation that requested it](async-and-streaming.md#dify-fe-async-01)
- [DIFY-FE-ASYNC-02 — Poll only while an observer needs further progress](async-and-streaming.md#dify-fe-async-02)
- [DIFY-FE-ASYNC-03 — Distinguish request progress from the remote outcome](async-and-streaming.md#dify-fe-async-03)
- [DIFY-FE-ASYNC-04 — End a stream once and detach it from the departing view](async-and-streaming.md#dify-fe-async-04)
- [DIFY-FE-ASYNC-05 — Match streamed updates to individual executions](async-and-streaming.md#dify-fe-async-05)
- [DIFY-FE-ASYNC-06 — Resume a partial write at the first unfinished step](async-and-streaming.md#dify-fe-async-06)

</details>

<details>
<summary>Interaction and focus (7)</summary>

- [DIFY-FE-UI-01 — Bind confirmation to the target, its current impact and loss risk](interaction-and-focus.md#dify-fe-ui-01)
- [DIFY-FE-UI-02 — Submit one write for one pending action](interaction-and-focus.md#dify-fe-ui-02)
- [DIFY-FE-UI-03 — Isolate each opening of a dialog](interaction-and-focus.md#dify-fe-ui-03)
- [DIFY-FE-UI-04 — Hand focus to a surviving control and avoid unsolicited focus theft](interaction-and-focus.md#dify-fe-ui-04)
- [DIFY-FE-UI-05 — Keep nested actions independent of their container](interaction-and-focus.md#dify-fe-ui-05)
- [DIFY-FE-UI-06 — Handle unavailable or rejected browser capabilities without false success](interaction-and-focus.md#dify-fe-ui-06)
- [DIFY-FE-UI-07 — Respect IME composition and text-editing focus in keyboard handlers](interaction-and-focus.md#dify-fe-ui-07)

</details>

<details>
<summary>Rendering and lifecycle (4)</summary>

- [DIFY-FE-RENDER-01 — Keep expensive or consent-gated optional work off the initial path](rendering-and-lifecycle.md#dify-fe-render-01)
- [DIFY-FE-RENDER-02 — Limit frequent updates to the work that changed](rendering-and-lifecycle.md#dify-fe-render-02)
- [DIFY-FE-RENDER-03 — Preserve active interactions and ready content as views update](rendering-and-lifecycle.md#dify-fe-render-03)
- [DIFY-FE-RENDER-04 — Release browser resources with their owner](rendering-and-lifecycle.md#dify-fe-render-04)

</details>

<details>
<summary>Frontend testing (8)</summary>

- [DIFY-FE-TEST-01 — Match the test runtime to the browser contract and keep UI owners real](testing.md#dify-fe-test-01)
- [DIFY-FE-TEST-02 — Identify the control through its accessible name and context](testing.md#dify-fe-test-02)
- [DIFY-FE-TEST-03 — Observe the result of native browser input directly](testing.md#dify-fe-test-03)
- [DIFY-FE-TEST-04 — Exercise the production API path and validate boundary payloads](testing.md#dify-fe-test-04)
- [DIFY-FE-TEST-05 — Pin the browser environment and fail on unexpected console errors](testing.md#dify-fe-test-05)
- [DIFY-FE-TEST-06 — Synchronise assertions across retained views and browser animations](testing.md#dify-fe-test-06)
- [DIFY-FE-TEST-07 — Reset shared-page browser state and unmount views before releasing fixtures](testing.md#dify-fe-test-07)
- [DIFY-FE-TEST-08 — Match visual and accessibility checks to the claim](testing.md#dify-fe-test-08)

</details>
