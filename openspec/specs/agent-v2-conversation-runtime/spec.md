# Agent V2 Conversation Runtime

## Purpose

Define configuration selection and conversation ownership for standalone Agent V2 chat in Console Preview, the published Web App, and the Service API. Workflow nodes are covered by [Workflow Execution](../agent-v2-workflow-execution/spec.md). This spec does not define the standalone Agent backend protocol. See [Lifecycle](../agent-v2-lifecycle/spec.md#terminology) for draft and snapshot terminology.

For standalone backend behavior, see [Backend Run](../agent-v2-backend-run/spec.md) and [Backend Session](../agent-v2-backend-session/spec.md).

## Requirements

### Requirement: Keep reply files and scheduling independent of temporary transfers

A Parent's successful reply SHALL make the explicitly handed-off files of its completed direct children downloadable to the original, authorized conversation owner. The user SHALL receive file cards, never a sandbox transfer credential in answer text. Reopening an authorized conversation SHALL refresh download access without extending an old link. Revocation, deletion and execution boundaries still apply.

#### Scenario: Download delivered files from a Parent reply

- **WHEN** a Parent accepts a direct child's file result and completes the turn in Preview or a published Web App
- **THEN** the owner can download the original bytes from a file card in the reply and after reopening the conversation
- **AND** unselected inputs, staged files and another caller's files are not exposed

#### Scenario: Show child output once without transfer credentials

- **WHEN** a child streams text containing a transfer link across several updates
- **THEN** Thinking presents the completed reply once and neither the live output nor the logs disclose credential fragments
- **AND** the Parent's answer contains no runtime download link

### Requirement: Release workspace capacity on an uncertain result

Delegated executions with an unknown outcome or an unconfirmed stop SHALL cease consuming workspace concurrency immediately. This SHALL NOT imply a successful stop or authorize redispatch.

#### Scenario: Release capacity on uncertain outcomes

- **WHEN** an External Agent leaves a Call with unknown outcome or unconfirmed stop
- **THEN** the next eligible Call can take its place without waiting for the uncertain Call's deadline
- **AND** the original Call retains its status and details until authoritative evidence changes its state

### Requirement: Count production calls in External Agent Monitoring

External Agent Monitoring SHALL count a delegated dispatch only when the originating Agent App, Workflow or Chatflow run is a confirmed production run. Every level of delegation inherits that classification. Calls, average duration, reported tokens and reporting coverage SHALL use the same eligible dispatches for totals and daily trends. This classification SHALL NOT affect logs or billing.

#### Scenario: Count external delegations by root run

- **WHEN** an External Agent receives calls through Agent Preview, Builder, node tests, workflow debugging and published applications
- **THEN** only the production dispatches count, even when an intermediate Agent is published or multiple nodes share a workflow run
- **AND** each eligible dispatch contributes once within the viewer's permitted application scope

#### Scenario: Omit unverified external delegations

- **WHEN** the originating execution of a delegated call cannot be verified
- **THEN** that call contributes to none of the production metrics
- **AND** directly dispatched production calls remain eligible

### Requirement: Select Published Configuration for Public Conversations

The Web App and Service API SHALL require a published Agent configuration for public generation. A new conversation SHALL use the active published snapshot, not unpublished shared or personal draft edits. When an existing conversation already owns a workspace binding, generation SHALL use the immutable snapshot associated with that binding and SHALL NOT substitute the latest active snapshot if the binding or its generation is unavailable or invalid.

#### Scenario: Start a conversation while newer draft changes are pending

- **GIVEN** the Agent has published configuration A and unpublished draft configuration B
- **WHEN** a caller starts a new Web App or Service API conversation
- **THEN** the conversation runs with A, not B

#### Scenario: Continue a conversation after publishing a new version

- **GIVEN** an existing conversation is bound to published configuration A and configuration B is now active
- **WHEN** its owner continues that conversation and its binding is valid
- **THEN** it runs with A
- **AND** a new conversation runs with B

#### Scenario: Reject an unavailable conversation binding

- **GIVEN** an existing conversation has a binding reference that cannot be resolved or does not match its recorded generation
- **WHEN** its owner requests another turn
- **THEN** generation fails without switching the conversation to the current active snapshot

### Requirement: Keep Console Preview Separate from Build and Published Chat

Console Preview SHALL be available on Cloud and Enterprise and SHALL use the shared draft, not the personal build draft or published snapshot. Preview conversations SHALL be scoped to the workspace, Agent, and account. A request with no conversation ID SHALL start a new conversation; a supplied ID SHALL identify the caller's current Preview conversation in that scope.

#### Scenario: Preview distinct shared and personal drafts

- **GIVEN** Preview is available and the shared draft and caller's personal build draft have different instructions
- **WHEN** the caller sends a message in Console Preview
- **THEN** Preview runs against the shared draft rather than the personal build draft

#### Scenario: Reject a non-current or unowned conversation

- **WHEN** a caller sends a Preview message with a conversation ID other than their current Preview conversation for that Agent
- **THEN** the system reports the conversation as not found without invoking generation

#### Scenario: Attempt Preview on Community Edition

- **WHEN** a caller requests Console Preview generation on Community Edition
- **THEN** the API responds with `403 agent_preview_unavailable` before creating a Preview conversation

### Requirement: Identify delegated conversations in Agent logs

An authorized reader SHALL be able to distinguish conversations delegated to the selected Dify Agent from direct runs. A delegated conversation SHALL show the current display name of its immediate caller when that Agent is visible to the reader. The distinction SHALL be local to the target conversation and SHALL NOT grant access to the delegating Agent's logs.

#### Scenario: Distinguish direct runs from incoming delegations

- **GIVEN** the same Agent runs directly and as a child of another Agent
- **WHEN** a reader opens the target Agent's logs
- **THEN** only the delegated conversation is marked as a sub-agent conversation
- **AND** a direct Workflow node execution is not marked as a delegation
- **AND** direct runs have no caller name

#### Scenario: Show the immediate caller in a nested delegation

- **GIVEN** a coordinator delegates to a reviewer who delegates to a researcher
- **WHEN** an authorized reader opens the researcher's logs
- **THEN** the delegated conversation identifies the reviewer as the caller
- **AND** continuing the conversation or filtering its messages preserves that attribution

#### Scenario: Hide an unavailable caller name

- **WHEN** a delegated conversation's caller is missing, archived or outside the reader's visibility
- **THEN** the conversation remains marked as delegated without disclosing a caller name or identifier

#### Scenario: Read a continued delegation

- **GIVEN** a Parent delegates to a Dify Agent and later continues the same assignment
- **WHEN** a reader opens the target conversation in the default log view
- **THEN** the conversation is marked as delegated and both messages are readable
- **AND** explicit source filters still apply

#### Scenario: Reject an unrelated delegation

- **WHEN** a message lacks a source and cannot be linked to a delegation to the selected Agent in the current workspace and conversation
- **THEN** neither the log list nor message history admits it as a delegated message

### Requirement: Inspect delegated activity in Agent logs

Agent logs SHALL show each answer's recorded thoughts, tools and direct Agent Calls in chronological order in a collapsed Thinking section above the answer. Access to the target execution SHALL be checked independently of access to the parent exchange.

#### Scenario: Inspect calls across turns

- **WHEN** a reader expands Thinking on one turn of a conversation
- **THEN** the reader can inspect each recorded call for that turn, including repeated calls to the same Agent
- **AND** a call alone is sufficient to show Thinking, while an answer without activity has no empty section

#### Scenario: Locate an authorized target message

- **WHEN** a reader opens a delegated execution from Workflow or Chatflow logs or revisits its link
- **THEN** the target conversation opens at that message even if the conversation or message is outside the first page
- **AND** a missing or inaccessible message is not replaced by a different turn

#### Scenario: Keep target access separate

- **WHEN** a reader can inspect a parent exchange but no target execution is available to that reader
- **THEN** the exchange has no link to target logs

#### Scenario: Return to the immediate caller

- **WHEN** the reader opens an incoming delegation
- **THEN** the detail identifies the immediate caller by its available name or a generic delegation label
- **AND** only an authorized caller location enables navigation to the originating Agent message or workflow call

### Requirement: Name delegated logs from the original task

A delegated conversation SHALL use the first nonblank line of the initial task as its log title, subject to log redaction. Continuations SHALL keep that title. Shortening long titles for display SHALL NOT change the task delivered to the child. Direct runs SHALL keep their existing titles.

#### Scenario: Keep the original task title across follow-ups

- **WHEN** an Agent App or a Workflow delegates a multiline task to a Dify Agent and later continues the same conversation
- **THEN** the child's log list and detail show the initial task's first line, even when only the follow-up matches a filter
- **AND** another independent call has its own title

#### Scenario: Display a localized fallback for an empty task

- **WHEN** an admitted reader opens a delegated log without usable task text
- **THEN** the title uses a localized caller label if the caller is visible and a localized generic label otherwise

#### Scenario: Show the original task on temporary call logs

- **WHEN** a reader views an authorized temporary assignment and its continuations in a Parent's logs
- **THEN** the supplied task name takes precedence, followed by the initial task's first line and finally the localized temporary Agent label
- **AND** no independent Agent asset or child conversation is created

### Requirement: Read Agent Calls from published Chatflow conversations

An authorized application log reader SHALL be able to inspect the direct Agent Calls of one published Chatflow turn using the workflow run recorded on its message. The reader SHALL receive the same node addresses, paginated exchanges, failure details and file states as in Workflow logs. Access to the target Agent's execution SHALL be checked independently.

#### Scenario: Read calls for one published Chatflow turn

- **GIVEN** several messages in a live conversation run the same Agent node
- **WHEN** a reader selects one message and opens its Thinking details
- **THEN** only that turn's Agent node executions with Calls are listed in execution order
- **AND** a turn with no Calls returns an empty list
- **AND** the selected node exposes only its own tasks, messages, outputs and errors
- **AND** a reader lacking the target log permission receives no link to its execution

#### Scenario: Reject unrelated Chatflow calls

- **WHEN** a reader requests a Call from another workspace, application, turn or node, a deleted conversation, a detached message, a draft or a debugger run
- **THEN** the requested Call and its attachments are unavailable through the published log
- **AND** a Workflow log entry cannot replace the required Chatflow message
- **AND** changing the sender or conversation owner cannot move a Call to an unrelated user
- **AND** a Web guest's earlier messages remain readable after a valid transfer to a signed-in account

#### Scenario: Recheck Chatflow attachment access

- **GIVEN** an authorized reader inspects the output files of an Agent Call in a published Chatflow turn
- **WHEN** the reader follows a download link
- **THEN** the file must still belong to that Call and the reader must still have access to the turn and file
- **AND** a deleted file and a restricted file retain their distinct availability states without disclosing the existence of restricted content

### Requirement: Show delegated output files in their original groups

Agent Call details SHALL preserve declared file variables and the positions of delivered files in each array. Each file's current availability SHALL be evaluated for the reader of the selected Call. Log access alone SHALL NOT grant file access.

#### Scenario: Read grouped file deliveries

- **GIVEN** a child publishes a single file and an ordered array of files
- **WHEN** an authorized reader opens the Call details from an Agent, Workflow, draft node or nested execution
- **THEN** the files retain their declared variable names and types, even for a one-element array
- **AND** repeated references at different positions remain distinct while a retried delivery at the same position appears once
- **AND** files with no declared variable remain readable without a fabricated group

#### Scenario: Check each output file for the current viewer

- **GIVEN** the reader can open a Call with available, restricted and deleted files
- **WHEN** the reader inspects the delivered files
- **THEN** only readable files have a download link
- **AND** restricted files do not disclose whether their content still exists
- **AND** losing a file or losing access leaves the rest of the details readable
- **AND** following a previously issued link checks the current permissions and availability again

### Requirement: Explain a failed Agent Call without exposing provider diagnostics

An authorized reader SHALL receive a safe explanation of a known failure on the selected Call, alongside its machine-readable reason. The explanation SHALL NOT include provider response bodies, exception text, credentials or stack traces. If a safe explanation cannot be determined, it SHALL be omitted.

#### Scenario: Show only the selected Call failure

- **GIVEN** a model request timed out in one delegated execution
- **WHEN** a reader opens that Call from an Agent App, Workflow log, draft test or nested execution
- **THEN** its details identify the model request timeout
- **AND** other Calls and a successful continuation do not inherit the error

#### Scenario: Keep partial results visible on failure

- **GIVEN** a child has produced visible text, messages or files before failing
- **WHEN** an authorized reader inspects that failed Call
- **THEN** retained business output, messages and file access states remain available alongside the failure
- **AND** a provider's error text is not used as business output

#### Scenario: Distinguish a wait ending from execution failure

- **WHEN** the Parent stops waiting or the child is cancelled without a confirmed failure
- **THEN** the Call does not show a failure explanation

### Requirement: Explain individual calls in Thinking

Console Preview and the published Web App SHALL show each direct call using the target information supplied for that call. They SHALL keep unsuccessful outcomes and available explanations visible when the parent finishes, without labeling a successful call as a failure.

#### Scenario: Keep the called Agent visible

- **WHEN** a Dify Agent is removed from the draft after a call
- **THEN** its supplied name and icon remain visible in the current conversation
- **AND** a published Web App reader can see the supplied identity without access to the candidate directory

#### Scenario: Distinguish a missing input from business output

- **WHEN** a child ends with a confirmed input gap
- **THEN** Thinking shows the reason, missing information, completed work and any artifacts once
- **AND** a continuation without a gap displays its own output even if it resembles a gap
- **AND** Workflow logs retain the original output

#### Scenario: Explain external authorization

- **WHEN** an External Agent requests authorization
- **THEN** Thinking and log messages preserve the provider's question and explain that the call ended and must be started again after authorization
- **AND** only a confirmed available, valid authorization destination is offered in a new tab

### Requirement: Use the workspace identity when choosing an External Agent

A Parent SHALL receive each authorized External Agent under its configured Dify name. A differing provider name MAY appear in the description. If configured names also collide, the choices SHALL have distinguishable, stable labels and keep their respective target identities.

#### Scenario: Distinguish External targets by their configured names

- **GIVEN** two authorized External Agents with the same provider name but distinct Dify names
- **WHEN** a Parent selects the second by its Dify name
- **THEN** the second choice resolves to its own connection, independent of the first choice

### Requirement: Respect questions already delivered to the Parent

Waiting on a Call whose unanswered question has reached the Parent model SHALL promptly indicate that the question is already in context without replaying it. An answered, expired or closed question SHALL NOT cause that indication. A newer actionable question or result takes precedence.

#### Scenario: Return an already delivered question without waiting

- **GIVEN** a child asks a question while the Parent waits on another Call
- **AND** the next model request already includes the first child's question
- **WHEN** the Parent waits on that child before answering
- **THEN** the wait reports that the question is already in context and the same question is delivered only once

## Verification References

- [Agent app generator tests](../../../api/tests/unit_tests/core/app/apps/agent_app/test_app_generator.py) cover published snapshot selection and rejection of an unavailable or mismatched existing conversation binding.
- [Console Agent API tests](../../../api/tests/unit_tests/controllers/console/agent/test_api_access.py) cover Preview over SSE, conversation ownership checks, and deployment gating. Published Web App and Service API happy paths are executable examples in [Lifecycle](../agent-v2-lifecycle/spec.md) and [Access](../agent-v2-access/spec.md).
