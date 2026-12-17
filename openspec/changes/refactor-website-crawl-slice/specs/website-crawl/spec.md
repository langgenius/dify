# Spec Delta

## Purpose

Define how workspace members crawl websites through a configured crawl provider, follow crawl progress, and turn crawled pages into knowledge sources. Cover how crawl jobs stay owned by the workspace that started them and how crawl records are retained. Supported providers are Firecrawl, WaterCrawl, and Jina Reader. Each workspace uses its own provider credential. URLs, job identifiers, and provider accounts in examples are synthetic.

## ADDED Requirements

### Requirement: Admit crawl requests for signed-in workspace members

Starting a crawl and reading crawl progress SHALL require a set-up deployment and a signed-in, initialized account with an active workspace. Any member of that workspace SHALL be admitted regardless of workspace role. The active workspace SHALL scope every credential lookup, ownership check, and stored record for the request.

#### Scenario: Any workspace role may crawl

- **GIVEN** a signed-in member holding the normal workspace role
- **WHEN** the member starts a crawl with a configured provider
- **THEN** the request is admitted and the crawl starts

#### Scenario: Account without an active workspace is rejected before crawling

- **GIVEN** a signed-in account that has no active workspace
- **WHEN** the account starts a crawl or reads crawl progress
- **THEN** the request is rejected by console admission and no provider is contacted

### Requirement: Start a crawl with the workspace's provider credential

The system SHALL start a crawl of the requested URL through the selected provider, using the active workspace's credential for that provider. The request SHALL name a supported provider, a non-empty URL, and a non-empty set of crawl options. When sub-page crawling is off, the crawl SHALL cover only the requested page. When it is on, the crawl SHALL honor the page limit, comma-separated include and exclude path patterns, maximum depth, sitemap use, main-content-only extraction, and an optional prompt, wherever the selected provider supports each option. Options the provider does not support SHALL be ignored.

The response SHALL be either a job handle with its status, or, for a Jina Reader single-page request, the page content immediately with no job. Any other successful provider response without a usable job identifier SHALL be rejected.

#### Scenario: Multi-page crawl returns a job handle

- **GIVEN** the workspace has a Firecrawl credential
- **WHEN** a member crawls `https://docs.example.com` with sub-pages on and a limit of 10
- **THEN** the response contains a job identifier and an active status

#### Scenario: Jina Reader single page returns content immediately

- **GIVEN** the workspace has a Jina Reader credential
- **WHEN** a member crawls one page with sub-pages off
- **THEN** the response contains the page's title, description, URL, and content, and no job identifier
- **AND** no crawl job is recorded for the workspace

#### Scenario: Missing URL or options is rejected

- **WHEN** a member starts a crawl with an empty URL, or with no crawl options
- **THEN** the crawl fails with the message "URL is required" or "Options are required" respectively
- **AND** no provider is contacted

#### Scenario: Unsupported provider is rejected

- **WHEN** a member starts a crawl naming a provider other than Firecrawl, WaterCrawl, or Jina Reader
- **THEN** the request is rejected as invalid input and no provider is contacted

#### Scenario: Provider rejects the crawl

- **GIVEN** the workspace's provider credential is missing or the provider refuses the request
- **WHEN** a member starts a crawl
- **THEN** the crawl fails with a message describing the provider failure
- **AND** no crawl job is recorded for the workspace

### Requirement: Record workspace ownership of started crawl jobs

When a provider returns a job, the system SHALL record durable evidence that the active workspace started that job on that provider instance. A provider instance SHALL be identified by provider and normalized endpoint, so the same job identifier on a different endpoint is a different job. Job identifiers SHALL consist of 1 to 255 letters, digits, hyphens, or underscores. Any other identifier SHALL be rejected as an invalid crawl job ID when a provider returns it or a caller selects it.

#### Scenario: Started job is owned by the starting workspace

- **GIVEN** workspace A started Firecrawl job `job_123`
- **WHEN** a member of workspace A reads the progress of `job_123`
- **THEN** progress is returned without asking the provider to re-prove ownership

#### Scenario: Malformed job identifier is rejected

- **WHEN** a member reads progress for job `bad.id`
- **THEN** the request fails with the message "Invalid crawl job ID" and no provider is contacted

### Requirement: Report crawl progress only for jobs the workspace can claim

The system SHALL report crawl progress only for a job the active workspace can claim. A workspace can claim a job when it holds ownership evidence for that job on the provider instance its credential currently points to. For a Firecrawl or WaterCrawl job with no evidence, a workspace can also claim it when the provider confirms, through that workspace's own credential, that the job exists and matches the requested identifier. The system SHALL then record evidence for the workspace. A Jina Reader job with no evidence SHALL NOT be claimable, because its status lookup is not authenticated per account. Evidence recorded on one endpoint SHALL NOT count on another: if the workspace's credential now points to a different endpoint than the one the job was recorded on, the job SHALL be treated as having no evidence.

Progress SHALL include the job status, its identifier, total and completed page counts, the crawled pages (title, description, source URL, Markdown content), and elapsed time when the provider or the recorded start time supplies it. When a Firecrawl job completes, its crawled pages SHALL be retained so they can be imported later without crawling again.

#### Scenario: Progress of a running job

- **GIVEN** workspace A owns WaterCrawl job `wc_1`, which has finished 3 of 8 pages
- **WHEN** a member of workspace A reads its progress
- **THEN** the response reports an active status, total 8, current 3, and no pages
- **AND** the pages are listed once the provider reports the job completed

#### Scenario: Completed Firecrawl results are retained for import

- **GIVEN** workspace A owns Firecrawl job `fc_1`
- **WHEN** a member reads its progress after the provider reports it completed
- **THEN** the response lists the crawled pages and the elapsed time since the crawl started
- **AND** importing a page from `fc_1` later succeeds without the provider returning the pages again

#### Scenario: Unrecorded Jina Reader job is refused

- **GIVEN** workspace A has no evidence for Jina Reader job `jr_9`
- **WHEN** a member of workspace A reads its progress
- **THEN** the request fails with the message "Crawl job provider instance is not recorded"

#### Scenario: Another workspace cannot read a job it did not start

- **GIVEN** workspace B started Firecrawl job `fc_2` with its own Firecrawl account
- **AND** workspace A's Firecrawl account cannot access `fc_2`
- **WHEN** a member of workspace A reads the progress of `fc_2`
- **THEN** the request fails and no evidence for `fc_2` is recorded for workspace A

#### Scenario: Provider endpoint changed after the job started

- **GIVEN** workspace A started a Firecrawl job and then pointed its Firecrawl credential at a different endpoint
- **WHEN** a member of workspace A reads that job's progress
- **THEN** the record made on the earlier endpoint is not used as evidence
- **AND** the request succeeds only if the account on the new endpoint can access a job with that identifier

### Requirement: Report crawl failures without exposing internal faults

Expected failures SHALL be reported as a crawl failure with a descriptive message: invalid input, unsupported provider, unknown, unclaimable, or malformed jobs, changed endpoints, and provider or network rejections. Unexpected internal faults SHALL be reported as generic server errors without internal exception detail, not as crawl failures.

#### Scenario: Provider outage is a crawl failure

- **GIVEN** the provider times out or answers with an error status
- **WHEN** a member starts a crawl or reads its progress
- **THEN** the response is a crawl failure whose message describes the provider failure

#### Scenario: Internal fault is not reported as a crawl failure

- **GIVEN** an unexpected internal fault occurs while handling a crawl request
- **WHEN** the member's request completes
- **THEN** the response is a generic server error and does not contain the internal exception text

### Requirement: Use crawled pages as knowledge sources only on their recorded provider instance

When a knowledge document is created from crawl results, the selected job SHALL be claimed under the same rules as progress reads. The stored source SHALL record the provider, the provider instance, and the job. Later indexing, re-indexing, extraction, and website re-sync SHALL read pages only through the recorded provider instance, using the workspace's current credential, and SHALL fail if that credential now points to a different endpoint. A stored source with no recorded provider instance SHALL fail closed and ask for the source to be crawled again, except for a Jina Reader single-page source, which has no job. Scraping a single page SHALL be supported for Firecrawl and WaterCrawl sources.

#### Scenario: Document creation pins the provider instance

- **GIVEN** workspace A owns Firecrawl job `fc_1`
- **WHEN** a member creates knowledge documents from pages of `fc_1`
- **THEN** each stored source records Firecrawl, the current Firecrawl instance, and `fc_1`

#### Scenario: Legacy stored source without an instance must be recrawled

- **GIVEN** a website document stored before provider instances were recorded, referencing WaterCrawl job `wc_old`
- **WHEN** the document is re-indexed or re-synced
- **THEN** the operation fails with the message "Crawl job provider instance is not recorded; crawl the source again"

#### Scenario: Re-sync after an endpoint change fails

- **GIVEN** a website document whose source records a WaterCrawl instance the workspace's credential no longer points to
- **WHEN** the document is re-synced
- **THEN** the re-sync fails with the message "Website provider endpoint has changed"

### Requirement: Retain crawl ownership records while they may still be used

Ownership evidence for a started job SHALL remain usable for at least 48 hours after the job starts. Evidence and retained results for a job SHALL be kept for as long as any knowledge document in the workspace references that job on that provider instance. Evidence for a job referenced by a stored source with no recorded instance SHALL be kept. Expired, unreferenced evidence and retained results MAY be removed. Removal SHALL never affect another workspace or another provider instance, and SHALL never fail a crawl request.

#### Scenario: Referenced job keeps its records

- **GIVEN** a Firecrawl job started 5 days ago whose pages back a knowledge document in workspace A
- **WHEN** expired crawl records for workspace A's Firecrawl instance are cleaned up
- **THEN** that job's ownership evidence and retained results are kept

#### Scenario: Cleanup failure does not fail the crawl

- **GIVEN** removing expired crawl records fails
- **WHEN** a member starts a crawl
- **THEN** the crawl still starts and returns its job handle

#### Scenario: Records written before the migration remain valid

- **GIVEN** ownership evidence and retained Firecrawl results recorded before this change was deployed
- **WHEN** a member reads progress or imports pages for that job after deployment
- **THEN** the job is claimed and its retained pages are used as before
