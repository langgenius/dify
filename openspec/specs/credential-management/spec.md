# Credential Management

## Purpose

Define how workspace and user credentials are configured, selected, shared, and used across Dify plugin categories, and how Enterprise deployments extend these rules with RBAC and credential policy enforcement. All editions validate, protect, and select credentials identically; Enterprise deployments add RBAC permission checks when enabled and enforce deployment credential policies on model and workspace tool credentials when used and when publishing workflows. Note: update and delete paths currently do not enforce creator ownership on private tool credentials, and agent nodes currently skip load-balancing checks during Enterprise workflow publish (known gaps tracked separately). Provider names and identifiers in examples are synthetic.

## Requirements

### Requirement: Configure credentials according to plugin category

Model plugins SHALL support named provider, custom-model, and load-balancing credentials. Tool and datasource plugins SHALL support named API-key and OAuth credentials (up to 100 per tool provider), plus optional custom OAuth clients. Trigger plugins SHALL bind credentials to subscriptions (up to 10 per provider). Endpoint plugins SHALL use per-endpoint settings, and agent-strategy plugins SHALL store no credentials.

#### Scenario: Tool provider rejects credentials beyond the per-provider limit

- **GIVEN** a tool provider already has 100 stored workspace credentials
- **WHEN** a member adds another credential for that provider
- **THEN** the request is rejected and nothing is stored

#### Scenario: Trigger provider rejects subscriptions beyond the per-provider limit

- **GIVEN** a trigger provider already has 10 subscriptions in the workspace
- **WHEN** a member creates another subscription for that provider
- **THEN** the request is rejected and no subscription is created

#### Scenario: Agent-strategy plugins rely on workspace model and tool credentials

- **WHEN** an agent-strategy plugin runs in an app or workflow
- **THEN** it uses the workspace's selected model and tool credentials rather than separate strategy credentials

### Requirement: Validate, name, and protect credentials on configuration

Model credentials, API-key tool and datasource credentials, and trigger subscriptions SHALL pass provider validation before being saved, whereas OAuth credentials SHALL be established through provider authorization. Credential names SHALL be unique per provider and auto-generated when omitted. Secret fields SHALL be protected at rest and masked when read back.

#### Scenario: Duplicate credential name is rejected

- **GIVEN** provider `acme` already has a credential named `prod`
- **WHEN** a member creates another `acme` credential named `prod`
- **THEN** the request is rejected and nothing is stored

#### Scenario: Invalid credential is not saved

- **WHEN** a member saves a model or API-key credential that fails provider validation
- **THEN** the request fails and nothing is stored

#### Scenario: Omitted credential name is generated

- **WHEN** a member saves a credential without specifying a name
- **THEN** the system assigns a unique name for that provider

### Requirement: Gate credential configuration and selection by role or RBAC

When RBAC is disabled, reading model credentials and configuring or deleting model, tool, and endpoint credentials or trigger OAuth clients SHALL require owner or admin, while datasource credentials and trigger subscriptions SHALL also allow editors; listing masked tool credentials SHALL be open to workspace members. When RBAC is enabled, role gates SHALL be replaced by Enterprise RBAC permissions.

#### Scenario: Workspace member can read masked tool credentials

- **GIVEN** RBAC is disabled and a user holds a non-admin workspace role
- **WHEN** the member lists credentials for a tool provider
- **THEN** the masked credential list is returned

#### Scenario: Editor can configure datasource credentials when RBAC is disabled

- **GIVEN** RBAC is disabled and a user holds the workspace editor role
- **WHEN** the editor creates or updates a datasource credential
- **THEN** the workspace role check allows the request, whereas creating a model or tool credential fails

#### Scenario: Normal member is blocked from modifying credentials when RBAC is disabled

- **GIVEN** RBAC is disabled
- **WHEN** a normal member attempts to delete a model or tool credential
- **THEN** the request fails as forbidden and the credential remains stored

#### Scenario: EE - RBAC grants a member credential access

- **GIVEN** an Enterprise deployment with RBAC enabled where a non-admin member is granted credential creation permission
- **WHEN** the member creates a tool-provider credential
- **THEN** the workspace role gate does not block the request

#### Scenario: EE - RBAC denial blocks credential changes

- **GIVEN** an Enterprise deployment with RBAC enabled where a member lacks credential management permission
- **WHEN** the member attempts to update or delete a credential
- **THEN** the request fails as forbidden and the credential is unchanged

### Requirement: Scope credential visibility across workspace members

Tool and datasource credentials SHALL support creator-only or workspace-wide visibility (defaulting to creator-only for OAuth and workspace-wide for API keys). Listings SHALL expose only workspace-wide and own credentials, except pickers SHALL display another member's private tool credential referenced by a node as borrowed and read-only. Model and trigger credentials SHALL default to workspace-wide.

#### Scenario: OAuth credential defaults to creator-only visibility

- **GIVEN** a member authorizes a new OAuth tool or datasource credential without specifying visibility
- **WHEN** another member lists credentials for that provider
- **THEN** the new credential is hidden from the other member

#### Scenario: Referenced private tool credential appears read-only in the picker

- **GIVEN** an existing workflow node references member A's private tool credential
- **WHEN** member B inspects that node's credential picker
- **THEN** the picker marks the credential as borrowed from another member and read-only

### Requirement: Select active, default, and fallback credentials

The first saved model provider credential SHALL become active and switch the provider to custom; members MAY switch it or enable load balancing. Deleting a model credential SHALL remove dependent load-balancing entries, and deleting the active provider credential SHALL revert the preferred provider to system even when others remain. Tool and datasource runs omitting a credential SHALL pick the default or oldest stored credential; triggers SHALL bind to a subscription.

#### Scenario: Deleting the active model credential reverts to system even with remaining credentials

- **GIVEN** model provider `acme` has two saved credentials and one is active
- **WHEN** a member deletes the active credential
- **THEN** the active selection is cleared and the preferred provider reverts to system

#### Scenario: Deleting the last model credential removes custom configuration

- **GIVEN** model provider `acme` has a single custom credential
- **WHEN** a member deletes it
- **THEN** the provider's custom configuration is removed and the preferred provider reverts to system

#### Scenario: Deleting a model credential removes dependent load-balancing entries

- **GIVEN** a model credential referenced by two load-balancing entries
- **WHEN** a member deletes it
- **THEN** both load-balancing entries are removed with it

#### Scenario: Tool or datasource execution falls back to default or oldest credential

- **GIVEN** a tool or datasource provider with stored credentials and no explicit credential selected
- **WHEN** an execution runs
- **THEN** the credential marked default is selected, or the oldest stored credential if none is marked default

#### Scenario: Save dismisses read-only model settings on a restricted Cloud plan

- **GIVEN** a Cloud workspace's plan does not support load balancing and a model uses the provider-managed credential
- **WHEN** a member opens the model settings
- **THEN** the settings hide the action to add a load-balancing credential and show any saved load-balancing credential switches as disabled
- **AND** selecting Save dismisses the settings with the same effect as Cancel

#### Scenario: Plan limits reject a load-balancing save after a downgrade

- **GIVEN** a member edits load balancing while the workspace plan supports it
- **WHEN** the workspace loses that entitlement before the member saves
- **THEN** the attempted load-balancing changes are rejected and the previously saved settings are preserved
- **AND** model settings remain open, explain the plan limit and show load balancing as read-only

### Requirement: Activate an assigned model credential through the Enterprise service

An authenticated Enterprise service SHALL activate a saved model credential only within its workspace and provider or custom model. Provider activation SHALL prefer the custom configuration. Activation SHALL initialize missing configuration, invalidate affected caches, and return only the selected credential ID.

#### Scenario: EE - Activate the first assigned provider credential

- **GIVEN** a workspace has an assigned provider credential and no active configuration for that provider
- **WHEN** the Enterprise service activates the assigned credential
- **THEN** the provider uses that credential and the operation can be repeated for the same credential

#### Scenario: EE - Activate the first assigned custom model credential

- **GIVEN** a workspace has a saved credential for a custom model and no configured model record
- **WHEN** the Enterprise service activates the assigned credential
- **THEN** the model is configured with that credential and repeating the operation preserves the selection

#### Scenario: EE - Reject activation using a credential from another workspace

- **GIVEN** a credential is saved under a different workspace
- **WHEN** the Enterprise service requests activation in the target workspace
- **THEN** the activation fails and the target workspace's configuration remains unchanged

### Requirement: Preserve the selection during concurrent first activation

When another request initializes the target first, Enterprise activation SHALL accept an equivalent active selection or report a retryable conflict while preserving the existing selection.

#### Scenario: EE - Concurrent first activation preserves the selected credential

- **GIVEN** a provider or custom model has an assigned credential and no active configuration
- **WHEN** another request commits a configuration while the Enterprise service is activating the assigned credential
- **THEN** the target has one active configuration, and the Enterprise request succeeds if it already uses the requested credential with the required configuration
- **AND** a competing selection is preserved and the Enterprise request receives a retryable conflict

### Requirement: Refresh and resolve credentials when used

When invoked, expired or expiring OAuth tool and datasource credentials SHALL refresh automatically without losing concurrent updates. Existing datasource documents bound to an explicit credential SHALL fail if that credential is missing or unusable rather than falling back to a default. Trigger runs SHALL resolve the bound subscription's credentials regardless of list visibility.

#### Scenario: Expiring OAuth credential refreshes automatically on use

- **GIVEN** a tool or datasource OAuth credential whose access token is expired or near expiry
- **WHEN** a workflow or pipeline invokes that provider
- **THEN** the token is refreshed, persisted, and used for execution

#### Scenario: Bound datasource document fails closed when its credential is deleted

- **GIVEN** an existing knowledge document imported with an explicit datasource credential that was later deleted
- **WHEN** the document is synced or re-read
- **THEN** credential resolution fails rather than falling back to another workspace credential

### Requirement: Limit App user authorization to app editors

Knowledge pipeline and snippet editors SHALL exclude App user authentication from tool authorization choices, including connections reused from other nodes. Opening a tool node SHALL leave its saved authorization unchanged.

#### Scenario: Knowledge pipelines and snippets exclude App user authorization

- **GIVEN** end-user authentication is enabled and a tool node in a knowledge pipeline or snippet has a saved App user connection
- **WHEN** a member opens the node's authorization settings
- **THEN** Workspace is shown without modifying the saved connection, and App user is absent
- **AND** the member can select a workspace connection or reuse a compatible workspace node

### Requirement: Reset App user authorization when transferring tools into knowledge pipelines or snippets

Pasting or importing tools into a knowledge pipeline or snippet in Studio, including creating a snippet from a selection and inserting a snippet into a pipeline, SHALL reset App user authorization to the workspace default in the destination. The transfer SHALL discard the user authorization settings and test connection, preserve workspace connections and references between transferred nodes, and leave the source unchanged.

#### Scenario: Paste tools into a knowledge pipeline or snippet

- **GIVEN** a copied tool uses App user authorization
- **WHEN** a member pastes it into a knowledge pipeline or snippet
- **THEN** it uses the workspace default without the App user settings or test connection
- **AND** pasting the same tool into an app retains its App user authorization

#### Scenario: Transfer tools through a snippet

- **WHEN** a member creates a snippet from selected tools or inserts a published snippet into a knowledge pipeline
- **THEN** any tool using App user authorization switches to the workspace default in the copy
- **AND** tools that reuse it still refer to the transferred source

#### Scenario: Import tools into a knowledge pipeline or snippet

- **WHEN** a member imports a knowledge pipeline or snippet in Studio containing tools with App user and workspace authorization
- **THEN** Studio resets only the imported draft's App user connections to the workspace default and discards their test connections and user settings
- **AND** Studio skips the additional save when no App user tools are present

### Requirement: Validate and resolve end-user tool authentication

Tool nodes MAY configure per-end-user authentication (supporting API keys, OAuth, or both) or explicitly reuse another tool node's authentication for the same provider in the workflow. When invoked by an end user, tool execution SHALL resolve that end user's own connection rather than workspace credentials. In all editions, publishing a workflow SHALL reject incomplete end-user or reuse configurations and SHALL reject combining end-user tool authentication with trigger nodes.

#### Scenario: End-user tool authentication supports API keys and OAuth per end user

- **GIVEN** a web app configured to authenticate end users via API key or OAuth against a tool provider
- **WHEN** two end users invoke the tool
- **THEN** each invocation uses that end user's own stored connection rather than a shared workspace credential

#### Scenario: Tool node reuses another same-provider node's authentication

- **GIVEN** a workflow with two tool nodes for the same provider where the second is configured to reuse the first node's authentication
- **WHEN** the workflow is published and executed
- **THEN** publish accepts the configuration and the second node uses the first node's authentication root

#### Scenario: Workflow checklist identifies missing test run connections

- **GIVEN** a tool node uses end-user authentication without a Test Run Connection
- **WHEN** a member opens the workflow checklist
- **THEN** the checklist prompts the member to configure a Test Run Connection on the source node only, even when other nodes reuse its authentication
- **AND** selecting the prompt opens that node's settings
- **AND** selecting an available connection clears the prompt
- **AND** the prompt returns if the selected connection is removed or its authentication method is disabled
- **AND** re-enabling the method restores the selection and clears the prompt if the connection is still available
- **AND** a missing or incompatible test connection alone does not prevent publishing

#### Scenario: Workflow publish rejects end-user tool authentication with triggers in all editions

- **GIVEN** a Community or Enterprise workflow containing both a trigger node and a tool node configured for end-user authentication
- **WHEN** a member publishes the workflow
- **THEN** publish fails before creating a workflow version

### Requirement: Do not check Enterprise credential policy when saving

Creating, updating, deleting, or activating a credential SHALL NOT consult the Enterprise credential policy in any edition. A credential disallowed by Enterprise policy SHALL remain storable and SHALL be rejected only when used.

#### Scenario: EE - Disallowed credential is saved without error

- **GIVEN** an Enterprise deployment whose policy disallows workspace credentials for provider `acme`
- **WHEN** a member saves an `acme` credential that passes provider validation
- **THEN** the credential is stored

### Requirement: Enforce Enterprise credential policy when model and tool credentials are used

On Enterprise deployments, model and workspace tool credentials SHALL satisfy the Enterprise credential policy before runtime use, including each selected load-balancing entry and refreshed tool credential. Disallowed credentials or unavailable policy services SHALL deny use, while load balancing SHALL put disallowed entries in cooldown and try the next permitted entry. Non-Enterprise deployments and datasource, trigger, endpoint, and end-user credentials SHALL skip this check.

#### Scenario: EE - Disallowed model credential cannot be used

- **GIVEN** an Enterprise deployment whose policy disallows the active `acme` credential
- **WHEN** an app invokes an `acme` model
- **THEN** the invocation is rejected and prompts the user to use Enterprise global credentials

#### Scenario: EE - Policy service failure denies tool use

- **GIVEN** an Enterprise deployment whose credential policy service is unreachable or returns an invalid response
- **WHEN** a tool node resolves its workspace credential
- **THEN** resolution fails with a policy violation and the tool is not invoked

#### Scenario: EE - Load balancing skips a disallowed entry

- **GIVEN** an Enterprise deployment and a model with load balancing whose next entry fails the credential policy
- **WHEN** the model is invoked
- **THEN** that entry is placed in cooldown and the next permitted entry is used, or the invocation fails if none is permitted

#### Scenario: EE - Passing model credential is checked once per request

- **GIVEN** an Enterprise deployment and a request that resolves multiple model instances for the same provider
- **THEN** a passing credential is checked once during that request, while a failing credential is rechecked on each attempt

#### Scenario: EE - Datasource and trigger credentials bypass Enterprise policy checks

- **GIVEN** an Enterprise deployment with a credential policy enabled
- **WHEN** a member uses a datasource credential or runs a trigger subscription
- **THEN** no Enterprise credential policy check is performed

#### Scenario: Community deployment makes no Enterprise policy check

- **GIVEN** a Community deployment
- **WHEN** an app invokes a model or tool using a stored credential
- **THEN** no Enterprise credential policy request is made

### Requirement: Allow disabling runtime Enterprise credential checks

On Enterprise deployments, disabling runtime credential policy checks SHALL skip policy checks during model and tool execution, including the active model credential resolved during workflow publish. Explicit publish checks for tool credentials, default tool credentials, and load-balancing credentials SHALL still run.

#### Scenario: EE - Runtime check disabled allows model execution

- **GIVEN** an Enterprise deployment with runtime credential checks disabled and a credential disallowed by policy
- **WHEN** a published workflow invokes a model using that credential
- **THEN** no credential policy check is made and the invocation proceeds

#### Scenario: EE - Runtime check disabled still checks tool credentials on publish

- **GIVEN** an Enterprise deployment with runtime credential checks disabled and a tool node whose selected credential is disallowed by policy
- **WHEN** a member publishes the workflow
- **THEN** publish fails with a credential policy violation

### Requirement: Validate workflow credentials on publish in Enterprise

On Enterprise deployments, publishing a workflow SHALL validate credentials on model, agent, and tool nodes: explicit credentials SHALL exist and pass Enterprise policy, tool nodes without one SHALL check the provider's default or oldest credential if present, and non-agent model nodes SHALL also validate every load-balancing entry. Any failure SHALL reject publish before creating a workflow version.

#### Scenario: EE - Deleted tool credential blocks publish

- **GIVEN** an Enterprise deployment and a tool node whose selected credential has been deleted
- **WHEN** a member publishes the workflow
- **THEN** publish fails before creating a workflow version

#### Scenario: EE - Disallowed load-balancing entry blocks publish on model nodes

- **GIVEN** an Enterprise deployment and an LLM node whose model has a disallowed load-balancing entry while its active credential is permitted
- **WHEN** a member publishes the workflow
- **THEN** publish fails before creating a workflow version

#### Scenario: EE - Agent node checks active model and tool credentials on publish

- **GIVEN** an Enterprise deployment and an agent node whose active model credential or selected tool credential is disallowed by policy
- **WHEN** a member publishes the workflow
- **THEN** publish fails before creating a workflow version

#### Scenario: EE - Tool provider without stored credentials passes publish

- **GIVEN** an Enterprise deployment and a tool node whose provider has no stored workspace credential
- **WHEN** a member publishes the workflow
- **THEN** the credential check for that node passes

#### Scenario: Community deployment skips policy checks on publish

- **GIVEN** a Community deployment
- **WHEN** a member publishes a workflow
- **THEN** no Enterprise credential policy request is made
