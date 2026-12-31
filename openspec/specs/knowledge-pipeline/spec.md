# Knowledge Pipeline

## Purpose

Define how workspace members create and share retrieval-augmented generation (RAG) pipelines, exchange pipeline definitions in the domain-specific language (DSL), test drafts and ingest documents through a published workflow. This capability covers the pipeline editor and the knowledge base it serves.

## Requirements

### Requirement: Create a pipeline knowledge base from scratch or from a template

Members allowed to create knowledge bases SHALL be able to start with a private, empty knowledge base or use a pipeline template. Both paths SHALL bind the new knowledge base to its own pipeline. Creation from a template SHALL apply the DSL import and confirmation rules and use the creator's chosen icon.

#### Scenario: An empty pipeline starts private and unpublished

- **GIVEN** a member can create knowledge bases in the active workspace
- **WHEN** the member creates an empty pipeline knowledge base
- **THEN** the new knowledge base is private to the creator, has a distinct numbered name and a linked pipeline, and has no published workflow

#### Scenario: The public template catalog falls back to English

- **GIVEN** the requested non-English locale has no public templates or workspace templates
- **WHEN** a member opens each catalog
- **THEN** the public catalog falls back to bundled English templates and the workspace catalog remains empty

#### Scenario: A template creates an independent editable copy

- **GIVEN** a workspace already has a knowledge base created from a template
- **WHEN** a member chooses the same template, selects a different icon and completes creation
- **THEN** a separate private knowledge base gets the next numbered name and the selected icon, and its pipeline draft contains the template graph

#### Scenario: An unavailable custom cover cannot be attached

- **GIVEN** a creator selects a cover upload owned by another workspace
- **WHEN** the creator tries to create a knowledge base from a template
- **THEN** creation fails without leaving a new knowledge base or pipeline

#### Scenario: A dataset operator can confirm a template without direct import rights

- **GIVEN** workspace roles grant a dataset operator knowledge base creation but no general editing rights
- **WHEN** the operator starts a template that requires version confirmation and confirms it in the same workspace
- **THEN** the operator gets a private knowledge base and can check its dependencies, while direct pipeline DSL import remains unavailable

#### Scenario: EE - Creation requires the workspace knowledge base grant

- **GIVEN** enterprise permissions deny the member knowledge base creation and management
- **WHEN** the member tries to create an empty or template-based knowledge base
- **THEN** Dify denies creation in both cases and creates no pipeline

### Requirement: Validate pipeline DSL before saving a draft

Dify SHALL accept a pipeline DSL as inline YAML or a link to a UTF-8 document of at most 10 MiB. A successful import SHALL save the pipeline, draft and associated knowledge base together. Invalid source, metadata, workflow, index settings or plugin declarations SHALL cause an import failure without partial changes.

#### Scenario: A direct import creates a draft from the Knowledge Index configuration

- **GIVEN** a workspace editor supplies valid inline DSL with a graph, variables and a high-quality Knowledge Index node
- **WHEN** the editor imports it without a target
- **THEN** Dify creates a draft with the graph and variables but no source viewport, and links a numbered knowledge base with the selected chunk structure, embedding model and retrieval settings

#### Scenario: A linked economy pipeline uses its keyword settings

- **GIVEN** a GitHub file link points to an accessible pipeline DSL with an economy Knowledge Index node
- **WHEN** the editor imports by link
- **THEN** Dify reads the raw file and the new knowledge base uses economy indexing with the specified keyword count

#### Scenario: Empty and oversized sources are refused

- **GIVEN** an editor chooses inline content or a URL
- **WHEN** the selected source is missing, empty or exceeds 10 MiB of UTF-8 content
- **THEN** Dify reports a source failure and creates nothing

#### Scenario: A link must produce readable DSL

- **GIVEN** the chosen link is inaccessible, is blocked by outbound request policy or returns invalid UTF-8
- **WHEN** an editor attempts a linked import
- **THEN** Dify reports the failed download or unreadable content without changing the target draft

#### Scenario: Malformed pipeline documents cannot overwrite an existing draft

- **GIVEN** a target pipeline has a saved draft
- **WHEN** an editor imports malformed YAML, a document without pipeline data, an invalid graph or a workflow missing a valid Knowledge Index node
- **THEN** the import fails with a reason and the prior draft and knowledge base settings remain intact

#### Scenario: Workspace references survive only in their original workspace

- **GIVEN** an exported workflow contains a reference to a knowledge base used for retrieval
- **WHEN** an editor imports the same DSL in the original workspace and in another workspace
- **THEN** the original workspace restores the reference and the other workspace drops it

#### Scenario: An unpublished overwrite preserves existing index choices on direct import

- **GIVEN** a pipeline with an unpublished draft has a configured knowledge base
- **WHEN** an editor directly imports compatible DSL with different chunk, indexing and retrieval choices into that pipeline
- **THEN** the draft reflects the new graph while the existing knowledge base keeps its chunk structure, indexing technique and retrieval settings

#### Scenario: A published overwrite changes only the draft workflow

- **GIVEN** a published pipeline has an active workflow and indexed documents
- **WHEN** an editor directly imports or confirms DSL with the same chunk structure and an edited graph
- **THEN** the updated draft is editable while the active workflow, knowledge base index settings and existing documents remain unchanged

#### Scenario: A published chunk structure cannot be replaced by import

- **GIVEN** a published pipeline uses a different chunk structure from the incoming DSL
- **WHEN** an editor attempts an overwrite directly or by confirming a pending import
- **THEN** Dify refuses the overwrite and keeps the old draft and publication

#### Scenario: EE - Overwrite requires both edit and DSL permissions

- **GIVEN** an editor has access to the target knowledge base but lacks either edit or DSL import and export permission
- **WHEN** the editor imports into its pipeline or confirms a previously authorized overwrite
- **THEN** Dify denies the operation and leaves the draft unchanged

### Requirement: Confirm incompatible versions once in the original workspace

Dify SHALL report the current and imported DSL versions and hold an import for confirmation for ten minutes if its version is newer or from an older major version. Confirmation SHALL use the held document, verify the original account and workspace, and recheck current rights and the target knowledge base. Concurrent confirmations SHALL NOT apply the same import twice.

#### Scenario: Version compatibility determines the import outcome

- **GIVEN** an otherwise valid DSL is ready for import
- **WHEN** the editor imports the current version, omits the version or supplies an earlier minor version from the same major version
- **THEN** a missing or empty version defaults to the current version, the current version completes normally and the earlier minor version completes with warnings

#### Scenario: An invalid version is rejected

- **GIVEN** a document declares a nonzero numeric version or text that cannot be parsed as a version
- **WHEN** the editor imports it
- **THEN** Dify reports invalid version data and saves no draft

#### Scenario: A pending link holds the original document

- **GIVEN** a linked document declares a newer version and the import reports pending with no new knowledge base
- **WHEN** the link's contents change before the initiating member confirms
- **THEN** Dify uses the originally fetched content and creates one knowledge base from it

#### Scenario: Pending status defers full workflow and dependency validation

- **GIVEN** a newer DSL has an invalid workflow or malformed dependency declaration
- **WHEN** the editor confirms the pending import
- **THEN** validation fails and no target is created or changed

#### Scenario: Only the initiator can use an unexpired confirmation

- **GIVEN** a member holds a pending import
- **WHEN** another account or the same account in another workspace attempts confirmation
- **THEN** Dify reports the same unavailable import result as for an unknown or expired identifier and leaves the original pending import usable until expiry

#### Scenario: A pending overwrite cannot follow a changed binding

- **GIVEN** a pending overwrite targets a knowledge base the member can edit
- **WHEN** the member loses access, the pipeline is deleted or the pipeline becomes linked to another knowledge base before confirmation
- **THEN** Dify refuses confirmation and makes no changes to the replacement or original knowledge base

#### Scenario: Confirming an unpublished overwrite applies imported index settings

- **GIVEN** the target is still unpublished and an authorized editor holds a pending overwrite
- **WHEN** the editor confirms valid DSL with revised Knowledge Index settings
- **THEN** the draft and its existing knowledge base adopt the specified chunk structure, indexing technique and retrieval settings

#### Scenario: A definite write failure permits a retry

- **GIVEN** the first confirmation definitively fails before saving any changes
- **WHEN** the initiator retries while the pending import is still valid
- **THEN** the retry can complete and the same import cannot be confirmed again after success

#### Scenario: An overlapping or uncertain confirmation cannot create a duplicate

- **GIVEN** a confirmation is still running or the outcome of its save could not be established
- **WHEN** the initiator immediately submits the same confirmation again
- **THEN** Dify reports confirmation in progress and the second request creates no extra knowledge base

#### Scenario: A failed private access setup can be recovered

- **GIVEN** a template import requires confirmation and private creator access cannot be initialized
- **WHEN** creation is rolled back and the creator retries after access setup is available
- **THEN** the failed knowledge base is absent and the still-valid confirmation creates one private knowledge base

### Requirement: Review imported plugins and export the draft

For ten minutes after a direct or confirmed import with declared dependencies, Dify SHALL report the declared plugins missing from the active workspace. Export SHALL use the draft graph, current DSL version and plugin declarations derived from the workflow. Dify SHALL remove secret values and credential references by default and preserve workspace restrictions on retrieval references even when secrets are requested.

#### Scenario: A dependency check reports only missing plugins

- **GIVEN** a successful direct or confirmed import declares one installed plugin and one missing plugin
- **WHEN** a member checks dependencies and checks again after installing the missing plugin
- **THEN** only the missing plugin appears initially and the second check is empty

#### Scenario: Empty or failed overwrites preserve the previous declaration

- **GIVEN** a recent import declared a missing plugin
- **WHEN** a subsequent import fails or succeeds without declaring any dependencies
- **THEN** the previous missing plugin remains visible until the original declaration expires, after which the check is empty

#### Scenario: The default export redacts private values

- **GIVEN** a draft contains a secret variable, tool credentials and a data source credential, and differs from the published workflow
- **WHEN** an editor exports the pipeline with default options
- **THEN** the DSL carries the draft graph and its dependencies with secret values blank and credential references removed

#### Scenario: Including secrets leaves knowledge base references workspace-bound

- **GIVEN** a draft contains a secret variable and a reference to a knowledge base
- **WHEN** an editor explicitly requests an export with secrets
- **THEN** the secret value is included but importing the document in a different workspace still drops the knowledge base reference

#### Scenario: A plugin without a distributable declaration blocks export

- **GIVEN** a draft uses a plugin that cannot be declared in an exported workflow
- **WHEN** an editor requests an export
- **THEN** Dify reports the plugin problem without presenting the DSL as a complete export

### Requirement: Edit and test a draft independently of publication

A member who can edit the linked knowledge base SHALL be able to save a draft and test it before or after publication. Saving an existing draft SHALL require its current revision. Draft tests SHALL use the draft graph and variables, return run or node results, and leave indexed documents unchanged.

#### Scenario: Knowledge base visibility controls the editor

- **GIVEN** a workspace editor lacks access to another member's private knowledge base
- **WHEN** the editor requests its pipeline draft or attempts to run it
- **THEN** Dify denies access without revealing the draft or starting a run

#### Scenario: Missing draft and missing publication are distinct

- **GIVEN** a newly created pipeline has no workflow
- **WHEN** a member tries to test it, then saves a draft and attempts a published run
- **THEN** the first request reports an uninitialized workflow and the second reports an unpublished workflow

#### Scenario: A stale save cannot undo variable changes

- **GIVEN** two editors open the same draft and one changes only its variables
- **WHEN** the second editor saves using the previous revision
- **THEN** Dify reports an out-of-sync draft and keeps the first editor's variables

#### Scenario: An omitted variable list differs from an empty list

- **GIVEN** a draft defines conversation and pipeline variables
- **WHEN** an editor saves a graph without supplying variables, then saves again with an explicit empty conversation variable list
- **THEN** the first save preserves both lists and the second clears only the conversation variables

#### Scenario: A draft test streams a preview without importing documents

- **GIVEN** the draft has different processing rules from the published pipeline
- **WHEN** the editor tests a source with the draft
- **THEN** the preview streams results using the draft rules and leaves the document list and existing indexing states unchanged even if a step fails

#### Scenario: Node testing and variable inspection update the last run

- **GIVEN** a member has run a draft node once
- **WHEN** the member inspects data source variables for that node and opens its last run
- **THEN** the latest inspection result replaces the previous node result in the last-run view

#### Scenario: Loop and iteration tests follow the draft

- **GIVEN** the published graph and the draft differ inside a loop or iteration
- **WHEN** the member runs the container in the editor with test inputs
- **THEN** the test uses the draft contents and returns results without changing the published graph

### Requirement: Publish a consistent workflow and restore previous versions

Publication SHALL activate a distinct snapshot of the saved draft with its variables and apply the Knowledge Index settings to the bound knowledge base together. Restoring an earlier publication SHALL copy its contents into the draft without switching the active workflow, rerunning ingestion or rolling documents back.

#### Scenario: Publication applies the draft and index settings together

- **GIVEN** a draft uses a valid high-quality index configuration and the knowledge base has a metadata filter
- **WHEN** a member publishes the draft
- **THEN** a distinct version becomes active with the draft graph and variables, the knowledge base adopts the selected index settings and the existing metadata filter survives

#### Scenario: Invalid model settings prevent publication

- **GIVEN** a draft specifies high-quality indexing without an embedding model or names an unavailable reranker
- **WHEN** a member tries to publish
- **THEN** Dify refuses publication and retains the previous active version and knowledge base configuration

#### Scenario: A published high-quality index cannot be downgraded

- **GIVEN** a knowledge base has a published high-quality pipeline
- **WHEN** an editor tries to publish a draft that switches to economy indexing or changes the chunk structure
- **THEN** publication fails and the current version and index choices remain active

#### Scenario: Concurrent edits abort publication

- **GIVEN** a member starts publishing and another member saves a different draft or changes the relevant knowledge base settings before publication finishes
- **WHEN** the original publication attempts to activate
- **THEN** Dify reports a conflict and preserves the newer changes without activating the stale version

#### Scenario: Restoring an older version changes the draft only

- **GIVEN** the current publication has processed documents since an older version was published
- **WHEN** a member restores the older version
- **THEN** the draft takes the older graph and variables, the active version still serves new imports and existing documents and run history are unchanged

#### Scenario: Restoring can recreate a missing draft

- **GIVEN** a pipeline still has its active published workflow but no draft
- **WHEN** a member restores the publication
- **THEN** a draft containing the published workflow becomes editable and the active publication keeps its identity

#### Scenario: Only a publication from this pipeline can be restored

- **GIVEN** a member selects a draft, a deleted version or another pipeline's version
- **WHEN** the member attempts to restore it
- **THEN** Dify rejects the request and leaves the current draft untouched

#### Scenario: Version labels and deletion stay local to history

- **GIVEN** a member labels an older version and the active publication
- **WHEN** the member filters for named versions and attempts to delete each
- **THEN** the named versions appear in the filter, the inactive version can be deleted and the active version cannot

### Requirement: Choose a source before processing its content

The selected draft or published workflow SHALL supply the data source inputs for the first step and remaining shared or source-specific processing inputs for the second. The console SHALL use the requesting member's credential grants for listing, preview and execution.

#### Scenario: Input fields are split by selected source

- **GIVEN** the selected source references two inputs and the workflow defines additional shared inputs and inputs for another source
- **WHEN** the member opens source selection and then processing
- **THEN** the first step requests the referenced inputs and the second requests only unused shared inputs and unused inputs belonging to the selected node

#### Scenario: A published source uses its own parameters

- **GIVEN** the draft and active version have different parameters for the same data source
- **WHEN** a member browses that source from the published workflow
- **THEN** Dify uses the active version's parameters, preserves typed variable values and substitutes each reference inside mixed text

#### Scenario: An authorized online document can be previewed

- **GIVEN** the active workflow has an online document node and the member has access to its selected credential
- **WHEN** the member previews a page from that node
- **THEN** the console returns page content without adding a knowledge document

#### Scenario: An unavailable credential prevents content access

- **GIVEN** a member cannot use a selected online document or drive credential
- **WHEN** the member requests an online document preview or runs a published import with that credential
- **THEN** Dify withholds the content and rejects the unauthorized operation before creating documents

#### Scenario: A drive folder expands to its files

- **GIVEN** a selected drive folder contains nested files over multiple pages and a link back to an ancestor folder
- **WHEN** a member imports that folder
- **THEN** Dify follows the selected credential through the listing, includes the nested files and stops revisiting the ancestor

#### Scenario: A broken continuation stops drive selection

- **GIVEN** a drive reports more files after a nonempty page but repeats or omits the continuation for the next page
- **WHEN** a member imports the folder
- **THEN** Dify reports the listing failure without importing a partial batch

### Requirement: Ingest published results and retry individual documents

Published preview SHALL run the active version without adding or replacing documents. An accepted published import SHALL return a batch and create one document per resolved source item for processing. Reprocessing SHALL target one existing document with one resolved source item. A failed document SHALL be retryable from its recorded source and inputs when the linked pipeline still has a usable publication.

#### Scenario: Published preview ignores replacement intent

- **GIVEN** a completed document exists and the draft differs from the active workflow
- **WHEN** a member previews the published workflow while identifying the original document
- **THEN** the preview uses the active workflow and the original document stays completed with the same content

#### Scenario: A published batch creates a document per item

- **GIVEN** a member has selected multiple valid files and supplied the required inputs
- **WHEN** the member starts a published import
- **THEN** Dify returns the batch, target knowledge base and distinct documents with their indexing states, and successful processing makes each document's chunks available

#### Scenario: Invalid input cannot create a partial batch

- **GIVEN** the selected start node has the wrong source type, a required input is missing or the resolved batch exceeds the creation limit
- **WHEN** the member submits the published run
- **THEN** Dify rejects the run before adding any document

#### Scenario: A rejected file fails independently

- **GIVEN** a published batch contains a file that fails admission during processing and another file that passes
- **WHEN** the batch runs
- **THEN** the rejected document shows an error and processing can continue for the other document

#### Scenario: Replacement needs one eligible source

- **GIVEN** a member intends to replace a completed document
- **WHEN** the member selects no item, multiple items or a local upload belonging to another workspace
- **THEN** Dify rejects the replacement and the original document remains completed

#### Scenario: A valid replacement reuses the existing document

- **GIVEN** a member selects one valid source for a document in the pipeline's knowledge base
- **WHEN** the member starts reprocessing and indexing succeeds
- **THEN** the existing document enters waiting and receives the replacement chunks without creating a second document

#### Scenario: A failed document retries with its recorded inputs

- **GIVEN** processing failed for one document and the pipeline has since been republished with a compatible source
- **WHEN** the member retries the failed document
- **THEN** Dify uses its recorded source and inputs with the current publication and retries indexing the same document independently of the rest of its batch

#### Scenario: A failed document cannot retry through another pipeline

- **GIVEN** a failed document lacks the original execution details or they belong to a different pipeline
- **WHEN** a member retries indexing
- **THEN** Dify rejects the retry without creating a substitute document or running the unrelated pipeline

### Requirement: Inspect runs and stop the caller's tasks

Run history SHALL show tests and published runs of the selected pipeline. A console stop request SHALL apply only to a task owned by the requesting account in that pipeline. Accepting a stop request for a running task SHALL request termination without deleting the document or claiming that indexing succeeded.

#### Scenario: Run details stay within the selected pipeline

- **GIVEN** a workspace has two pipelines with completed runs
- **WHEN** a member opens one pipeline's history and requests details and node results for the other pipeline's run
- **THEN** the list excludes the other run, its details are unavailable and its node result list is empty

#### Scenario: An owner can stop an active draft test

- **GIVEN** a draft preview is running under the member's account
- **WHEN** the member stops that task and the run processes the stop request
- **THEN** the run ends as stopped and existing knowledge documents retain their indexing states

#### Scenario: Stopping an import does not delete its document

- **GIVEN** a published run has already created a document and processing is still active
- **WHEN** its owner submits a stop request
- **THEN** Dify acknowledges the request without deleting the document or reporting it as successfully indexed by the stop action

#### Scenario: A different account cannot stop the task

- **GIVEN** another account owns the requested task or it belongs to a different pipeline
- **WHEN** a member tries to stop it using a known task identifier
- **THEN** Dify reports the task as unavailable and leaves the other run unaffected

### Requirement: Share a published workflow as a workspace template

Where template publication is enabled, Dify SHALL share the active publication under a unique workspace template name. Templates SHALL exclude unpublished edits and redact sensitive values, including when a member reads or downloads a previously saved template.

#### Scenario: A template uses the active workflow

- **GIVEN** an eligible member has published a pipeline and since made unpublished edits
- **WHEN** the member publishes a workspace template
- **THEN** the template contains the active graph and excludes the draft changes, secret variable values and tool or data source credential references

#### Scenario: An older template can be downloaded without exposing credentials

- **GIVEN** a workspace template was saved with literal secret inputs and declared input references
- **WHEN** a member opens its details and downloads its DSL
- **THEN** both representations omit the secrets and retain valid references to declared inputs

#### Scenario: Publication requires an eligible stable snapshot

- **GIVEN** sharing is disabled, no published version exists or the active publication changes while the template is prepared
- **WHEN** a member tries to publish a workspace template
- **THEN** Dify refuses the operation and adds no template to the catalog

#### Scenario: Workspace templates have local names and ownership

- **GIVEN** a workspace already has a named template
- **WHEN** a member tries to publish another with the same name or modify a template owned by another workspace
- **THEN** the duplicate name is rejected and the foreign template is unavailable for updates and deletion

#### Scenario: EE - Template release requires a valid license and release permission

- **GIVEN** enterprise access controls apply to a knowledge base with a published pipeline
- **WHEN** a member attempts to release a template without a valid license or without the knowledge base's pipeline release permission
- **THEN** Dify denies the release and creates no shared template
