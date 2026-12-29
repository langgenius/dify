# Workflow Canvas Validation

## Purpose

Describe what the Studio canvas accepts while editing, what its checklist reports, and what prevents a test run or publication. This covers Workflow and Chatflow apps and the shared checks used by snippets and knowledge pipelines. The rules below describe the current frontend, including differences between editing and checking an existing draft. Server-side graph acceptance, trigger quotas and execution are separate contracts; see [Trigger Workflow Execution](../trigger-workflow-execution/spec.md) and [Agent V2 Composer](../agent-v2-composer/spec.md).

## Requirements

### Requirement: Restrict entry selection and connections

The default app entry picker SHALL prevent adding another User Input when one exists and disable User Input when a trigger exists. An existing User Input precludes adding triggers through the normal start picker. The graph checklist SHALL check for the presence of an entry independently of these picker restrictions.

#### Scenario: Choose an endpoint

- **WHEN** a user draws a connection on an editable canvas
- **THEN** both endpoints must exist, be distinct, share a parent scope and allow each other as neighbors
- **AND** notes and Start placeholders cannot be endpoints; Start, Data Source and triggers cannot receive edges; Loop End and Knowledge Base cannot send them
- **AND** inside containers the choices exclude Iteration, Loop, End, Data Source and Knowledge Base; outside containers they exclude Loop End

#### Scenario: Refuse a back edge or a boundary crossing

- **WHEN** the target already has a directed path to the source, or one endpoint belongs to a different container
- **THEN** the canvas leaves the graph unchanged

#### Scenario: Distinguish branch handles

- **WHEN** a user repeats an edge with the same source, target and both handles
- **THEN** the canvas adds no duplicate
- **AND** a different branch handle can connect to the same target if otherwise allowed
- **AND** read-only mode prevents either addition

### Requirement: Check required nodes and reachability

The checklist SHALL consider executable nodes only. Apps require Start (User Input), Schedule, Webhook or Plugin Trigger. Chatflow requires Answer. Standard Workflow does not require End. A pipeline requires Data Source and Knowledge Base; an empty source placeholder does not count. Missing required types produce graph-level issues with no node to navigate to.

#### Scenario: Start selection remains incomplete

- **WHEN** an app contains a Start placeholder and no real entry
- **THEN** the placeholder reports its own error without a second missing-entry warning and cannot satisfy publication

#### Scenario: Check reachability by resource

- **WHEN** the canvas evaluates connections
- **THEN** apps follow directed edges from every real entry and exempt start nodes from disconnection warnings
- **AND** direct children of reachable Iteration and Loop nodes count as connected even without internal paths
- **AND** snippets and pipelines skip app entry and reachability checks while retaining applicable node checks

#### Scenario: A disconnected island contains a configured output

- **WHEN** an app has Start and a separate Code → End chain with no path from an entry
- **THEN** both Code and End are disconnected even though they are connected to each other
- **AND** connecting Start to Code clears both disconnection warnings

#### Scenario: Container membership only satisfies connectivity

- **WHEN** an otherwise isolated Code node with empty code belongs to a reachable Loop
- **THEN** it reports the code error without a disconnection warning

#### Scenario: Distinguish missing entry from missing output

- **WHEN** a standard Workflow has only a configured Start
- **THEN** neither a missing entry nor a missing End is reported
- **AND** a Chatflow with only Start reports a missing Answer

### Requirement: Separate live issues from publication checks

The checklist SHALL show each node's configuration errors, invalid references, duplicate outputs and disconnection together, even when its field check returns a single message. It SHALL remove resolved issues after edits. Local node errors and disconnection block checklist-gated preview and app publication. A missing Studio test connection alone blocks neither. Call Agent reference checks SHALL gate publication only.

#### Scenario: Revalidate the current graph before publishing

- **WHEN** app publication passes the depth and unresolved checklist checks
- **THEN** the editor refreshes referenced classic datasets, verifies contacts and rechecks external Agents, stopping on a failed or superseded dataset lookup
- **AND** it checks current nodes in canvas order, stops at the first failure and identifies the node by title
- **AND** after individual nodes pass it checks required entries and types
- **AND** for an app with a bound Agent V2 node, the editor rechecks Call Agent references after synchronizing the draft and stops publication if the result is invalid or incomplete

#### Scenario: An unpublished Call Agent target blocks publication only

- **GIVEN** the graph passes local validation and an Agent V2 node calls an unpublished Agent
- **WHEN** the editor receives the publication check results
- **THEN** the checklist displays the finding on the calling node and blocks publication
- **AND** the finding does not prevent the user from starting a test run

#### Scenario: Repair the last blocking issue

- **WHEN** the user fixes the last invalid node and only a missing end-user test connection remains
- **THEN** the checklist no longer blocks preview or publication

#### Scenario: Dataset refresh fails after a clean checklist

- **WHEN** publication cannot refresh the classic datasets referenced by the draft
- **THEN** the editor reports the lookup failure and stops publication

### Requirement: Limit the longest reachable path

Depth SHALL count nodes including the entry on the longest directed path from any Start or trigger. A join uses its longest reachable predecessor regardless of edge order. Unreachable predecessors and children included solely by container membership add no depth. No reachable nodes gives depth zero. A reachable cycle exceeds every finite limit.

#### Scenario: Determine the applicable depth limit

- **WHEN** a Cloud app exceeds the known plan limit
- **THEN** the checklist displays a separate depth issue outside the ordinary node-error list
- **AND** publication refreshes the limit and stops if it cannot obtain it
- **AND** other deployments use the configured editor limit (default 50)

#### Scenario: A join lies on paths of different lengths

- **WHEN** Start → A → B → Join and Start → Join share a final node
- **THEN** depth is four and a limit of four permits publication on depth grounds
- **AND** a refreshed Cloud limit of three blocks publication even if the earlier limit was four

### Requirement: Validate variable definitions and run inputs at their editors

The shared variable key check SHALL allow 1–30 ASCII letters, digits or underscores, with no leading digit. Output key edits reject sibling duplicates. Environment names replace spaces with underscores and must be unique on creation or rename. Environment values cannot be absent or empty; model values must be valid model configurations. Conversion to number clears empty or non-finite values.

#### Scenario: Add a User Input field

- **WHEN** the author adds a field to Start
- **THEN** a valid key and label are required and neither can duplicate another field
- **AND** select fields need at least one option with no repeated option; files need allowed types and custom types need extensions
- **AND** a nonempty JSON schema entered as text must parse and declare an object
- **AND** Start itself has no additional checklist field check

#### Scenario: Save a conversation variable

- **WHEN** an author creates a conversation variable
- **THEN** the editor rejects a duplicate name, a description longer than 255 characters or an object row with a value but no key
- **AND** object row keys accept only ASCII letters, digits and underscores

#### Scenario: Submit run inputs

- **WHEN** the user starts a run from the input panel
- **THEN** supplied values override defaults; missing, null, empty-string or empty-list required values block submission except for checkboxes
- **AND** required local files and local attachments must finish uploading
- **AND** a disabled, preparing or already running workflow cannot start another run from this panel

#### Scenario: Preserve explicit false and zero

- **WHEN** a required checkbox is unchecked and a required number is zero
- **THEN** these values pass the required-input check
- **AND** an empty required file list still prevents running and identifies the field

#### Scenario: Reject a conflicting environment rename

- **WHEN** a user renames an environment variable to an existing name after space replacement
- **THEN** the editor rejects the save and retains the previous variable

### Requirement: Resolve execution references and outputs

For each nonempty ordinary execution reference the canvas SHALL require an available producer and its named top-level output at the consuming node. This check does not traverse deeper fields. It skips `sys`, `env`, `conversation` and `rag`; individual node checks can impose stricter rules. Legacy strategy Agents skip this generic check and external Agents use their own resolution. The checklist reports one generic invalid-reference issue per affected node.

#### Scenario: Validate response content

- **WHEN** the checklist evaluates an End or Answer
- **THEN** Answer requires nonempty text and End requires at least one output with a nonblank name and nonempty selector on every row
- **AND** nonblank output names must be unique after trimming, case-sensitively, within and across End nodes including mutually exclusive branches

#### Scenario: A producer loses a referenced output

- **WHEN** a consumer still references two removed outputs from an available producer
- **THEN** it receives one invalid-variable issue until both references are repaired or removed

#### Scenario: Outputs collide across branches

- **WHEN** separate End nodes expose `"result"` and `" result "` and a third exposes `"Result"`
- **THEN** each of the first two receives a duplicate message for `result` and the third does not

### Requirement: Check transformation and assignment nodes

The checklist SHALL apply the following field checks independently of graph reachability.

#### Scenario: Check configured operations

- **WHEN** the checklist evaluates a transformation or assignment
- **THEN** it reports missing configuration according to the applicable row

| Node                     | Required configuration                                                                                                                                                                                        |
| ------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Code, Template Transform | Every declared input has a name and a nonempty selector. Code or template text respectively must be nonempty. Zero inputs are allowed.                                                                        |
| HTTP Request             | A nonempty URL; binary mode also needs a file selection in the first body entry. This check does not parse the URL.                                                                                           |
| Document Extractor       | A nonempty input selector.                                                                                                                                                                                    |
| Variable Aggregator      | Ungrouped mode requires at least one selector. Grouped mode requires at least one group. Every listed selector must be nonempty; an individual group may have zero entries.                                   |
| Variable Assigner        | Each operation needs a target. Clear, remove first and remove last need no operand. Set and arithmetic accept numbers including zero and Boolean false. Other operations require a value with nonzero length. |
| List Operator            | An input selector. With filtering enabled the first condition needs an operator, a key for a file list and a value unless the operator is value-free. Boolean false counts as supplied.                       |

#### Scenario: Change a binary request to a text request

- **WHEN** an HTTP Request with a URL but no file switches from binary to text
- **THEN** the missing-file issue clears

#### Scenario: Distinguish missing groups from empty groups

- **WHEN** grouped aggregation has no groups
- **THEN** it fails the group check
- **AND** adding a group with zero rows passes that check, while adding a row without a selector fails

### Requirement: Check branches and containers

IF/ELSE SHALL require a case list and an ELSE branch definition. Each listed IF or ELIF needs conditions. An empty case list differs from a listed case with no conditions. Iteration requires both iterator and output selectors. Loop requires labels for declared loop variables and an integer count from 1 through the configured maximum (default 100). Break conditions are optional. Iteration Start, Loop Start and Loop End have no independent field requirements.

#### Scenario: Validate comparison operands

- **WHEN** an IF or Loop condition is checked
- **THEN** it needs a selector and operator; empty, not empty, null, not null, exists and does not exist need no operand
- **AND** other direct comparisons require a truthy operand except that Boolean operands can be false; IF extends this exception to Boolean arrays
- **AND** nested conditions require operators and truthy values unless value-free; Loop skips nested checks for outer empty and not-empty tests
- **AND** as an exception, a nested IF Boolean or Boolean-array comparison requiring a value currently accepts an undefined value and rejects a defined one

#### Scenario: Check a loop boundary

- **WHEN** the maximum is 100 and a loop has no break conditions
- **THEN** counts 1 and 100 pass, while 0, 1.5, nonnumeric input and 101 fail

#### Scenario: Distinguish a branch definition from a connection

- **WHEN** an IF node has valid conditions and an ELSE definition without an outgoing ELSE edge
- **THEN** the ELSE definition check passes
- **AND** removing that definition fails the check

### Requirement: Check model and prompt configuration

LLM SHALL resolve a provider and require its plugin to be installed. An environment model selection must identify exactly one `env` name, resolve to a model variable and match the node's model mode. Without memory, chat needs at least one nonempty message and completion needs nonempty prompt text, using Jinja2 text for Jinja2 prompts. Active Jinja2 prompts require names and selectors for all declared bindings.

#### Scenario: Configure structured output

- **WHEN** the user imports an example or edits a schema
- **THEN** example import rejects malformed JSON, arrays, primitive roots and examples exceeding depth 10
- **AND** the schema editor reports invalid Draft 7 schemas and prevents duplicate sibling property names in visual edits

#### Scenario: Supply model inputs

- **WHEN** Question Classifier or Parameter Extractor is checked
- **THEN** each needs a query selector and model provider
- **AND** Classifier requires at least one class and a name for each; Extractor needs at least one parameter with a name, type and description for every parameter
- **AND** both nodes and LLM require a vision selector when vision is enabled

#### Scenario: Model selection becomes incompatible

- **WHEN** a chat LLM references an environment model changed to completion mode
- **THEN** model validation fails even if the node previously had a usable direct model

#### Scenario: Memory query differs by resource

- **WHEN** a chat model with memory has a custom query containing only literal text
- **THEN** an app reports the missing `{{#sys.query#}}` and a snippet skips this check
- **AND** omitting the custom query uses the default and passes

### Requirement: Check retrieval and pipeline nodes

Classic Knowledge Retrieval SHALL require a dataset selection. Single retrieval needs a model provider. In multiple retrieval with reranking-model mode, both provider and model are required unless reranking is off and the resolved datasets are all internal economy datasets or all external. Absent multiple-retrieval settings and other ranking modes skip that pair check.

#### Scenario: Configure a knowledge space query

- **WHEN** Knowledge Retrieval V2 is checked
- **THEN** it requires a text or attachment query, at least one knowledge space and a metadata model provider for automatic filtering

#### Scenario: Validate pipeline endpoints

- **WHEN** the pipeline checks Data Source and Knowledge Base
- **THEN** Data Source requires applicable authorization and every required schema input; variable inputs require a selection and constants reject missing, null and empty-string values
- **AND** Knowledge Base requires chunk structure, a chunk selector, an indexing technique and retrieval settings with a search method
- **AND** high-quality indexing requires an available embedding provider and model; incompatible, unconfigured, unavailable-key, exhausted-credit and disabled selections fail
- **AND** enabled reranking requires a provider and model present in the reranking catalog

#### Scenario: An attachment supplies the entire query

- **WHEN** Retrieval V2 has an attachment selector, a space and manual filtering
- **THEN** it passes without a text selector or metadata model
- **AND** clearing the attachment leaves a missing query

#### Scenario: Change the classic retrieval mix

- **WHEN** multiple retrieval uses reranking-model mode with reranking off and no model
- **THEN** an all-external selection passes and a mixed internal and external selection fails

### Requirement: Check plugin installation and tool authorization

For Tool, Plugin Trigger and Data Source nodes with a plugin identifier, the checklist SHALL report a missing plugin once the relevant catalog is available and no provider matches. It SHALL suppress ordinary node and variable checks for that node and disable navigation to its configuration. A pending catalog alone does not establish absence.

#### Scenario: Select an authorization source

- **WHEN** a Tool is checked
- **THEN** it requires applicable workspace authorization only in workspace mode
- **AND** reuse requires a different existing Tool with the same provider type and ID that does not itself reuse authorization
- **AND** the checklist reports missing method, required OAuth client and description errors on the owning end-user authorization draft

#### Scenario: Check required tool values

- **WHEN** the checklist resolves required inputs or settings from the tool catalog
- **THEN** absent, null or empty-string values fail
- **AND** variable inputs require selectors and a typed setting must have a nonempty inner value, including a nonempty array when supplied as an array

#### Scenario: Empty multiple selections differ between tool inputs and settings

- **GIVEN** a tool with a required multiple-selection input (`form=llm`) and a required multiple-selection setting (`form=form`)
- **WHEN** the user supplies an empty array as a constant for each field in turn, keeping the other field valid
- **THEN** the checklist accepts the empty input but reports the empty setting as missing

#### Scenario: Reject indirect authorization

- **WHEN** C reuses B and B reuses A, all from the same provider
- **THEN** C must select a direct authorization source even if A is authorized

#### Scenario: Trigger on another branch conflicts with end-user authorization

- **WHEN** a tool uses end-user authorization and a trigger exists elsewhere on the canvas
- **THEN** the tool reports the conflict regardless of path or test connection

### Requirement: Validate each Agent binding according to its kind

Legacy Agent SHALL defer strategy checks until providers are available, then require a matching strategy and required parameters, applying defaults for absent, null or empty-string values. A required multi-tool choice needs at least one enabled tool. The current check returns on a successful required multi-tool choice without surfacing nested setting failures or checking subsequent parameters.

#### Scenario: Check a native Agent V2 job

- **WHEN** the editor checks an Agent V2 node
- **THEN** it requires a Roster Agent ID or both an inline Agent ID and current snapshot ID
- **AND** task markers with multiple path parts cannot use `sys`, `env`, `conversation`, `rag`, `current`, `last_run`, `error_message` or `$output`
- **AND** enabled routing needs at least two routes with nonblank names
- **AND** for loaded inline app and snippet configurations the checklist reports missing model, files, skills and each uninstalled or unauthorized tool, directing the user to the inline configuration

#### Scenario: Resolve an external job

- **WHEN** the editor checks an external Agent
- **THEN** it requires an Agent ID, binding epoch, nonblank task, enabled capability and enabled Agent accepting plain text
- **AND** missing bindings, unavailable details, unresolved task references and unsupported input types are distinct failures
- **AND** input compatibility uses the Agent's advertised modes and available file modes

#### Scenario: Check external output defaults

- **WHEN** an external Agent declares outputs
- **THEN** enabled retries or checks, active file constraints, nested arrays and failure actions other than stop or default fail
- **AND** defaults must match the declared type recursively, including finite numbers, array items and required object fields, allowing child defaults
- **AND** file-containing outputs cannot have defaults; node retries and node fallback entries for unknown or file-containing outputs also fail

#### Scenario: An inline binding is incomplete

- **WHEN** an inline Agent has an ID but no current snapshot
- **THEN** the binding fails while a Roster binding with its Agent ID needs no inline snapshot

#### Scenario: An external Agent is disabled after editing

- **WHEN** publication refreshes the Agent and finds it disabled
- **THEN** the editor identifies and selects that node and stops publication

### Requirement: Validate trigger configuration

Schedule SHALL require a mode, a browser-recognized time zone when supplied and at least one calculable future execution. Cron requires a nonblank, parseable five-field expression or supported `@` alias. Visual mode requires frequency and configuration. Hourly minute is 0–59. Daily, weekly and monthly use a 1–12 hour, two-digit minute and uppercase AM or PM. Weekly needs one or more `sun` through `sat` values; monthly needs one or more numeric days from 1 through 31 or `last`.

#### Scenario: Define webhook inputs

- **WHEN** a webhook is configured
- **THEN** its URL must be nonblank and query and body types must be string, number, Boolean, object, file or typed arrays of the first four
- **AND** during editing header hyphens become underscores; resulting keys must pass the variable name check, avoid `_webhook_raw` and be unique within and across header, query and body fields

#### Scenario: Check subscribed event parameters

- **WHEN** a Plugin Trigger is checked
- **THEN** it requires a subscription
- **AND** once the event schema is available the live checklist checks required parameters, falling back to legacy configuration for absent or null event values
- **AND** empty selectors, empty arrays and missing or empty constants fail; raw false and zero fail the initial presence check while wrapped constant false and zero pass

#### Scenario: Normalize a header before collision detection

- **WHEN** a webhook already has query key `x_id` and the user adds header `x-id`
- **THEN** the conflicting header edit is rejected

#### Scenario: A syntactically plausible schedule has no next occurrence

- **WHEN** no future execution can be calculated for the selected schedule
- **THEN** the node fails even when its individual fields pass

### Requirement: Check Human Input actions and delivery

Both generations SHALL require at least one action, distinct IDs, nonblank IDs and titles, and no ID equal to `__timeout`. Legacy Human Input requires at least one enabled delivery method. Every enabled email method needs a nonblank subject and body, `{{#url#}}` in the body and either whole-workspace delivery or at least one recipient.

#### Scenario: Check messaging delivery

- **WHEN** Human Input V2 is checked
- **THEN** it requires the messaging feature, version 2, recipients and nonblank subject and body with exactly one `{{#url#}}` in the body
- **AND** enabled debug mode requires at least one of email, Feishu, Lark, Slack, DingTalk, Teams or WeCom

#### Scenario: Validate recipient identity

- **WHEN** Human Input V2 has recipients
- **THEN** contact IDs must be nonblank and resolve when checked; dynamic email selectors need at least one part with no blank parts
- **AND** one-time addresses need a local part and dotted domain with no empty segments, whitespace or extra `@`
- **AND** duplicate recipients are compared by kind and contact ID, joined selector, trimmed lowercase email, or singleton kind for initiator and all workspace contacts

#### Scenario: Reject repeated addresses or request links

- **WHEN** V2 contains `"A@example.org"` and `" a@example.org "`
- **THEN** the duplicate prevents validation
- **AND** after removing it a body containing two request links still fails

#### Scenario: Contact lookup fails

- **WHEN** the editor cannot verify a configured contact at publication
- **THEN** publication stops with a contact lookup issue
- **AND** a list containing only one-time email addresses needs no contact lookup

### Requirement: Keep single-node testing local

Single-node testing SHALL check the selected node independently of graph reachability. Local checks cover LLM, both retrieval generations, IF/ELSE, Code, Template Transform, Classifier, HTTP Request, Tool, Assigner, Aggregator, Parameter Extractor, Iteration, Document Extractor, Loop, both Human Input generations and native Agent V2. External Agent testing uses its own input contract. A failed check closes the single-run panel and displays the available error.

#### Scenario: A node becomes invalid during a single run setup

- **WHEN** the user removes the code from a Code node while its single-run panel is active
- **THEN** the panel closes and the editor reports the required code
