# Knowledge Upgrade

## Purpose

Define how a member upgrades a Classic Knowledge Base into a new Agent Knowledge Base that carries over its documents, sources and relevant settings. The upgrade creates a copy: the Classic Knowledge Base stays available and unchanged, apps keep using it until they are reconfigured, and a failed upgrade never leaves the member without the original.

This capability does not cover how the resulting Agent Knowledge Base is used afterwards ([Knowledge Spaces](../knowledge-spaces/spec.md), [Knowledge Space Settings](../knowledge-space-settings/spec.md)), how the copied documents are processed ([Knowledge Documents](../knowledge-documents/spec.md)) or how the copied sources sync ([Knowledge Sources](../knowledge-sources/spec.md)).

## Requirements

### Requirement: Offer the upgrade only where it can run

The actions menu of a Classic Knowledge Base card SHALL offer **Upgrade to Agent Knowledge Base** only to members allowed to edit that knowledge base and only when the knowledge base reports that an upgrade may start. After a failed upgrade the knowledge base SHALL report that an upgrade may start again and that the failed one may be retried. A completed upgrade SHALL NOT prevent upgrading the same Classic Knowledge Base again.

#### Scenario: Agent Knowledge Base is not enabled

- **GIVEN** Agent Knowledge Base is not enabled for the deployment
- **WHEN** a member with edit permission opens the actions menu of a Classic Knowledge Base card
- **THEN** no upgrade action is offered

#### Scenario: External knowledge base

- **GIVEN** a Classic Knowledge Base connected to an external knowledge provider
- **WHEN** a member with edit permission opens its actions menu
- **THEN** no upgrade action is offered, and the upgrade availability reports the provider as unsupported

#### Scenario: Member who cannot edit the knowledge base

- **GIVEN** a member who can only view a Classic Knowledge Base
- **WHEN** the member opens its actions menu
- **THEN** no upgrade action is offered

#### Scenario: An upgrade is already running

- **GIVEN** an upgrade of the knowledge base is queued or running
- **WHEN** any member looks at the Classic card
- **THEN** no upgrade action is offered until that upgrade has ended

#### Scenario: After a failed upgrade

- **GIVEN** the last upgrade of a Classic Knowledge Base failed
- **WHEN** the upgrade availability is read
- **THEN** it reports that an upgrade may start again and that the failed upgrade may be retried

#### Scenario: After a completed upgrade

- **GIVEN** a Classic Knowledge Base that was upgraded successfully
- **WHEN** a member with edit permission starts another upgrade of it
- **THEN** a new upgrade is started

### Requirement: Explain the upgrade and require explicit confirmation

Choosing the upgrade action SHALL open a confirmation that names the knowledge base and explains, before anything is started, what the upgrade carries over, what stays unchanged, how long it takes and what it costs, and that links to the upgrade documentation. Nothing SHALL be started until the member chooses **Start upgrade**; cancelling SHALL change nothing. While the start request is pending the dialog SHALL NOT be closable.

#### Scenario: What the confirmation states

- **WHEN** a member opens the confirmation
- **THEN** it states that documents and relevant settings are carried over to a new Agent Knowledge Base; that both the Classic and the Agent Knowledge Base remain available afterwards; that existing apps continue to use the Classic Knowledge Base until they are reconfigured; that the upgrade takes from a few minutes to a few hours depending on size and that progress is shown on the knowledge base card; and that models process the documents and consume tokens, with a "Model usage and costs" notice

#### Scenario: Member cancels

- **WHEN** the member opens the confirmation and chooses **Cancel**
- **THEN** no upgrade is created and focus returns to the actions menu of the card

#### Scenario: Closing while the start request is pending

- **WHEN** the member tries to close the dialog before the start request has returned
- **THEN** the dialog stays open

#### Scenario: Upgrade availability cannot be checked

- **WHEN** the availability check fails as the dialog opens
- **THEN** the dialog shows the reason, **Start upgrade** stays disabled and no upgrade is created

### Requirement: Choose the models for the new knowledge base

The confirmation SHALL ask for an embedding model, a rerank model and a system reasoning model, all required, and SHALL prefill each with a recommendation: the model the Classic Knowledge Base used when it is still usable, otherwise the workspace default; the reasoning model SHALL always come from the workspace default. A recommendation that is not usable SHALL be left empty so that the member has to choose. **Start upgrade** SHALL stay disabled until all three selections are usable.

#### Scenario: Recommendations are usable

- **GIVEN** the Classic Knowledge Base uses a usable embedding model and the workspace has usable defaults
- **WHEN** the member opens the confirmation
- **THEN** the three fields are prefilled and **Start upgrade** sends those models with the request

#### Scenario: The Classic embedding model was removed

- **GIVEN** the Classic Knowledge Base used an embedding model that is no longer available and the workspace has no usable default
- **WHEN** the member opens the confirmation
- **THEN** the embedding model field is empty with an error and **Start upgrade** is disabled

### Requirement: Validate the chosen models when the upgrade starts

The server SHALL validate the model selections again when the upgrade is started. If any is unavailable, the upgrade SHALL NOT be created, the dialog SHALL stay open with an explanation and SHALL mark each rejected model with its reason. Changing a rejected selection SHALL clear its error.

#### Scenario: A model becomes unavailable between opening and starting

- **GIVEN** the dialog shows three usable selections
- **WHEN** the member chooses **Start upgrade** and the server finds the rerank model unavailable
- **THEN** no upgrade is created, the dialog stays open with "Some selected models are unavailable. Select other models and try again." and the rerank field shows why it was rejected

#### Scenario: A rejected selection is changed

- **GIVEN** the rerank field shows why its selection was rejected
- **WHEN** the member selects another rerank model
- **THEN** the error on the rerank field is cleared

### Requirement: Start exactly one upgrade per request

Starting an upgrade SHALL require the permission to edit the Classic Knowledge Base and SHALL be accepted asynchronously: the request returns as soon as the upgrade is recorded. A start request SHALL carry an idempotency key; repeating a request with the same key for the same knowledge base and the same models SHALL return the same upgrade, and reusing the key for another knowledge base or other models SHALL be refused as a conflict.

#### Scenario: The start request is retried after a network error

- **GIVEN** the first start request reached the server but its response was lost
- **WHEN** the dialog sends the request again with the same models
- **THEN** the same upgrade is returned and only one upgrade exists

#### Scenario: Key reused for a different request

- **GIVEN** an upgrade was started with an idempotency key
- **WHEN** the same key is used to start an upgrade of another knowledge base or with other models
- **THEN** the request is refused as a conflict

#### Scenario: Missing idempotency key

- **WHEN** a start request arrives without an idempotency key of 8 to 255 characters
- **THEN** it is rejected as a bad request and no upgrade is created

#### Scenario: A viewer starts an upgrade through the API

- **WHEN** a member without edit permission on the Classic Knowledge Base sends a start request
- **THEN** the request is refused and no upgrade is created

### Requirement: Allow one active upgrade per knowledge base

At most one upgrade of a knowledge base SHALL be active at a time: a second start with the same models SHALL return the active upgrade, and a second start with different models SHALL be refused as a conflict.

#### Scenario: Second start with the same models

- **GIVEN** an upgrade of the knowledge base is running
- **WHEN** a member starts an upgrade of the same knowledge base with the same models
- **THEN** the running upgrade is returned and no second upgrade is created

#### Scenario: Two members start with different models

- **GIVEN** an upgrade of the knowledge base is running
- **WHEN** another member starts an upgrade of the same knowledge base with different models
- **THEN** the request is refused as a conflict and the running upgrade is unaffected

### Requirement: Refuse an upgrade that cannot be carried out

A start request SHALL be refused, without creating anything, when the deployment or the Classic Knowledge Base does not meet the preconditions of an upgrade.

#### Scenario: Preconditions of a start

- **WHEN** a start request arrives while Agent Knowledge Base is disabled, or for a knowledge base that is external, that contains a document from a source type that cannot be carried over, whose maintainer is no longer an active workspace member, or whose retrieval settings cannot be converted
- **THEN** the start is refused and nothing is created

#### Scenario: Unsupported document source

- **GIVEN** a Classic Knowledge Base containing a document from a source type other than upload, Notion or website crawl
- **WHEN** a member starts the upgrade
- **THEN** the start is refused as a conflict and no Agent Knowledge Base is created

#### Scenario: Maintainer has left the workspace

- **GIVEN** the maintainer of the Classic Knowledge Base is no longer an active workspace member
- **WHEN** a member starts the upgrade
- **THEN** the start is refused as a conflict

### Requirement: Upgrade a frozen copy and leave the Classic Knowledge Base untouched

An upgrade SHALL work from the state of the Classic Knowledge Base at the moment it was started; changes made to the Classic Knowledge Base after that moment SHALL NOT be carried over. The upgrade SHALL NOT modify or disable the Classic Knowledge Base, its documents, or the apps that use it; both knowledge bases SHALL remain available after the upgrade.

#### Scenario: State that is frozen at the start

- **GIVEN** an upgrade has been started
- **WHEN** the name, description, icon, settings, documents, members, tags or app links of the Classic Knowledge Base change
- **THEN** the upgrade continues with the values from the moment it was started

#### Scenario: The Classic Knowledge Base is edited during the upgrade

- **GIVEN** an upgrade is running
- **WHEN** a member adds a document to the Classic Knowledge Base
- **THEN** the new Agent Knowledge Base does not contain that document and the Classic Knowledge Base keeps it

#### Scenario: Apps after a successful upgrade

- **GIVEN** an app that retrieves from the Classic Knowledge Base
- **WHEN** the upgrade succeeds
- **THEN** the app still retrieves from the Classic Knowledge Base and is not linked to the new Agent Knowledge Base

### Requirement: Keep original files available for the upgrade

Original files of uploaded documents SHALL be kept available for the upgrade for a limited period from its start, renewed on retry, even if the Classic documents are deleted in the meantime.

#### Scenario: Classic document deleted during the upgrade

- **GIVEN** an upgrade was started less than 7 days ago, or was retried less than 7 days ago
- **WHEN** an uploaded Classic document is deleted before the upgrade has reached it
- **THEN** its original file is still available to the upgrade

### Requirement: Carry over documents and sources

Every document of the Classic Knowledge Base SHALL be carried over: uploaded files SHALL be submitted to the new knowledge base from their original files and processed there with the selected models, and Notion pages and crawled web pages SHALL be recreated as sources of the new knowledge base. A document that was disabled or archived in the Classic Knowledge Base SHALL be disabled in the new one.

#### Scenario: Notion pages and crawled web pages

- **GIVEN** a Classic Knowledge Base containing Notion pages or crawled web pages
- **WHEN** the upgrade recreates them as sources
- **THEN** they are grouped by their original workspace or site, with at most 200 pages per source

#### Scenario: Disabled document

- **GIVEN** a Classic Knowledge Base with one disabled or archived document
- **WHEN** the upgrade has completed and document states have been applied
- **THEN** the corresponding document in the Agent Knowledge Base is disabled

#### Scenario: Disabled document processing is still running

- **GIVEN** a disabled or archived document is handed over by the upgrade and KnowledgeFS is still processing it
- **WHEN** the document state is reconciled
- **THEN** reconciliation waits for the processing task to terminate before disabling the document, so the upgrade does not itself interrupt processing
- **AND** retrieval and agent-facing file system queries to the new knowledge base remain unavailable until the disabled state is durably restored; a real processing failure remains visible.

#### Scenario: Original file is gone

- **GIVEN** the original file of an uploaded document can no longer be read
- **WHEN** the upgrade reaches that document
- **THEN** the upgrade fails with a reason stating that the source file is unavailable, and the Classic Knowledge Base is unchanged

### Requirement: Report success only after every hand-over

The upgrade SHALL NOT be reported as succeeded until every document and every source has been handed over.

#### Scenario: A hand-over is still outstanding

- **WHEN** at least one document or source has not been handed over yet
- **THEN** the upgrade is not reported as succeeded

### Requirement: Carry over custom metadata

Custom metadata fields and their values SHALL be carried over, with time values converted; built-in Classic metadata fields SHALL NOT be copied.

#### Scenario: Custom and built-in metadata

- **GIVEN** a Classic document with a custom time field and built-in Classic metadata fields
- **WHEN** the upgrade applies metadata to the corresponding document
- **THEN** the custom field is present with its converted time value and the built-in fields are not copied

### Requirement: Carry over identity and retrieval settings

The new Agent Knowledge Base SHALL take the name, description and icon of the Classic Knowledge Base, shortened to the Agent Knowledge Base limits, and SHALL be owned by the Classic Knowledge Base's maintainer (or creator), not by the member who started the upgrade. Its retrieval defaults SHALL be derived from the Classic retrieval settings and the chosen rerank model.

#### Scenario: Long name and description

- **GIVEN** a Classic Knowledge Base whose name is longer than 40 characters and whose description is longer than 2,000 characters
- **WHEN** it is upgraded
- **THEN** the Agent Knowledge Base takes the first 40 characters of the name, the first 2,000 characters of the description and the icon

#### Scenario: Upgrade started by another member

- **GIVEN** a member who is not the maintainer of the Classic Knowledge Base
- **WHEN** that member starts the upgrade
- **THEN** the Agent Knowledge Base is owned by the maintainer (or creator) of the Classic Knowledge Base

#### Scenario: Retrieval defaults

- **WHEN** a Classic Knowledge Base is upgraded
- **THEN** the retrieval defaults are the **Fast** depth, rerank enabled with the chosen rerank model, the Classic Top K (4 when unset, limited to 1–100) and the Classic score threshold setting

### Requirement: Carry over access

Visibility SHALL match the Classic permission setting, and Classic members with access SHALL become viewers. Each external access channel SHALL be on only if the Classic Knowledge Base used it. Knowledge tags SHALL be copied; app links SHALL NOT be copied. Until access has been carried over, the new knowledge base SHALL be visible only to its owner.

#### Scenario: Classic Knowledge Base shared with selected members

- **GIVEN** a Classic Knowledge Base shared with two selected members
- **WHEN** the upgrade succeeds
- **THEN** the Agent Knowledge Base is visible to those two members as viewers and to its owner

#### Scenario: Channels follow Classic usage

- **WHEN** a Classic Knowledge Base is upgraded
- **THEN** API access is on only if the Classic Knowledge Base had API access enabled, and agent access and Workflow access are each on only if the Classic Knowledge Base was linked to at least one app of that kind

#### Scenario: Classic Knowledge Base with API access disabled and no linked apps

- **WHEN** such a knowledge base is upgraded
- **THEN** API access and Workflow access are off in the new Agent Knowledge Base

#### Scenario: Tags and app links

- **GIVEN** a Classic Knowledge Base with knowledge tags and linked apps
- **WHEN** the upgrade succeeds
- **THEN** the Agent Knowledge Base carries the same tags and is linked to no app

#### Scenario: Before access has been carried over

- **GIVEN** an upgrade that has created the Agent Knowledge Base but has not yet carried over access
- **WHEN** a Classic member other than the owner lists Agent Knowledge Bases
- **THEN** the new knowledge base is not visible to that member

### Requirement: Show upgrade progress on the knowledge base card

When an upgrade is started the Knowledge page SHALL switch to the Agent view and show an upgrade card for the knowledge base in place of the new Agent Knowledge Base. While the upgrade is queued or running the card SHALL be marked **Upgrading**, SHALL show live progress and SHALL NOT be openable. Upgrade cards SHALL respect the list's search, creator and tag filters using the Classic name, description, maintainer and tags.

#### Scenario: Card of a running upgrade

- **GIVEN** an upgrade is queued or running
- **WHEN** a member looks at its card
- **THEN** the card shows "<completed>/<total>" documents and sources and "Migrating documents…", refreshes every 2 seconds and cannot be opened

#### Scenario: Upgrade fails while the list is open

- **GIVEN** an upgrade card showing progress
- **WHEN** the upgrade fails
- **THEN** an error message states that the knowledge base "remains a Classic Knowledge Base" and the card is marked **Upgrade failed**

#### Scenario: Filter excludes the upgrading knowledge base

- **GIVEN** an upgrade is running for a knowledge base named "Handbook"
- **WHEN** the member searches the Agent list for a text that "Handbook" and its description do not contain
- **THEN** the upgrade card is not shown

### Requirement: Announce a completed upgrade

When the upgrade succeeds the member SHALL be notified, the card SHALL become a link to the new knowledge base and SHALL be highlighted briefly, and the lists SHALL be refreshed.

#### Scenario: Upgrade completes while the list is open

- **GIVEN** an upgrade card showing progress
- **WHEN** the upgrade succeeds
- **THEN** a success message is shown, the progress is replaced by totals and the card opens the new Agent Knowledge Base

#### Scenario: Notification and highlight

- **WHEN** the upgrade of a knowledge base succeeds
- **THEN** the member is notified with "Upgrade complete — "<name>" is now an Agent Knowledge Base", the card is highlighted for 5 seconds and the lists are refreshed

### Requirement: Restore upgrade cards after leaving the page

Queued, running and failed upgrades SHALL be shown again on the Agent list whenever a member opens it — after a reload, in another browser or for another member — limited to upgrades of Classic Knowledge Bases that member can access. Queued and running upgrades SHALL always be restored, while the number of restored failed upgrades SHALL be bounded.

#### Scenario: Reload during an upgrade

- **GIVEN** a member started an upgrade and reloads the Knowledge page
- **WHEN** the Agent list is shown again
- **THEN** the upgrade card is restored with live progress

#### Scenario: Another member without access to the Classic Knowledge Base

- **GIVEN** an upgrade of a Classic Knowledge Base the member cannot access
- **WHEN** that member opens the Agent list
- **THEN** no upgrade card is shown for it

#### Scenario: More failed upgrades than are restored

- **GIVEN** more than 100 failed upgrades and some queued and running upgrades
- **WHEN** a member opens the Agent list
- **THEN** at most 100 failed upgrades are restored, and every queued and running upgrade is restored

### Requirement: Show one card per upgraded knowledge base

A new Agent Knowledge Base that belongs to a queued, running or failed upgrade SHALL be represented only by its upgrade card, not additionally by a regular card. A completed upgrade SHALL no longer be shown as an upgrade card once the new knowledge base appears in the list.

#### Scenario: Agent Knowledge Base of an active upgrade

- **GIVEN** an upgrade is running and its new Agent Knowledge Base is already readable by the member
- **WHEN** the member opens the Agent list
- **THEN** only the upgrade card is shown for it

#### Scenario: Completed upgrade leaves the upgrade cards

- **GIVEN** an upgrade has succeeded
- **WHEN** the new knowledge base appears in the Agent list
- **THEN** it is shown as a regular card and no longer as an upgrade card

### Requirement: Report upgrades that cannot be loaded

If the upgrades cannot be loaded, the Agent list SHALL show the knowledge bases it has and an inline **Retry**; an otherwise empty list SHALL show an error with **Retry** rather than the first-run state.

#### Scenario: Upgrades cannot be loaded beside existing knowledge bases

- **GIVEN** the member can read at least one Agent Knowledge Base
- **WHEN** loading the upgrades fails
- **THEN** the list shows those knowledge bases and an inline **Retry**

#### Scenario: Upgrades cannot be loaded in an empty workspace

- **GIVEN** the member can read no Agent Knowledge Base
- **WHEN** loading the upgrades fails
- **THEN** the list shows an error with **Retry** instead of "Knowledge ready for your agents"

### Requirement: Show a failed upgrade with its reason

A failed upgrade SHALL leave the Classic Knowledge Base fully usable and SHALL show on its card the failure reason reported by the server, or a default message, together with **Contact Support**. **Retry** SHALL be offered on the card only when the server reports that the upgrade may be retried and no other upgrade of that knowledge base is active, and SHALL require the permission to edit the Classic Knowledge Base.

#### Scenario: Failure without a reported reason

- **WHEN** an upgrade fails and the server reports no reason
- **THEN** the card shows "Upgrade failed. Nothing was changed, and your Classic Knowledge Base is still available." together with **Contact Support**

#### Scenario: Retry is not permitted

- **GIVEN** a failed upgrade and a newer upgrade of the same knowledge base that is running
- **WHEN** a member looks at the failed upgrade card
- **THEN** **Retry** is not offered and **Contact Support** remains

### Requirement: Recover from failure by retrying

A retry SHALL continue the same upgrade from where it stopped: documents and sources already handed over SHALL NOT be submitted again and no second Agent Knowledge Base SHALL be created. A succeeded upgrade SHALL NOT be retryable. Retrying while another upgrade of the same knowledge base is active SHALL be refused as a conflict, and retrying SHALL be refused when Agent Knowledge Base is disabled.

#### Scenario: Retry after a failed document

- **GIVEN** an upgrade that failed after handing over 8 of 10 documents
- **WHEN** a member with edit permission chooses **Retry**
- **THEN** the upgrade is queued again, only the remaining documents are submitted, and the card returns to **Upgrading**

#### Scenario: Retrying a succeeded upgrade through the API

- **WHEN** a retry is requested for an upgrade that already succeeded
- **THEN** the request is refused as a conflict

#### Scenario: Retrying while another upgrade is active

- **GIVEN** a failed upgrade and another upgrade of the same knowledge base that is queued or running
- **WHEN** a retry of the failed upgrade is requested
- **THEN** the request is refused as a conflict

#### Scenario: Retrying while Agent Knowledge Base is disabled

- **GIVEN** Agent Knowledge Base is disabled
- **WHEN** a retry of a failed upgrade is requested
- **THEN** the request is refused

### Requirement: Keep an upgrade running without the member

An upgrade SHALL continue in the background after the member closes the page, and SHALL survive interruption of the workers that run it: an interrupted upgrade SHALL be picked up again automatically and SHALL NOT be reported as failed merely because a worker was lost. Each step of an upgrade SHALL have a time limit. If the new Agent Knowledge Base cannot be provisioned within the retry budget, the upgrade SHALL end as failed and be retryable.

#### Scenario: Worker is lost mid-upgrade

- **GIVEN** an upgrade is running
- **WHEN** the worker executing it is terminated
- **THEN** the upgrade stays in progress and resumes from its last completed step without duplicating documents

#### Scenario: Stalled upgrade is found

- **GIVEN** an upgrade whose worker was lost
- **WHEN** the periodic check for stalled upgrades runs, every 60 seconds
- **THEN** the upgrade is picked up again

#### Scenario: Time limit of a step

- **WHEN** a step of an upgrade is executed
- **THEN** it is given at most 10 minutes

#### Scenario: Provisioning never becomes ready

- **WHEN** the new Agent Knowledge Base is still not provisioned after the retry budget of 360 attempts, 5 seconds apart, is exhausted
- **THEN** the upgrade is marked failed with the reason and can be retried

### Requirement: Finish restoring document states after success

Restoring document availability and metadata after success SHALL keep being attempted until it has been applied to every document, and SHALL NOT overwrite changes a member has since made to those documents in the Agent Knowledge Base.

#### Scenario: Restoring is interrupted

- **GIVEN** an upgrade has succeeded and document states have been applied to only some documents
- **WHEN** an attempt to apply the remaining states fails
- **THEN** applying them is attempted again until every document is covered

#### Scenario: Member edits a document before states are applied

- **GIVEN** an upgrade has succeeded and a member re-enabled a carried-over document in the Agent Knowledge Base
- **WHEN** the remaining document states are applied afterwards
- **THEN** the member's later change is preserved

### Requirement: Restrict upgrade status to members who can access the Classic Knowledge Base

Reading the availability, progress and result of an upgrade SHALL require read access to the Classic Knowledge Base it belongs to. An upgrade SHALL be addressable only through the knowledge base it belongs to: asking for it through another knowledge base SHALL be answered as not found. When Agent Knowledge Base is disabled, starting and retrying SHALL be answered as not found while reading existing upgrades stays possible.

#### Scenario: Upgrade requested through the wrong knowledge base

- **WHEN** a member requests the status of an upgrade using the identifier of a different Classic Knowledge Base
- **THEN** the answer is "not found"

#### Scenario: Member without access lists upgrades

- **GIVEN** upgrades exist for Classic Knowledge Bases the member cannot access
- **WHEN** the member lists recoverable upgrades
- **THEN** those upgrades are not included

## Verification References

- [Coverage gaps](./coverage-gaps.md) lists the scenarios that no test fully verifies; every other scenario is referenced by the test that verifies it (`python scripts/check_openspec_coverage.py --report`).
