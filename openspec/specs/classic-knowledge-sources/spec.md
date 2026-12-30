# Classic Knowledge Sources

## Purpose

Define how members authorize Notion, preview and reconcile page selections, crawl websites and refresh documents in classic knowledge bases. Agent Knowledge Base connections have a separate [knowledge sources](../knowledge-sources/spec.md) contract.

## Requirements

### Requirement: Authorize and reconnect a Notion integration

Dify SHALL limit starting authorization, listing integrations and changing binding state to workspace owners and administrators with the required credential permissions. For external authorization, the callback SHALL return the provider and the authorization result to the console. Only successful binding in the signed-in member's active workspace SHALL establish the integration.

#### Scenario: An administrator starts external authorization

- **GIVEN** a workspace administrator can manage credentials and Notion uses external authorization
- **WHEN** the administrator connects Notion
- **THEN** Dify returns the provider authorization link and the list of connected integrations remains unchanged

#### Scenario: A regular member cannot manage integrations

- **GIVEN** a signed-in workspace member lacks an owner or administrator role
- **WHEN** the member asks to start authorization, list integrations or disable a binding
- **THEN** Dify denies the management request and leaves the binding unchanged

#### Scenario: An internal integration needs a configured credential

- **GIVEN** the workspace uses an internal Notion integration
- **WHEN** an administrator starts authorization
- **THEN** Dify connects directly when the integration credential is configured and valid, and reports a configuration error if it is absent

#### Scenario: Denied consent returns to the console without a binding

- **GIVEN** the provider returns to Dify without a code
- **WHEN** Dify handles the callback
- **THEN** the console receives the provider's error or an access denial when the provider supplies no error, and no binding is created

#### Scenario: A valid code can be used after a failed binding attempt

- **GIVEN** an earlier attempt supplied an empty code or the provider rejected the exchange
- **WHEN** the member repeats authorization and binds with a fresh valid code
- **THEN** the failed attempt creates no connection and the successful attempt connects the active workspace to the authorized Notion workspace

#### Scenario: Reauthorization restores an existing connection

- **GIVEN** a disabled Notion binding exists and the provider issues the same access token for the same Dify workspace
- **WHEN** a member binds again with a valid authorization code
- **THEN** the same connection becomes enabled with refreshed source information and appears only once in the active integrations list

#### Scenario: A disabled connection cannot be refreshed

- **GIVEN** an administrator has disabled a Notion connection
- **WHEN** a member tries to refresh that connection before it is enabled again
- **THEN** the connection is absent from active integrations, the refresh fails and a second disable request reports that it is already disabled

#### Scenario: Refreshing a connection updates its authorized inventory

- **GIVEN** an enabled Notion connection has gained access to a database
- **WHEN** a member refreshes the binding in its owning workspace
- **THEN** its source information reflects the new database without starting a document import

#### Scenario: EE - Credential permissions apply to integration management

- **GIVEN** an administrator is subject to workspace credential permissions and lacks permission to manage credentials
- **WHEN** the administrator tries to start Notion authorization
- **THEN** Dify denies the request without starting the consent flow

### Requirement: Preview authorized Notion pages and reconcile the selection

The classic import flow SHALL list authorized pages and databases by Notion workspace, using the selected credential. It SHALL mark pages already represented by enabled documents in the target knowledge base. Preview and estimation SHALL leave the selection unapplied. Saving a selection SHALL reconcile it against those enabled documents by page identifier.

#### Scenario: A new import starts without bound pages

- **GIVEN** the credential grants access to nested pages and a database
- **WHEN** a member opens the picker without a target knowledge base
- **THEN** pages and databases are grouped by workspace with their type and parent information and none is marked as already bound

#### Scenario: Binding indicators belong to one knowledge base

- **GIVEN** an authorized page is enabled in the target knowledge base, another is disabled there and a third exists only in a different knowledge base
- **WHEN** a member lists pages for the target
- **THEN** only the page with the enabled document in the target is marked as bound

#### Scenario: An invalid target cannot supply binding information

- **GIVEN** a member chooses an inaccessible knowledge base or one using a different source type
- **WHEN** the member requests the Notion picker for that target
- **THEN** Dify rejects the request without returning page binding information

#### Scenario: Preview and estimate leave documents unchanged

- **GIVEN** a credential grants access to a Notion page and a database
- **WHEN** a member previews their content and estimates indexing for the selection
- **THEN** the member receives the requested content and an estimate, and no document is added or removed

#### Scenario: Unavailable credentials and unknown page types prevent preview

- **GIVEN** a member has selected a Notion item
- **WHEN** the member previews it with an unavailable credential or an unsupported page type
- **THEN** Dify reports the unavailable credential or invalid type and returns no content

#### Scenario: The first import creates documents by page identity

- **GIVEN** a new selection contains two distinct authorized Notion pages with the same title
- **WHEN** the member confirms the import
- **THEN** each page gets its own document linked to its original workspace and page for indexing

#### Scenario: A revised selection retains matching documents and removes omitted pages

- **GIVEN** a knowledge base has enabled documents for two different pages
- **WHEN** the member saves a selection containing the first page and a new page in place of the second
- **THEN** the first document keeps its identity, the new page enters indexing and the omitted document is scheduled for removal

### Requirement: Synchronize Notion documents in place

A knowledge base sync SHALL target enabled, unarchived Notion documents. A single document sync SHALL reject an archived or non-Notion document. An accepted sync SHALL put the document in waiting and check its source before replacing indexed content. A repeated sync SHALL preserve a usable index for unchanged content and resume unfinished work when needed.

#### Scenario: Bulk sync excludes inactive documents

- **GIVEN** a knowledge base contains active, disabled and archived Notion documents
- **WHEN** a member requests synchronization of the whole knowledge base
- **THEN** only the enabled, unarchived Notion documents enter waiting for synchronization

#### Scenario: The selected document must be an editable Notion source

- **GIVEN** a member can access a knowledge base containing an archived Notion document and a website document
- **WHEN** the member requests a Notion sync for either document
- **THEN** Dify rejects the request and preserves the existing indexing state

#### Scenario: An unchanged page keeps its completed index

- **GIVEN** a document was indexed successfully and the page's last edit time has not changed
- **WHEN** a sync completes, including after a repeated request while waiting
- **THEN** the document returns to completed with its existing chunks and no duplicate document

#### Scenario: An unchanged timestamp cannot complete an unfinished index

- **GIVEN** a page still has its original edit time but its document has no completed index
- **WHEN** the page is synchronized
- **THEN** Dify indexes the page before reporting completion

#### Scenario: A changed page replaces the previous chunks

- **GIVEN** the source reports a new edit time and revised text
- **WHEN** synchronization and indexing succeed
- **THEN** the same document contains the new chunks and no longer contains the old text

#### Scenario: A source check failure preserves a previously completed index

- **GIVEN** a document has a completed index and its explicitly selected credential becomes unavailable or the source returns an invalid edit time
- **WHEN** synchronization fails before any indexed content is removed
- **THEN** the document returns to completed with its earlier chunks intact and no replacement content from another credential

#### Scenario: A source check failure without an index leaves an error

- **GIVEN** a waiting document has never completed indexing
- **WHEN** Dify cannot inspect the page with its saved credential
- **THEN** the document enters error and can be synchronized again after access is restored

#### Scenario: An outdated source check cannot complete a replacement document

- **GIVEN** a Notion page check is in progress and the document's source is replaced
- **WHEN** the old check reports an unchanged page
- **THEN** the replacement source and its indexing state remain unchanged by that result

### Requirement: Crawl websites with the active workspace's provider

Signed-in members with an active workspace SHALL be able to start and follow crawls with that workspace's Firecrawl, WaterCrawl or Jina Reader configuration. Dify SHALL require a URL and crawl options, apply the provider's supported options, and return either a job with a status or a single page from Jina Reader. A preview alone SHALL NOT create a knowledge document.

#### Scenario: A workspace member starts a multi-page crawl

- **GIVEN** a regular member's active workspace has WaterCrawl configured
- **WHEN** the member starts a crawl with subpages, a page limit, maximum depth and path filters
- **THEN** the crawl starts with those settings and returns an active job identifier for the workspace

#### Scenario: A single Jina Reader page requires no job

- **GIVEN** Jina Reader is configured and subpage crawling is off
- **WHEN** the member runs the preview
- **THEN** the console selects the returned page with its title, description, URL and content and reports one page without polling a job

#### Scenario: Invalid crawl input is rejected before starting

- **GIVEN** the provider is unsupported, the URL is empty or the crawl options are missing
- **WHEN** a member starts the preview
- **THEN** Dify rejects the invalid input and returns no job

#### Scenario: A provider refusal leaves no job to follow

- **GIVEN** the workspace lacks a usable credential or the provider rejects the crawl
- **WHEN** the member starts a crawl
- **THEN** Dify reports the crawl failure and returns neither a job nor a successful preview

#### Scenario: A malformed job identifier cannot select a crawl

- **GIVEN** a provider returns or a member submits a job identifier containing a period or more than 255 characters
- **WHEN** Dify attempts to start or follow that job
- **THEN** Dify rejects the job identifier and supplies no results

### Requirement: Keep crawl jobs within their provider account and endpoint

Reading progress, estimating indexing and importing a job's results SHALL require evidence that the job belongs to the active workspace on the selected provider's current endpoint. For an unrecorded Firecrawl or WaterCrawl job, Dify SHALL accept confirmation through the workspace's own provider account. A public job lookup alone SHALL NOT grant access.

#### Scenario: A job from another provider account is inaccessible

- **GIVEN** another workspace started a Firecrawl job that the active workspace's provider account cannot access
- **WHEN** a member supplies that job identifier for progress, estimation or import
- **THEN** Dify refuses access and no pages from that job are returned or imported

#### Scenario: An older WaterCrawl job can be verified by its provider

- **GIVEN** a workspace has no local record of a WaterCrawl job
- **WHEN** its configured provider account confirms access to the requested job with a matching identifier
- **THEN** the member can follow the job and use its completed results, while a mismatched identifier fails verification

#### Scenario: An unrecorded Jina Reader job is refused

- **GIVEN** a workspace has no evidence that it started the requested Jina Reader job
- **WHEN** a member tries to read progress by identifier
- **THEN** Dify reports that the provider instance was not recorded and returns no pages

#### Scenario: Changing an endpoint requires new proof for a job lookup

- **GIVEN** a workspace started a job and switched the provider to another endpoint
- **WHEN** a member looks up the old identifier with the new configuration
- **THEN** the earlier endpoint's evidence is insufficient and access requires independent verification on the new endpoint

### Requirement: Show crawl progress, completion and errors

The preview SHALL report progress for running jobs, show selectable pages on success and display an error when a request fails. A retry SHALL start another crawl. A provider cancellation and leaving a preview SHALL be treated as distinct events.

#### Scenario: WaterCrawl progress becomes a selectable result

- **GIVEN** a WaterCrawl job has processed some of the requested pages
- **WHEN** the member follows the job until completion
- **THEN** the preview shows the current and total counts while running, then selects the returned pages with their source URLs and content

#### Scenario: A failed or cancelled Jina Reader job stops polling

- **GIVEN** a Jina Reader subpage crawl is pending, processing, running or active
- **WHEN** the provider reports failed or cancelled
- **THEN** the console ends the running state and displays an error instead of a successful result

#### Scenario: WaterCrawl cancellation and failure appear as errors

- **GIVEN** a WaterCrawl preview is running
- **WHEN** the provider reports cancellation in progress, cancellation complete or failure
- **THEN** Dify reports an error, ends progress polling and shows no completed page list for that attempt

#### Scenario: A successful retry replaces a crawl error

- **GIVEN** a Firecrawl status request failed or the provider reported an error
- **WHEN** the member runs the crawl again and the new job succeeds
- **THEN** the console follows the new job, clears the prior error and selects the new pages

#### Scenario: Leaving a Firecrawl preview discards a late result

- **GIVEN** a member is waiting for Firecrawl progress
- **WHEN** the member leaves the preview before a pending response arrives
- **THEN** the closed preview stops following the job and the late response neither selects pages nor imports documents

### Requirement: Import and resynchronize website documents

Dify SHALL create a document for each selected URL and associate it with its original provider, endpoint and job when applicable. A website sync SHALL read the selected URL afresh through the recorded provider instance. While a sync is already in progress, Dify SHALL reject a competing request for the same document.

#### Scenario: An import uses only selected pages

- **GIVEN** a completed crawl supplies multiple pages and the member deselects one
- **WHEN** the member confirms the import
- **THEN** Dify creates documents for the remaining URLs with their original crawl source and omits the deselected URL

#### Scenario: Completed Firecrawl pages remain available for import

- **GIVEN** a member has viewed the completed Firecrawl results and the provider no longer returns those pages
- **WHEN** the member imports a selected URL from the retained results with the same provider configuration
- **THEN** the imported text comes from that crawl without a fresh read of the website

#### Scenario: Cleanup preserves results that are still in use

- **GIVEN** two knowledge bases in one workspace reference a Firecrawl job older than 48 hours
- **WHEN** one knowledge base is deleted and expired crawl records are cleaned up
- **THEN** the remaining knowledge base can still use the retained pages from that job

#### Scenario: A sync reads the current page only once at a time

- **GIVEN** a website document's page has changed since its Firecrawl import
- **WHEN** a member starts a sync and requests it again while the first is active
- **THEN** the first request puts the same document in waiting for a fresh read, the second reports an ongoing sync and successful indexing replaces the old text

#### Scenario: A saved job cannot silently move to a new endpoint

- **GIVEN** a website document references a job on the workspace's old WaterCrawl endpoint
- **WHEN** the member requests a sync after changing that endpoint
- **THEN** Dify rejects the sync because the endpoint changed and keeps the existing document unchanged

#### Scenario: A legacy job without an endpoint requires a new crawl

- **GIVEN** a saved website document refers to a crawl job without recording its provider instance
- **WHEN** a member requests synchronization
- **THEN** Dify asks for the source to be crawled again and does not reuse the job on the current endpoint

#### Scenario: A failed sync can be retried without creating another document

- **GIVEN** a website document is still waiting when attempts to start indexing are exhausted
- **WHEN** the member checks its state and retries after the failure is resolved
- **THEN** the document shows an error before retry and the accepted retry clears that error and returns the same document to waiting
