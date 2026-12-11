# Knowledge Sources

## Purpose

Define how workspace members connect external data sources to an Agent Knowledge Base — websites, online document workspaces, online drives and code repositories — choose what to bring in, keep it synchronised, and manage the source afterwards. It guarantees that a member can see where knowledge comes from, how fresh it is and whether the last sync succeeded, and that a sync never silently discards the published content when it fails. It does not cover files uploaded by hand, the document list or re-indexing ([knowledge-documents](../knowledge-documents/spec.md)), the single-document view ([knowledge-document-detail](../knowledge-document-detail/spec.md)), choosing the first source while creating a knowledge base ([knowledge-spaces](../knowledge-spaces/spec.md)), model setup ([knowledge-space-settings](../knowledge-space-settings/spec.md)), or resolving conflicting passages ([knowledge-tidy](../knowledge-tidy/spec.md)).

## Requirements

### Requirement: List sources with type, provider, status, sync policy and last sync

The system SHALL list a knowledge base's sources on the Sources page, showing for each source its name, source type, provider name when known, status, sync policy and last sync time. A crawl preview that has not been added as a source SHALL NOT appear in the list. While a source is syncing, the list SHALL show its progress and SHALL refresh without a reload.

#### Scenario: No sources yet

- **WHEN** a member opens the Sources page of a knowledge base without sources
- **THEN** it shows "No sources connected yet" with shortcuts to the available source types and an Add source action

#### Scenario: Sources cannot be loaded

- **WHEN** the source list fails to load
- **THEN** the page shows "Sources couldn't load" with "We couldn't load sources. Try again." and a retry action

#### Scenario: Abandoned preview

- **GIVEN** a member started a website crawl preview and left without adding the source
- **WHEN** anyone opens the Sources page
- **THEN** no entry for that preview is listed

#### Scenario: What the page and each row show

- **WHEN** a member opens the Sources page of a knowledge base with sources
- **THEN** the page is described as "Where knowledge comes from, how fresh it is, and whether the last sync succeeded.", each source type reads Website crawl, Connected app, Online drive or Upload, and each status reads Active, Initializing, Syncing, Disabled or Error

#### Scenario: Source is syncing

- **WHEN** a source is syncing
- **THEN** the list shows its progress as completed over total pages and refreshes about every 3 seconds without a reload

### Requirement: Filter, search and sort sources

The system SHALL let members filter the source list by status, search it by text, and sort it by name ascending or descending, and SHALL keep these choices in the page address. The newest source SHALL be listed first until the member sorts by name.

#### Scenario: Search matches a source that is not loaded yet

- **GIVEN** a knowledge base with more sources than one page holds
- **WHEN** a member searches for a source that is on a later page
- **THEN** further pages are loaded automatically (up to 5) before the list may say "No sources match this search."; beyond that the member is offered "Load more" instead of an empty result

#### Scenario: Default order

- **WHEN** a member opens the Sources page without choosing a sort
- **THEN** the newest source is listed first, and the order changes only when the member sorts by name

### Requirement: Restrict source changes to members with document-write permission

The system SHALL allow adding, syncing, retrying, editing, enabling, disabling and removing sources only for members who hold the knowledge base's document-write permission. Members with read access SHALL see the source list and SHALL be able to open a source's external location, and SHALL NOT be offered any changing action.

#### Scenario: Read-only member views sources

- **GIVEN** a member with read access and no document-write permission
- **WHEN** the member opens the Sources page
- **THEN** sources are listed, "Open source" is available for sources with a web or Amazon S3 location, and Add source, Sync now, Edit, Disable/Enable and Remove source are not offered

#### Scenario: Read-only member opens the add-source address directly

- **WHEN** a member without document-write permission navigates straight to the add-source page
- **THEN** the member is redirected away and no source can be created

#### Scenario: Empty state without permission

- **WHEN** a read-only member sees the empty Sources page
- **THEN** the source-type shortcuts are shown but cannot be activated

### Requirement: Offer source types through installed providers only

The system SHALL offer three source types — Website crawl, Online documents and Online drive — and within each type only providers whose data source integration is installed in the workspace. When no integration for the chosen type is installed, the system SHALL prompt the member to install one instead of offering a connection. A provider SHALL be matched by its identity, not by a similar-looking display name.

#### Scenario: No integration installed

- **WHEN** a member chooses a source type for which the workspace has no installed integration
- **THEN** the page prompts for installing a provider and the final "Add source" action is unavailable

#### Scenario: Requested provider is not installed

- **GIVEN** a link that asks for a specific website provider that is not installed
- **WHEN** the member opens it
- **THEN** an installed provider of the same type is selected instead, provider-specific fields from the requested provider are cleared, and the uninstalled provider is not shown

#### Scenario: Provider catalog unavailable

- **WHEN** the list of providers cannot be loaded
- **THEN** the page shows "Providers couldn't load" with Retry and offers no connection

#### Scenario: Recognised providers

- **WHEN** the matching integrations are installed in the workspace
- **THEN** the recognised providers are Firecrawl, Jina Reader and WaterCrawl for websites; Notion, Google Docs and Confluence for online documents; Google Drive, OneDrive and Amazon S3 for online drives; and GitHub repositories through the GitHub integration

### Requirement: Require a working provider connection before configuring a source

The system SHALL require a provider connection that is active before showing a source's configuration. When the workspace already has a default credential for the provider, the connection SHALL be established automatically; when it has none, the system SHALL tell the member that the provider is not configured and direct them to Data Sources to add a credential. A failed connection attempt SHALL be reported once, next to the connect action, with a plain-language reason.

#### Scenario: No credential configured

- **GIVEN** a workspace without a credential for the chosen provider
- **WHEN** a member selects that provider
- **THEN** "<provider> is not configured" is shown with guidance to configure credentials in Data Sources, and crawl or selection fields stay hidden

#### Scenario: Credential was deleted after connecting

- **GIVEN** a connection that was active but whose credential has since been removed
- **WHEN** a member selects the provider
- **THEN** the provider is treated as not configured rather than reusing the stale connection

#### Scenario: Connection refresh fails

- **WHEN** refreshing a connection that needs attention is rejected
- **THEN** the reason is shown once beside the retry action and the member can try again

#### Scenario: Connection needs attention

- **WHEN** a member selects a provider whose connection is in an error, expired or revoked state
- **THEN** the connection is shown as needing attention with a way to refresh or replace it

#### Scenario: Connection attempt fails

- **WHEN** a connection attempt fails
- **THEN** the failure is reported once next to the connect action, secret inputs are cleared, and non-secret inputs are kept

### Requirement: Preview a website crawl before adding it

For a website source the system SHALL validate the root URL, run a crawl preview with the provider's crawl options, show its progress, and present the discovered pages for selection before anything is added to the knowledge base. The member SHALL be able to stop a running crawl and keep the pages found so far, to re-crawl after changing the URL or options, and to retry a failed crawl. A preview that is abandoned or cancelled SHALL leave no source behind.

#### Scenario: Root URL carries credentials

- **WHEN** a member enters a root URL of the form `https://user:password@docs.example.com`
- **THEN** the URL is rejected and no crawl starts

#### Scenario: Crawl finds no pages

- **WHEN** a crawl completes without any indexable page
- **THEN** "No pages found at <host>" is shown with advice to try a different URL or expand the crawl options, and an "Adjust & re-crawl" action

#### Scenario: Site refuses the crawler

- **WHEN** the site answers the crawl with 403
- **THEN** "Couldn't crawl <host>" is shown with "The site returned 403 — it may block crawlers or require authentication. Check the URL, adjust crawl options, or try another provider." and a "Retry crawl" action

#### Scenario: Member stops the crawl

- **WHEN** the member presses Stop during a crawl
- **THEN** one stop request is sent, the crawl ends as "Crawl stopped", and the pages already discovered remain selectable

#### Scenario: Member cancels the setup

- **GIVEN** a crawl preview is running or finished
- **WHEN** the member cancels adding the source
- **THEN** the running crawl is cancelled, the provisional source is deleted, and nothing appears on the Sources page

#### Scenario: Valid root URL

- **WHEN** a member enters a root URL
- **THEN** it is accepted only when it is an http or https address of at most 2,048 characters without embedded credentials

#### Scenario: Crawl is running

- **WHEN** a crawl preview runs with the provider's crawl options, such as including sub-pages and the maximum number of pages
- **THEN** progress is shown as the number of pages found

#### Scenario: URL or options changed after a preview

- **WHEN** the member changes the root URL or the crawl options after a preview
- **THEN** that preview is invalidated

### Requirement: Select the pages, documents, files or folders to bring in

The system SHALL require the member to select at least one item before a source can be added, and SHALL accept at most 200 selected items per source. For online documents and drives the member SHALL browse the provider's workspaces, folders and files and select among them; selecting a folder SHALL select the files beneath it. For GitHub the member SHALL browse repositories and folders as a tree.

#### Scenario: Nothing selected

- **WHEN** no page, document or file is selected
- **THEN** the Add action is unavailable and, for a website, "Select at least one crawled page before adding the source." is shown

#### Scenario: Folder larger than the limit

- **GIVEN** an online drive folder containing more than 200 files
- **WHEN** the member selects the folder
- **THEN** the selection is rejected as a whole, nothing from the folder is selected, and the 200-item limit is explained

#### Scenario: Preview changes after selection

- **GIVEN** pages were selected from a crawl preview
- **WHEN** the member changes the crawl options without re-crawling
- **THEN** the earlier selection is locked and cannot be submitted, while re-crawl and cancel remain available

#### Scenario: Website pages that cannot be selected

- **WHEN** a crawl preview lists its pages
- **THEN** only successfully crawled pages on the root URL's domain are selectable, and the other pages are marked "Skipped (off-domain)" or "Skipped (failed)"

#### Scenario: Select all above the limit

- **WHEN** the member chooses "Select all" where more than 200 items are available
- **THEN** only up to the 200-item limit is selected

### Requirement: Choose a sync policy

The system SHALL let the member choose, when adding or editing a source, how it stays fresh: manually only, at a preset interval, or at a custom interval within a fixed range. For a scheduled policy the system SHALL state that the first sync runs right after creation and then at the chosen interval. The chosen policy SHALL be shown in the source list.

#### Scenario: Custom interval above the maximum

- **WHEN** a member enters 45 days as a custom interval
- **THEN** the value is limited to 30 days

#### Scenario: Manual only

- **WHEN** a member chooses "Manual only"
- **THEN** no schedule text is shown, and the source syncs only when a member chooses "Sync now"

#### Scenario: Custom edit is cancelled

- **WHEN** a member opens the custom interval editor, changes the value and cancels
- **THEN** the previously chosen policy is unchanged

#### Scenario: Policy options and default

- **WHEN** a member opens the sync policy of a new source
- **THEN** the options are "Manual only", every 6 hours, 12 hours, 24 hours, 3 days or 7 days, or a custom interval, and every 24 hours is selected by default

#### Scenario: Custom interval range

- **WHEN** a member enters a custom interval
- **THEN** it is entered in hours or days and accepted only between 1 hour and 30 days; a value outside that range is not accepted

### Requirement: Add a source and import in the background

When a member adds a source, the system SHALL first verify that the knowledge base's models are ready for ingestion (see [knowledge-space-settings](../knowledge-space-settings/spec.md)), then accept the source with its name, selection and sync policy in one step and return the member to the Sources page without waiting for documents to be processed. Submitting the same add twice, including after a lost response, SHALL create one source.

#### Scenario: Models are not configured when adding a source

- **WHEN** a member submits a new source in a knowledge base whose models are not ready
- **THEN** the model setup prompt is shown and no source is added

#### Scenario: Response to the add is lost

- **GIVEN** the add request was accepted but its response never reached the browser
- **WHEN** the member submits again
- **THEN** the already accepted import is recognised and no duplicate source or import is created

#### Scenario: Import is rejected

- **WHEN** the add request is rejected by the server
- **THEN** the reason is shown once next to the submit action in plain language and the member stays on the form with the selection intact

#### Scenario: First source of a new knowledge base does not appear in time

- **GIVEN** a knowledge base created together with an initial source
- **WHEN** the source has not appeared or finished initializing after 10 minutes
- **THEN** automatic waiting stops and a "Refresh sources" action is offered

#### Scenario: Source is accepted

- **WHEN** a member adds a source with a name of 1 to 200 characters, a selection and a sync policy
- **THEN** the new source is listed as Initializing or Syncing while its first import runs, and each imported item appears as a document on the Documents page with the source's name

### Requirement: Sync on demand and retry failed syncs

The system SHALL let a member with write permission start a sync with "Sync now" unless the source is initializing or already syncing, after verifying that models are ready. A source in Error SHALL offer Retry, which SHALL re-run the failed import or sync rather than start an unrelated one. Sync activity SHALL also be listed among the knowledge base's background tasks (see [knowledge-documents](../knowledge-documents/spec.md)).

#### Scenario: Sync already running

- **WHEN** a source is Syncing
- **THEN** "Sync now" is not offered for it

#### Scenario: Sync request is rejected

- **WHEN** the server rejects a sync request, for example because the source connection is no longer usable
- **THEN** a plain-language reason is shown (for example "The data source connection is missing or no longer usable. Reconnect the data source."), and the list is refreshed

#### Scenario: Failed first import

- **GIVEN** a source whose first import failed
- **WHEN** the member presses Retry
- **THEN** that same import is retried, the source shows as Syncing, and Edit and Disable stay unavailable until the first import has succeeded

#### Scenario: Models are not configured when syncing

- **WHEN** a member chooses "Sync now" in a knowledge base whose models are not ready
- **THEN** the model setup prompt is shown and no sync starts

#### Scenario: Sync is accepted

- **WHEN** a sync request is accepted
- **THEN** the source shows as Syncing with progress, and returns to Active on success or becomes Error on failure

#### Scenario: Page reloaded during a sync

- **WHEN** the member reloads the page while a sync is active
- **THEN** the source is still shown as syncing

### Requirement: Apply a sync to documents without losing published content

A sync SHALL compare each selected item with what was imported before and SHALL apply to the knowledge base only what changed. The previously published revision of a changed document SHALL stay searchable until the new one is published and SHALL remain in place if processing fails. Documents that a member disabled SHALL NOT be refreshed.

#### Scenario: Changed item fails to process

- **WHEN** a changed item cannot be processed during a sync
- **THEN** the document's previously published revision remains searchable, and the failure is reported on the source and in the tasks list

#### Scenario: Disabled document

- **GIVEN** a document from the source that a member disabled
- **WHEN** the source syncs and the item changed at the provider
- **THEN** the document is not refreshed and stays Disabled

#### Scenario: Unchanged item

- **WHEN** a sync finds a selected item whose content is unchanged
- **THEN** the item is left untouched

#### Scenario: Changed item

- **WHEN** a sync finds a selected item whose content changed
- **THEN** the item is rebuilt from the provider's content and published as a new revision of the same document, replacing that document's chunks

#### Scenario: New item in the selection

- **WHEN** a sync finds a new item within the selection
- **THEN** the item becomes a new document

#### Scenario: Item gone from the provider or the selection

- **WHEN** a sync finds that an item no longer exists at the provider, or the item was removed from the source's selection
- **THEN** its document is removed from the knowledge base

### Requirement: Overwrite in-place passage edits only when the source content changed

Because a changed item is rebuilt from the provider's content, any edit made to that document's passages inside the knowledge base (such as adopting another document's statement in [knowledge-tidy](../knowledge-tidy/spec.md)) SHALL be overwritten by the sync, exactly as by a re-index; edits to documents whose source content did not change SHALL survive the sync.

#### Scenario: Page changed at the source

- **GIVEN** a synced web page whose passage was rewritten inside the knowledge base, and whose content has since changed on the website
- **WHEN** the source syncs
- **THEN** the document gets a new revision built from the website's current content and the in-place rewrite is gone

#### Scenario: Page unchanged at the source

- **GIVEN** a synced page whose passage was rewritten inside the knowledge base and whose content on the website is unchanged
- **WHEN** the source syncs
- **THEN** the document keeps its revision, its chunks and the rewrite

### Requirement: Edit a source

The system SHALL let a member with write permission edit a source's name, sync policy, provider parameters and selection once its first import has succeeded. For a website source, a new crawl preview and page selection SHALL be required only after the member changes crawl parameters or asks for a preview. An edit SHALL be refused when the source was changed by someone else since the editor was opened.

#### Scenario: Name or sync policy only

- **WHEN** a member changes only the name or the sync policy of a website source and saves
- **THEN** the change is saved without requiring a new crawl preview or selection

#### Scenario: Crawl parameters changed

- **WHEN** a member changes the root URL or crawl options of a website source
- **THEN** saving is unavailable until a new preview has been run and at least one page selected

#### Scenario: Selection reduced

- **WHEN** a member saves an online-document source with fewer selected items than before
- **THEN** the documents of the deselected items are removed from the knowledge base by the import that follows

#### Scenario: Source changed elsewhere

- **GIVEN** another member changed the source after the editor was opened
- **WHEN** the member saves
- **THEN** the save is refused with an explanation, nothing is overwritten, and the source list refreshes

#### Scenario: Source list refreshes while the editor is open

- **WHEN** the source list refreshes in the background while the editor is open
- **THEN** the editor keeps the values it opened with

### Requirement: Disable and enable a source

The system SHALL let a member with write permission disable a source and enable it again, once its first import has succeeded. A disabled source SHALL show the status Disabled. Disabling a source SHALL NOT disable, remove or otherwise change the status of the documents it already brought in. A sync that was already running when the source was disabled SHALL remain visible until it ends.

#### Scenario: Disable and enable

- **WHEN** a member disables a source and later enables it
- **THEN** its status becomes Disabled and then returns to Active, and its documents keep their own statuses throughout

#### Scenario: Source is still initializing

- **WHEN** a source's first import has not finished
- **THEN** Disable and Edit are not offered for it

### Requirement: Remove a source after confirmation and keep its documents

The system SHALL remove a source only after the member confirms a "Delete?" prompt, and SHALL offer no undo. Removing a source from the Sources page SHALL keep the documents that the source brought in; they remain listed and searchable and are no longer synchronised. Removal SHALL be unavailable while the source is initializing or while its first import is being retried, and SHALL be refused when the source was changed by someone else since it was loaded.

#### Scenario: Member cancels the prompt

- **WHEN** the member opens the remove prompt and cancels
- **THEN** the source stays in the list

#### Scenario: Source with documents is removed

- **GIVEN** a source that imported 20 documents
- **WHEN** a member removes the source and confirms
- **THEN** the source disappears from the Sources page and the 20 documents remain on the Documents page

#### Scenario: Removal fails

- **WHEN** the removal request is rejected
- **THEN** a reason is shown, the prompt stays open, and the source is still listed after the list refreshes

### Requirement: Explain source failures without exposing provider internals

The system SHALL describe every source, connection, crawl and import failure in plain language chosen from the failure's code, and SHALL NOT show raw provider messages or credentials. When a failure requires fixing the source, the tasks list SHALL link to the Sources page ("Open source").

#### Scenario: Credential expired

- **WHEN** a sync fails because the provider credential expired
- **THEN** the explanation reads "The data source credentials are invalid or have expired. Reauthorize the data source or update its credentials."

#### Scenario: Partial import

- **WHEN** some items of an import fail while others succeed
- **THEN** the successful items become documents, and the failure reads "Some documents could not be imported from the data source. Check the failed items in the document list, then retry."

#### Scenario: Unknown failure code

- **WHEN** a failure carries a code the product does not recognise
- **THEN** a generic explanation for its category is shown instead of the raw code or message

#### Scenario: Failure kinds are told apart

- **WHEN** source, connection, crawl or import failures are explained
- **THEN** the explanations distinguish at least an invalid or expired credential, a missing connection, an incomplete configuration, an unreachable or slow provider, a provider rejection, a page that no longer exists, a crawl that found more pages than the limit, a document without content, a document over the size limit, and a partial import
