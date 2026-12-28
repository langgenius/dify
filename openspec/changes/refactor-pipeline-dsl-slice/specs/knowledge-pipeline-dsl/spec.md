# Spec Delta

## Purpose

Define how workspace editors move knowledge pipelines as DSL documents: importing a pipeline from DSL content
or a link, confirming an import whose DSL version needs confirmation, checking which declared plugins an
imported pipeline still lacks, and exporting a pipeline as a DSL. A knowledge pipeline is the workflow that
feeds one knowledge base, and an import creates or updates both. The current knowledge pipeline DSL version is
`0.1.0`. Names, links, and identifiers in examples are synthetic.

## ADDED Requirements

### Requirement: Admit pipeline DSL operations for workspace editors

Importing, confirming, checking dependencies, and exporting SHALL require a signed-in, initialized account
with an active workspace that scopes the whole request. Without Enterprise RBAC, the account SHALL hold the
owner, admin, or editor role. Access SHALL be decided before the pipeline is looked up.

#### Scenario: Editor imports a pipeline

- **GIVEN** a signed-in member holding the editor role
- **WHEN** the member imports a valid DSL
- **THEN** the request is admitted and the import runs

#### Scenario: Non-editor is rejected

- **GIVEN** a signed-in member holding the normal role
- **WHEN** the member imports, confirms, checks dependencies, or exports
- **THEN** the request is rejected as forbidden and nothing is read or written

#### Scenario: Access failure takes precedence over a missing pipeline

- **GIVEN** a signed-in member holding the normal role
- **WHEN** the member exports a pipeline that does not exist
- **THEN** the request is rejected as forbidden, not as a missing pipeline

#### Scenario: Malformed pipeline identifier

- **WHEN** a permitted editor checks dependencies or exports using a malformed pipeline identifier
- **THEN** the operation reports a missing pipeline with the code `pipeline_not_found` and message "Pipeline not found."

#### Scenario: EE - Import requires the workspace permission to create and manage knowledge bases

- **GIVEN** Enterprise RBAC is enabled and the member lacks the workspace permission to create and manage
  knowledge bases
- **WHEN** the member imports a DSL or confirms an import
- **THEN** the request is rejected as forbidden

#### Scenario: EE - Dependency check and export require permissions on the pipeline's knowledge base

- **GIVEN** Enterprise RBAC is enabled
- **WHEN** a member checks dependencies without read permission on the pipeline's knowledge base, or exports
  without the DSL import and export permission on it
- **THEN** the request is rejected as forbidden

#### Scenario: EE - Missing pipeline is reported as a missing knowledge base

- **GIVEN** Enterprise RBAC is enabled
- **WHEN** a permitted member checks dependencies or exports for a pipeline that does not exist
- **THEN** the request is rejected as not found because no knowledge base belongs to that pipeline

### Requirement: Read a DSL document from inline content or a link

An import SHALL name its source mode, inline content or a link, and SHALL supply that source. A link SHALL be
fetched through the deployment's outbound request protection, following redirects. The document SHALL be UTF-8
text of at most 10 MB. A source failure SHALL be reported as a failed import, and nothing SHALL be written.

#### Scenario: Inline content is imported

- **WHEN** an editor imports in inline mode with a valid DSL as content
- **THEN** the import proceeds with that document

#### Scenario: GitHub blob link is read from the raw file

- **WHEN** an editor imports in link mode with `https://github.com/acme/pipelines/blob/main/faq.yml`
- **THEN** the document is fetched from the raw file address of that file

#### Scenario: Unknown source mode

- **WHEN** an editor imports with a mode other than inline content or link, such as `file`
- **THEN** the request is rejected as invalid input with "Invalid import_mode: file"

#### Scenario: Source mode is not text

- **WHEN** an editor imports with a mode that is a number or null
- **THEN** the request is rejected as unprocessable

#### Scenario: Source is missing for the chosen mode

- **WHEN** an editor imports in link mode without a link, or in inline mode without content
- **THEN** the import fails with "yaml_url is required when import_mode is yaml-url" or "yaml_content is
  required when import_mode is yaml-content" respectively

#### Scenario: Document is too large or empty

- **WHEN** the document exceeds 10 MB, or a link returns empty content
- **THEN** the import fails with "File size exceeds the limit of 10MB" or "Empty content from url"
  respectively

#### Scenario: Link cannot be fetched

- **WHEN** the link is malformed, unreachable, blocked by outbound request protection, answers with an error,
  does not return UTF-8 text, or fails in any other way while it is fetched
- **THEN** the import fails with a message that starts with "Error fetching YAML from URL:"

### Requirement: Accept only a well-formed pipeline DSL document

The document SHALL be YAML whose top level is a mapping and SHALL contain pipeline data. A missing or empty
version SHALL be treated as `0.1.0`; any other version SHALL be text that is a version. A document that breaks
these rules SHALL be reported as a failed import with a message, and nothing SHALL be written.

#### Scenario: Document is not a pipeline DSL

- **WHEN** the content is not valid YAML, is not a mapping, or has no pipeline data
- **THEN** the import fails with a message that starts with "Invalid YAML format:", or with "Missing
  rag_pipeline data in YAML content"

#### Scenario: YAML holds a value the loader cannot build

- **WHEN** the content holds a date that does not exist, such as `2024-13-45`, an integer too long to convert,
  or nesting too deep to build
- **THEN** the import fails with the loader's message, and nothing is written

#### Scenario: Version is a number

- **WHEN** the version is written as the number `0.1` without quotes
- **THEN** the import fails with a message that starts with "Invalid version type, expected str"

#### Scenario: Empty version is the current version

- **WHEN** the version is absent, null, or another empty value such as `""`, `0`, `false` or `[]`
- **THEN** the import treats the document as version `0.1.0`

#### Scenario: Version is not a version

- **WHEN** the version is the text `abc`
- **THEN** the import fails with "Invalid DSL version: abc", and no pipeline or knowledge base identifier is
  returned

#### Scenario: Nested structure is wrong

- **WHEN** a part of the document has the wrong structure, such as a node that is not a mapping
- **THEN** the import fails with a message that names the invalid part

#### Scenario: Name or description is null or not text

- **WHEN** the pipeline data gives `name` or `description` as null, a list or a mapping
- **THEN** the import fails with "Invalid rag_pipeline.name in YAML content: must be text", or the same for
  `description`

#### Scenario: Numeric name or description

- **WHEN** the pipeline data gives `name: 2024`
- **THEN** the pipeline is named "2024"

#### Scenario: Name does not fit

- **WHEN** the pipeline name, or the knowledge base name made from it, is longer than 255 characters
- **THEN** the import fails with "Invalid rag_pipeline.name in YAML content: the pipeline name must be at most
  255 characters", or the same for the knowledge base name, and nothing is written

#### Scenario: Icon fields are stored as written

- **WHEN** the pipeline data gives icon fields of any type
- **THEN** the new knowledge base stores them as given

#### Scenario: Knowledge base references cannot be read

- **WHEN** a knowledge retrieval node's `dataset_ids` is null or a number
- **THEN** the import fails with "Invalid workflow.graph.nodes: dataset_ids of a knowledge retrieval node must
  be a list"

#### Scenario: Unusable knowledge base references are dropped

- **WHEN** a knowledge retrieval node's `dataset_ids` holds an entry that is not text, or one this workspace
  did not export
- **THEN** the import drops that entry and continues

#### Scenario: Workflow holds a value JSON cannot store

- **WHEN** the graph or a conversation variable holds an unquoted date, a set, binary data, or an anchor that
  points back at itself
- **THEN** the import fails with the serializer's message, such as "Object of type date is not JSON
  serializable", and nothing is written

#### Scenario: Empty lists written as an empty mapping or text

- **WHEN** `nodes` or a variable list is written as `{}` or `""`
- **THEN** it is read as having no items

#### Scenario: Environment variable without an identifier

- **WHEN** an environment variable has an empty `id`
- **THEN** the import fails with "environment variable require a unique id"

### Requirement: Decide from the DSL version whether an import needs confirmation

A document newer than the current DSL version, or with an older major version, SHALL be held as a pending
import. A document with an older minor version SHALL be imported as completed with warnings. Any other
document SHALL be imported as completed. The result SHALL report the current and the imported versions.

#### Scenario: Current version completes

- **WHEN** an editor imports a valid DSL with version `0.1.0`
- **THEN** the result is completed and names the pipeline and its knowledge base

#### Scenario: Newer version is held for confirmation

- **WHEN** an editor imports a DSL with version `0.2.0`
- **THEN** the result is pending with an import identifier, and no pipeline or knowledge base is created

#### Scenario: Pending import does not validate the workflow

- **GIVEN** a DSL with version `0.2.0` and no workflow
- **WHEN** an editor imports it
- **THEN** the result is pending, and the missing workflow is reported only when the import is confirmed

### Requirement: Create a pipeline and its draft workflow from a DSL

A completed import without a target SHALL create a pipeline with the document's name and description and a
draft workflow holding its graph and variables. The source canvas viewport SHALL NOT be imported. Knowledge
base references in retrieval nodes SHALL be restored only when exported from the same workspace. An import
SHALL be saved completely or not at all.

#### Scenario: New pipeline is created

- **WHEN** an editor imports a valid DSL whose pipeline is named "FAQ"
- **THEN** a pipeline named "FAQ" with a draft workflow is created, and the result names it

#### Scenario: Knowledge base references from another workspace are dropped

- **GIVEN** a DSL exported from another workspace with a knowledge retrieval node
- **WHEN** an editor imports it
- **THEN** the imported node references no knowledge base

#### Scenario: Workflow data is missing or malformed

- **WHEN** the document has no workflow, or its graph is not a mapping
- **THEN** the import fails with "Missing workflow data for rag pipeline" or "Workflow graph must be a
  mapping" respectively

#### Scenario: Failed import leaves nothing behind

- **WHEN** an editor imports a DSL whose workflow has no Knowledge Index node
- **THEN** the import fails with "DSL is not valid, please check the Knowledge Index node.", and no pipeline,
  workflow, or knowledge base is left behind

### Requirement: Create the pipeline's knowledge base from its Knowledge Index node

An import SHALL create one knowledge base bound to a pipeline that has none, configured from the Knowledge
Index node and owned by the importing account. It SHALL be named after the pipeline, or "Untitled", followed
by the next number not yet used with that name in the workspace, and SHALL take the document's icon. The
creator SHALL be granted creator access where access is managed by policy.

#### Scenario: Knowledge base takes the next number

- **GIVEN** the workspace already has a knowledge base named "FAQ 1"
- **WHEN** an editor imports a valid DSL whose pipeline is named "FAQ"
- **THEN** a knowledge base named "FAQ 2" is created, and the result names it

#### Scenario: High-quality indexing records the embedding model

- **WHEN** the Knowledge Index node uses high-quality indexing with an embedding model
- **THEN** the knowledge base records that model and is bound to the shared collection for it, which is
  created when none exists

#### Scenario: Economy indexing records the keyword number

- **WHEN** the Knowledge Index node uses economy indexing
- **THEN** the knowledge base records the node's keyword number

#### Scenario: Knowledge Index node is invalid

- **WHEN** the Knowledge Index node's configuration is invalid
- **THEN** the import fails with a message describing the invalid configuration

#### Scenario: Granting creator access fails

- **GIVEN** access is managed by policy and the policy service is unavailable
- **WHEN** an editor imports a valid DSL
- **THEN** the import is still reported as completed

### Requirement: Overwrite an existing pipeline from a DSL

An import naming a target pipeline in the active workspace SHALL replace its draft workflow, and its name and
description when the document provides them. An existing knowledge base SHALL keep its chunk structure,
indexing technique, and retrieval settings. A published pipeline SHALL refuse a document with a different
chunk structure.

#### Scenario: Overwrite keeps the existing knowledge base

- **GIVEN** an unpublished pipeline with a knowledge base
- **WHEN** an editor overwrites it with a valid DSL
- **THEN** the draft workflow is replaced, and the result names the same knowledge base

#### Scenario: Overwrite updates the embedding model and summary setting

- **GIVEN** a pipeline with a knowledge base
- **WHEN** an editor overwrites it with a DSL whose Knowledge Index node names another embedding model and a
  summary index setting
- **THEN** the knowledge base records that embedding model and summary index setting

#### Scenario: Target pipeline does not exist

- **WHEN** an editor imports with a target pipeline that is unknown, belongs to another workspace, or is not a
  valid identifier
- **THEN** the import fails with "Pipeline not found"

#### Scenario: Published pipeline keeps its chunk structure

- **GIVEN** a published pipeline whose knowledge base uses one chunk structure
- **WHEN** an editor overwrites it with a DSL that uses a different chunk structure
- **THEN** the import fails with "Chunk structure is not compatible with the published pipeline", and the
  pipeline is unchanged

### Requirement: Hold a pending import for its owner

A pending import SHALL be held for 10 minutes for the account and workspace that started it, with its document
and target pipeline. Only that account, in that workspace, SHALL be able to confirm it. An unknown, expired,
consumed, or foreign import identifier SHALL be reported with one message.

#### Scenario: Import is unknown, expired, or belongs to someone else

- **WHEN** an editor confirms an import identifier that is unknown, older than 10 minutes, or was started by
  another account or in another workspace
- **THEN** the confirmation fails with "Import information expired or does not exist"

#### Scenario: Pending import started before an upgrade

- **GIVEN** a pending import held by the previous version of the system
- **WHEN** the editor confirms it after the upgrade, within 10 minutes of starting it
- **THEN** it is confirmed normally

### Requirement: Confirm a pending import

Confirming SHALL import the held document and report it as completed. Unlike a direct import, a new knowledge
base SHALL take the pipeline's name unchanged, an existing knowledge base's chunk structure, indexing
technique, and retrieval settings SHALL be replaced, and the published chunk structure SHALL NOT be checked.
The pending import SHALL be removed before the save commits: if it cannot be removed, the
confirmation SHALL fail and write nothing.

#### Scenario: Pending import is confirmed

- **GIVEN** an editor holds a pending import
- **WHEN** the editor confirms it within 10 minutes
- **THEN** the result is completed, names the pipeline and its knowledge base, and the pending import can no
  longer be confirmed

#### Scenario: Confirmation replaces the knowledge base settings

- **GIVEN** a pending import that targets a pipeline with a knowledge base
- **WHEN** the editor confirms it
- **THEN** the knowledge base takes the chunk structure, indexing technique, and retrieval settings of the
  Knowledge Index node

#### Scenario: Target pipeline was deleted before confirmation

- **GIVEN** a pending import that targets a pipeline which has since been deleted
- **WHEN** the editor confirms it
- **THEN** a new pipeline and knowledge base are created instead, and the result names them

#### Scenario: Failed confirmation can be retried

- **GIVEN** a pending import whose document has no Knowledge Index node
- **WHEN** the editor confirms it
- **THEN** the confirmation fails with a message, nothing is saved, and the pending import remains until it
  expires

### Requirement: Report the declared plugins an imported pipeline lacks

A saved direct import SHALL remember the plugin dependencies its document declares for 10 minutes. A document
that declares none SHALL leave what is remembered unchanged. The dependency check SHALL return the remembered
ones not installed in the active workspace, or an empty list when nothing is remembered. A failed import and a
confirmed import SHALL NOT change what is remembered.

#### Scenario: Missing plugin is reported

- **GIVEN** an editor imported a DSL that declares a plugin the workspace does not have
- **WHEN** the editor checks the pipeline's dependencies within 10 minutes
- **THEN** the response lists that plugin

#### Scenario: Nothing remembered

- **WHEN** an editor checks dependencies for a pipeline imported more than 10 minutes ago, or for a new
  pipeline created from a DSL that declared none
- **THEN** the response lists no plugins

#### Scenario: Failed overwrite keeps the remembered dependencies

- **GIVEN** dependencies are remembered for a pipeline
- **WHEN** an overwrite of that pipeline with a DSL declaring different dependencies fails
- **THEN** the dependency check still reports against the dependencies remembered before

#### Scenario: Overwrite that declares nothing keeps the remembered dependencies

- **GIVEN** dependencies are remembered for a pipeline
- **WHEN** the pipeline is overwritten with a DSL that declares no dependencies
- **THEN** the dependency check still reports against the dependencies remembered before

#### Scenario: Empty declaration declares nothing

- **WHEN** an editor imports a DSL whose `dependencies` is absent, null, an empty list, or another empty value
  such as `""`, `0`, `false` or `{}`
- **THEN** the import treats the document as declaring no dependencies

#### Scenario: Declared dependency is invalid

- **WHEN** an editor imports a DSL with a dependency entry that is not a valid plugin dependency
- **THEN** the import fails with a message describing the invalid entry, and nothing is written

#### Scenario: Unknown pipeline

- **WHEN** a permitted editor checks dependencies for a pipeline that is not in the active workspace
- **THEN** the request is rejected as a missing pipeline

### Requirement: Export a pipeline as a DSL document

Export SHALL return a YAML document with the current DSL version, the knowledge base's name and icon, the
pipeline's description, the draft workflow, and the plugin dependencies derived from its nodes. A node whose
configuration is invalid, or whose provider is missing or malformed, SHALL be skipped and logged when deriving
dependencies. A graph without nodes SHALL be exported as stored. Earlier exports SHALL remain importable.

#### Scenario: Pipeline is exported

- **WHEN** an editor exports a pipeline that has a knowledge base and a draft workflow
- **THEN** the response is a YAML document describing that pipeline, its draft workflow, and its plugin
  dependencies

#### Scenario: Knowledge base without an icon

- **WHEN** an editor exports a pipeline whose knowledge base has no icon
- **THEN** the document carries the default book emoji icon and its default background

#### Scenario: Pipeline cannot be exported

- **WHEN** an editor exports a pipeline that has no knowledge base, or has no draft workflow
- **THEN** the request is rejected as invalid input with "Missing dataset for rag pipeline" or "Missing draft
  workflow configuration, please check." respectively

#### Scenario: Node with invalid configuration is skipped

- **GIVEN** a draft with one node whose configuration is invalid
- **WHEN** an editor exports the pipeline
- **THEN** the export succeeds and that node contributes no dependency

#### Scenario: Document exported before an upgrade

- **GIVEN** a document exported by the previous version of the system
- **WHEN** an editor imports it into the workspace it came from
- **THEN** the import completes and knowledge retrieval nodes reference the same knowledge bases

### Requirement: Protect secrets and workspace references in exported documents

Unless the caller asks to include secrets, export SHALL blank secret environment variable values and SHALL
remove credential references from tool nodes and agent tools. Knowledge base references SHALL always be
exported in a form only the exporting workspace can restore. Publishing a customized template SHALL export
with secrets.

#### Scenario: Export without secrets

- **GIVEN** a pipeline whose draft has a secret environment variable and a tool node with a credential
- **WHEN** an editor exports it without asking for secrets
- **THEN** the document has an empty value for the secret variable and no credential reference on the tool
  node

#### Scenario: Export with secrets

- **WHEN** an editor exports the same pipeline and asks to include secrets
- **THEN** the document contains the secret value and the credential reference

#### Scenario: Customized template keeps secrets

- **WHEN** an editor publishes a pipeline as a customized template
- **THEN** the stored template document contains the pipeline's secret values and credential references

### Requirement: Create a knowledge base from a DSL

Creating a knowledge base from a DSL SHALL import the given inline content as a direct import without a
target, using the icon the caller chose in place of the document's icon, and SHALL report the same result as
an import. A failed import SHALL leave no pipeline, workflow, or knowledge base behind.

#### Scenario: Knowledge base is created from a template DSL

- **WHEN** a permitted member creates a knowledge base from a valid DSL with a chosen icon
- **THEN** a pipeline and a knowledge base with that icon are created, and the result names both

#### Scenario: Failed creation leaves nothing behind

- **WHEN** a permitted member creates a knowledge base from a DSL whose workflow has no Knowledge Index node
- **THEN** the result is failed with a message, and no pipeline exists for it afterward

### Requirement: Report import failures without exposing internal faults

Expected failures of an import or a confirmation SHALL be reported as a failed import with a descriptive
message. Unexpected internal faults SHALL be reported as a generic server error without internal error text.
Once an import is saved, a failure to remember its dependencies SHALL NOT change the result.

#### Scenario: Invalid document is a failed import

- **WHEN** an editor imports content that is not valid YAML
- **THEN** the result is failed with a message describing the YAML error

#### Scenario: Internal fault is not reported as a failed import

- **GIVEN** the database is unavailable
- **WHEN** an editor imports a valid DSL
- **THEN** the request ends in a generic server error that carries no database error text

#### Scenario: Cache failure after saving does not fail the import

- **GIVEN** an import has been saved and the cache then becomes unavailable
- **WHEN** the system tries to remember the import's dependencies
- **THEN** the import is still reported as completed

#### Scenario: Pending import that cannot be removed fails the confirmation

- **GIVEN** an editor holds a pending import and the cache cannot remove it
- **WHEN** the editor confirms it
- **THEN** the result is failed, nothing is written, and the pending import can be confirmed again
