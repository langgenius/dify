# Agent Call delegation

## Purpose

An Agent App or a Workflow Agent can delegate an assignment to a published Dify Agent, a temporary child or an External Agent. A Call records one assignment, including its exchanges and outcome. A continuation creates another Call in the same child context. This specification covers that relationship. [Agent authoring](../agent-v2-authoring/spec.md) covers node editing, [Agent conversation runtime](../agent-v2-conversation-runtime/spec.md) covers conversation presentation and [Agent trace collection](../tracing-agent-collection/spec.md) covers export.

## Requirements

### Requirement: Choose usable targets without exposing private configuration

Composer SHALL offer usable targets in the current workspace, excluding the calling Agent. Dify Agents require a callable publication and External Agents require an enabled saved connection. Target use, configuration editing and permission to connect an External Agent SHALL be assessed separately.

#### Scenario: Select the published release while a newer draft exists

- **GIVEN** a workspace contains the calling Agent, an unpublished Agent, a callable Agent with unpublished edits and a disabled External Agent
- **WHEN** the editor opens the target picker with permission to use all four Agents
- **THEN** only the callable Agent is offered and its Card describes the published release

#### Scenario: EE - Use a target without management rights

- **GIVEN** the editor can use a connected External Agent but cannot edit it or connect other Agents
- **WHEN** the editor inspects the target
- **THEN** the Card shows its public capabilities without credentials, connection secrets or edit controls
- **AND** the picker offers no action to connect another Agent

#### Scenario: Resolve saved targets outside a filtered page

- **GIVEN** a saved target is absent from the current search results
- **WHEN** the editor inspects the saved reference and the lookup temporarily fails
- **THEN** the reference remains configured and the status indicates that the lookup is unavailable
- **AND** a successful retry distinguishes a usable target, confirmed deletion, a disabled target, a missing connection and insufficient access

#### Scenario: Deny a Card after access is lost

- **GIVEN** a configured target no longer grants the current caller access
- **WHEN** the caller opens its saved Card directly
- **THEN** the target’s Card, configuration and credentials are withheld and the saved reference stays intact

### Requirement: Keep prompt references and callable targets distinct

Agent App and Workflow Agent versions SHALL preserve each configured target once by kind and identity, together with the option to create temporary Agents. Composer SHALL keep prompt text independent of the target list. Inserting an eligible Agent mention SHALL also configure that target in the same save.

#### Scenario: Read an older configuration without delegation settings

- **GIVEN** a Workflow Agent version predates Call configuration
- **WHEN** an editor opens the version and changes the node task
- **THEN** the target list starts empty and temporary creation stays disabled
- **AND** the updated task is saved independently of those defaults

#### Scenario: Keep a target after removing its last mention

- **GIVEN** an Agent App editor adds a callable target to a prompt that contains no mentions
- **WHEN** the editor inserts two references to the target and then removes both references
- **THEN** the initial addition leaves the prompt unchanged and the saved target list contains one copy throughout

#### Scenario: Preserve unresolved references after target removal

- **GIVEN** an editor has inserted two references to a previously unconfigured eligible Agent in an Agent App prompt
- **WHEN** the editor removes the automatically added target and reopens the draft
- **THEN** both mentions remain in the saved text and both are marked unresolved

### Requirement: Protect Composer edits across retries and Builder updates

Repeating a confirmed target addition SHALL return the original outcome and the current draft. A stale, unconfirmed change SHALL report a recoverable conflict. Agent Builder SHALL preserve existing mentions and newer Composer delegation settings and reject edits that alter Agent references.

#### Scenario: Recover an addition after explicit removal

- **GIVEN** one editor added an External Agent and lost the response, then another editor removed it and changed the prompt
- **WHEN** the first editor retries the same addition
- **THEN** the original success is returned together with the current draft
- **AND** the target stays removed and the newer prompt remains intact
- **AND** a new addition or full save based on the stale revision reports a conflict without changing the draft

#### Scenario: Apply a Builder edit after Composer changes

- **GIVEN** a Builder draft changes ordinary instructions and the editor subsequently changes callable targets and temporary creation in Composer
- **WHEN** the editor applies the Builder edit
- **THEN** the new instructions coexist with the latest delegation settings and the existing Agent mentions
- **AND** attempts to add, replace or delete Agent mentions in Builder are rejected without changing the saved references

### Requirement: Validate direct references against the configuration being published

Publication SHALL check direct configured targets and unresolved Agent mentions even when the editor skips the checklist. A Workflow SHALL check the selected inline configuration or the linked Agent’s published configuration. The check SHALL stop at direct references. Failed or incomplete checks SHALL leave the active publication unchanged.

#### Scenario: Publish with a valid linked release and invalid draft edits

- **GIVEN** a linked Agent has valid published references and an invalid unpublished edit, and the Workflow’s inline Agent is valid
- **WHEN** the editor checks and publishes the Workflow
- **THEN** the linked draft does not block the publication
- **AND** the check examines the direct references of the selected configurations without following the targets’ own delegations

#### Scenario: Block a direct publication with an unresolved mention

- **GIVEN** a prompt still refers to a target that the editor removed from the callable list
- **WHEN** the editor requests publication of the Agent or the Workflow containing that inline Agent without running a checklist
- **THEN** publication fails with a finding identifying the unresolved reference
- **AND** the previous publication stays active

#### Scenario: EE - Report a defect in a source the editor cannot change

- **GIVEN** a Workflow editor lacks edit access to a linked Agent whose published configuration refers to a disabled target
- **WHEN** the editor checks the Workflow
- **THEN** the finding identifies the affected node and directs the editor to a maintainer without exposing private source instructions
- **AND** an editor authorized to change the source can locate the affected configuration

#### Scenario: Retry an incomplete publication check

- **GIVEN** a previous version is active and a required reference lookup is unavailable
- **WHEN** the editor attempts to publish a new version
- **THEN** publication reports an incomplete check with a retry option and keeps the previous version active
- **AND** a later complete check permits publication when every reference and other validation passes

### Requirement: Authorize admission and dispatch separately

Each new Call SHALL require a live Parent execution, a verified actor and a target allowed by the Parent’s effective configuration at launch. Temporary creation requires explicit permission in that configuration. Dispatch SHALL recheck ownership, current access, the applicable target and selected inputs. A refusal before admission SHALL create no Call. A refusal after admission SHALL preserve its recorded reason.

#### Scenario: A later draft cannot expand a running Parent’s authority

- **GIVEN** a Parent starts without a particular callable target and with temporary creation disabled
- **WHEN** an editor adds the target and enables temporary creation, then the running Parent tries both assignments
- **THEN** each attempt returns a reason without creating a Call or starting a child

#### Scenario: Revoke access before a queued Call starts

- **GIVEN** an App API execution has an accepted Call waiting for capacity
- **WHEN** the App API is disabled, the actor loses access or the target is disabled before dispatch
- **THEN** the accepted Call remains visible as Not executed with the corresponding reason
- **AND** the receiver gets no request

#### Scenario: Reject controls from a sibling execution

- **GIVEN** two independent Parents share a root run and one learns the identifier of the other’s active Call
- **WHEN** the sibling queries the Call, waits for it, supplies input or requests a stop
- **THEN** the sibling receives no history and establishes no wait
- **AND** the Call receives neither additional input nor a stop request

### Requirement: Run a Dify Agent in its own published context

A new Dify Agent Call SHALL select the current authorized publication at dispatch. A continuation SHALL recheck the original publication and retain the original child history under one active owner. The child SHALL use its own model, tools, knowledge, credentials and delegation settings. Further delegation SHALL keep the original actor and root deadline.

#### Scenario: Republish while a fresh Call waits

- **GIVEN** a new Call passed admission when release 7 was active
- **WHEN** release 8 becomes active before first dispatch
- **THEN** dispatch evaluates the actor’s permissions and selected inputs against release 8 and uses release 8 if allowed
- **AND** if release 8 no longer accepts the selected file the Call is marked Not executed and no child starts

#### Scenario: Continue the original release after a separate assignment

- **GIVEN** one child context ran release 7 and an independent assignment ran release 8
- **WHEN** the owning Parent continues the first context while release 7 is still usable
- **THEN** one new Call uses release 7 and the first context’s history without the independent assignment’s messages
- **AND** a competing continuation cannot take the active context
- **AND** loss of access to release 7 prevents later continuation without substitution of release 8

#### Scenario: Delegate again from a published child

- **GIVEN** the Parent has private history and the child has its own tools, knowledge and configured targets
- **WHEN** the Parent delegates a task with one selected upload and the child delegates further
- **THEN** the child receives the task and authorized upload without the Parent’s private history or unrelated files
- **AND** the child uses its published resources and can choose only its own permitted targets within the original actor’s access and deadline

### Requirement: Isolate temporary assignments and recover their history

A temporary child SHALL use its own workspace and history within the Parent’s captured capabilities and the actor’s current access. It SHALL receive only explicit input and authorized materials. It SHALL have no delegation rights or independent Agent asset log. Continuation SHALL require the owning context, current permission and exclusive use of the recovered history. An optional task name SHALL be trimmed, limited to 64 characters and retained for that assignment and its continuations.

#### Scenario: Run a temporary assignment with selected materials

- **GIVEN** a Parent permits temporary creation and has private files and conversation history
- **WHEN** the Parent starts a temporary child with a task and one permitted file
- **THEN** the child can use the task and selected file in a separate workspace without the other files or Parent history
- **AND** the child cannot delegate and its execution appears in the Call chain without a separate Agent asset log

#### Scenario: Recover temporary work after a failed Call

- **GIVEN** a temporary child saved recoverable history before failing and the original actor retains access
- **WHEN** the authorized Parent continues that context after editing its draft
- **THEN** a distinct Call resumes the saved history under the original capabilities
- **AND** the old failure and messages remain readable and another continuation cannot use the context concurrently

#### Scenario: Keep temporary task names separate

- **GIVEN** a Parent starts one temporary assignment with a padded 70-character plain text name and another with a blank name
- **WHEN** the Parent continues each assignment and an authorized reader opens its Call history
- **THEN** the first name is trimmed to the first 64 characters of the unpadded text and inherited only by its own continuation
- **AND** the blank name and names absent from older Calls stay omitted
- **AND** a supplied temporary name does not rename a configured Dify or External Agent

### Requirement: Schedule admitted Calls within workspace capacity

The system SHALL retain eligible Calls in admission order while primary capacity is full. A live owning Call may use one additional slot for its descendants while it holds its own slot. Recovery after an uncertain submission SHALL observe the original execution without launching the assignment again.

#### Scenario: Release capacity to the earliest eligible Call

- **GIVEN** two eligible Calls are waiting for primary capacity and the newer Call is checked first
- **WHEN** an earlier execution finishes and releases one slot
- **THEN** the oldest eligible waiting Call gets the slot once and the newer one stays queued

#### Scenario: Delegate while the owning Call holds the last slot

- **GIVEN** a live Call holds the last primary slot and requests two eligible children with no other slot available
- **WHEN** the first child begins work
- **THEN** the first child can run while the second waits for capacity
- **AND** a finished owner cannot provide capacity for another child

#### Scenario: Recover a lost receipt after a Dify Agent starts

- **GIVEN** a Dify Agent accepted an assignment but the caller lost the acceptance response
- **WHEN** the system resumes observing the Call
- **THEN** the existing execution supplies status and events for the original Call and receives no second start request

### Requirement: Stop only the owned branch and distinguish confirmed outcomes

Stopping a Call SHALL request a stop for that Call and its descendants. Closing a Parent or confirming the end of its Workflow SHALL prevent pending descendants from starting. Execution deadline expiry SHALL end the wait and request a stop for active work. Only a confirmed execution outcome SHALL establish cancellation.

#### Scenario: Stop a branch with a grandchild

- **GIVEN** a Parent has two parallel Calls and the first has a running child and a queued child
- **WHEN** the Parent stops the first Call
- **THEN** the first Call and its running child receive stop requests and the queued child cannot start
- **AND** the second Call remains eligible to execute

#### Scenario: Close one Workflow while a child is waiting

- **GIVEN** two Workflow runs have pending delegations and a child of the first run has passed the dispatch checks
- **WHEN** the first Workflow is confirmed stopped before its child starts
- **THEN** no unstarted child of the stopped Workflow can begin, including the child that passed the checks
- **AND** the other Workflow’s pending delegations remain eligible

#### Scenario: Acknowledge a stop without confirming cancellation

- **GIVEN** an active Call reaches its execution deadline
- **WHEN** the receiver acknowledges the stop request without reporting a final state
- **THEN** the Parent’s wait ends with the deadline reason and the execution remains unconfirmed
- **AND** only subsequent execution evidence can confirm that the receiver cancelled the task

### Requirement: Deliver requests and results to the waiting Parent

A wait SHALL accept actionable requests and results only from the selected Call. Additional input SHALL extend the original exchange. The Parent SHALL share result delivery between explicit waits and model requests, counting a model delivery only after a successful saved response. A late event SHALL preserve history without reopening an ended Parent.

#### Scenario: Answer a clarification on the selected Call

- **GIVEN** a Parent is waiting for a Call while its sibling requests input and the selected Call reports ordinary progress
- **WHEN** the selected Call requests clarification and supplies a partial artifact
- **THEN** the wait returns that request and available artifact without having returned on the sibling request or earlier progress
- **AND** the Parent’s response reaches the active child on the same Call and preserves the original task

#### Scenario: Expire a wait before the execution deadline

- **GIVEN** an active Call has no new request or result
- **WHEN** the Parent’s wait times out before the execution deadline
- **THEN** the wait ends and the Call remains active and available for another wait

#### Scenario: Finish with an undelivered question

- **GIVEN** a child has asked for input that the Parent has yet to receive
- **WHEN** the child finishes before the Parent’s next wait
- **THEN** the next wait returns the final outcome and preserves the earlier question in history
- **AND** if the Parent has already ended the new events remain in history without resuming it or changing its answer

#### Scenario: Retry a result after a failed Parent model request

- **GIVEN** the Parent’s next model request includes an undelivered child result
- **WHEN** that model request fails and the Parent waits explicitly for the same Call
- **THEN** the result is still available for delivery and inspection
- **AND** after confirmed delivery the same result is not offered again as a new result to that model context

#### Scenario: Retain the reply when the declared format fails

- **GIVEN** a Call requires an object as its result
- **WHEN** the child returns ordinary prose
- **THEN** the Parent receives a format failure and can still inspect the original prose and earlier messages

### Requirement: Keep external Agent-to-Agent tasks bound to their original connection

An External Call SHALL select the authorized connection revision at dispatch. Queries, responses to input requests and cancellation SHALL use the recorded task on that revision. A direct message SHALL remain a message. An unresolved submission SHALL retain its identity and SHALL NOT be sent again automatically.

#### Scenario: Change the connection before and after dispatch

- **GIVEN** a new External Call is queued under one connection and a second revision becomes current before dispatch
- **WHEN** the Call starts on the second revision and the connection changes again
- **THEN** queries, supplemental answers and cancellation for the existing task use the second revision and its original task identity
- **AND** a fresh assignment can select the latest authorized revision

#### Scenario: Receive a direct message without a task

- **GIVEN** the External Agent returns a direct message with no task identity
- **WHEN** the Parent reads the result and attempts to continue it as an external task
- **THEN** the message remains readable and the attempt to continue it as a task is refused

#### Scenario: Lose the external acceptance response

- **GIVEN** submission may have reached the External Agent but no task has been identified
- **WHEN** the system tries to recover the Call
- **THEN** the original invocation remains available for observation without another submission
- **AND** the Parent cannot cancel an unidentified remote task or use it to start a continuation

#### Scenario: Answer only the current external question

- **GIVEN** an active task asks a second question after the Parent received its first question
- **WHEN** the Parent tries to answer the first question
- **THEN** the old answer is refused and cannot be applied to the second question
- **AND** a response to the current question goes to that task and retains the original exchange

#### Scenario: Keep a remote authorization request after a stop

- **GIVEN** a verified remote task requires authorization that the Parent cannot supply
- **WHEN** the Parent receives the safe reason and any confirmed action it can take
- **THEN** local waiting ends and cancellation of the original task is attempted
- **AND** the authorization request remains in history and the remote outcome stays unconfirmed until the provider reports it

### Requirement: Continue only the latest verified external task

Explicit continuation SHALL require the latest task with a confirmed remote outcome in the same delegation chain and period of authorization, the original actor and owning scope, and the same connection revision. Local closure alone SHALL NOT authorize reuse of a remote context.

#### Scenario: Continue a finished external context once

- **GIVEN** the provider confirms completion of an identified task and the actor still owns the original context
- **WHEN** the Parent explicitly continues the assignment
- **THEN** a distinct Call uses the same remote context and the previous Call stays readable
- **AND** another actor, an unrelated Parent or a changed connection revision cannot reuse that context
- **AND** once the follow-up finishes the earlier task is no longer eligible as the latest task

#### Scenario: Reject continuation after a local stop

- **GIVEN** the Parent stopped waiting but the provider has yet to confirm a final state for its task
- **WHEN** the Parent requests continuation
- **THEN** the request is denied without sending a new task and the original remote state stays available

### Requirement: Authorize materials for the exact receiving execution

The system SHALL check the sending execution’s file access and the recipient’s input constraints at admission, dispatch and supplementation. External delivery requires authorization for that recipient. A delivered output SHALL remain associated with its original Call across repeated delivery and retirement of the child’s workspace.

#### Scenario: Refuse material from another execution in the same workspace

- **GIVEN** one execution holds a protected file and an unrelated Parent knows its reference
- **WHEN** the Parent selects the file for a new Call or submits it as additional input
- **THEN** the transfer is denied and the child receives no file

#### Scenario: Reject an unapproved external file transfer

- **GIVEN** the Parent can read an upload but has no authorization to disclose it to the External Agent
- **WHEN** the Parent requests a new External Call with that file
- **THEN** the Call is refused before the receiver obtains the file or starts the task

#### Scenario: Retain delivered output after retirement

- **GIVEN** a child borrowed an input file and delivered a file of its own to the Parent
- **WHEN** delivery is repeated and the child’s workspace is retired
- **THEN** the authorized Parent can still retrieve the output once under the original Call association
- **AND** the child can no longer read the borrowed input through an earlier link

### Requirement: Limit navigation to authorized executions and delivered files

Workflow log navigation SHALL identify only recorded Agent executions with direct Calls in the selected run. Parent history SHALL contain its own sanitized exchanges. Child execution history, full Workflow details and attached files SHALL require separate current access. A download SHALL verify the exact association among execution, Call and file before returning bytes.

#### Scenario: Discover only the Workflow attempts with direct Calls

- **GIVEN** a retained Workflow run contains two attempts of one Agent node and only the second made a direct Call
- **WHEN** an authorized reader lists the run’s Agent Calls
- **THEN** the discovery result contains the second attempt’s execution identity and display label and opens its exchanges
- **AND** a different run without direct Calls returns an empty list

#### Scenario: EE - Read a handoff without entering a child execution

- **GIVEN** a reader can see the Workflow log and lacks access to full Workflow details and to the called Dify Agent’s logs
- **WHEN** the reader opens a recorded Agent node’s direct Call and follows the child link
- **THEN** the original handoff remains readable and the child’s history and nested Calls are inaccessible
- **AND** the handoff grants no access to full Workflow details

#### Scenario: Download only the file delivered on the selected Call

- **GIVEN** an authorized reader has an reference to an available file from a Workflow Call log
- **WHEN** the reader follows the returned address and then tries the same file under an unrelated Call
- **THEN** the original address returns the delivered attachment and the unrelated Call returns no bytes
- **AND** loss of log or file access before a later download prevents that download even through the previously issued address

### Requirement: Inherit the root trace policy and authorize trace details

Delegated traces SHALL follow the root execution’s initial tracing, content capture and destination settings and its verified ancestry. A provider link SHALL require a collected span for the exact Call and current access to both root and target. External internal trace details SHALL require the matching invocation and current target log access. Trace export failure SHALL preserve Call outcomes.

#### Scenario: Keep the root policy across nested delegation

- **GIVEN** a root execution starts with tracing enabled for a destination and content capture off
- **WHEN** the root’s settings change and a child with content capture enabled delegates again
- **THEN** the nested spans remain under their actual callers at the original destination with content capture off
- **AND** the next root execution evaluates its own settings

#### Scenario: Omit a provider link for an unrelated span

- **GIVEN** a Call completes and another Call on the same trace has a collected provider location
- **WHEN** the reader inspects the first Call
- **THEN** the other span supplies no link for the first Call
- **AND** a link is available only with the first Call’s own collected location and access to both logs
- **AND** an export failure leaves the recorded outcome and business handoff intact

#### Scenario: EE - Revoke external trace access while retaining the handoff

- **GIVEN** a reader can see a Parent’s handoff and the matching External Agent’s trace while the root has content capture off
- **WHEN** the reader requests Raw Data and subsequently loses access to the External Agent’s logs
- **THEN** Raw Data is withheld under the original capture policy
- **AND** the reader loses access to that invocation’s trace but retains the authorized Parent handoff

### Requirement: Count usage by actual execution

Parent and child views SHALL share a single usage result for each execution. Dify Agent and temporary Calls SHALL retain their measured usage. External Calls SHALL count only verified usage reported for the invocation, preserving the difference between zero and missing usage. Step traces SHALL NOT add to usage or charges.

#### Scenario: Keep the first verified usage report

- **GIVEN** the same External Agent invocation returns a verified zero-token report and later replies include step token counts
- **WHEN** the Parent supplements the Call and readers reopen both log views
- **THEN** the execution contributes its first verified report once and the step counts do not increase metered usage
- **AND** a separate invocation without a verified usage report shows unknown usage

#### Scenario: Keep a child’s usage consistent in both logs

- **GIVEN** a Dify Agent Call has received a usage report for its execution
- **WHEN** that execution reports usage again and a different execution reports a value for the same Call
- **THEN** the original usage is counted once in the Parent and child views and the unrelated report is ignored
