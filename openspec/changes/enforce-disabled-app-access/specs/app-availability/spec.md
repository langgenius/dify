## ADDED Requirements

### Requirement: Preserve management exits for unavailable Apps

Quota-disabled Apps SHALL reject detail, preview, modification, copying, publication and new execution. After authorization, these Console operations SHALL return `403 app_disabled`; a missing, foreign or unauthorized resource SHALL retain its existing response. Export and deletion SHALL remain available only under their existing authorization and format restrictions.

#### Scenario: Export without opening the editor

- **WHEN** an authorized editor exports a disabled App
- **THEN** export succeeds, but copying the same App does not create another App

#### Scenario: Management exceptions preserve authorization

- **WHEN** a caller lacks the required role or resource permission, targets another workspace, or addresses a hidden Workflow-only runtime App
- **THEN** neither export nor deletion grants access to the resource

#### Scenario: Organize disabled resources without opening them

- **WHEN** an authorized workspace user binds or removes tags on a quota-disabled App or native Roster Agent
- **THEN** the operation succeeds without changing availability or granting access to the editor or runtime
- **AND** foreign, archived and hidden Workflow-only targets remain inaccessible

#### Scenario: Console distinguishes quota locking from absence

- **WHEN** an authorized Console user opens the detail or editor of a quota-disabled App
- **THEN** the response is `403 app_disabled`, not `404 app_not_found`, while authorized export and deletion remain available

#### Scenario: A trial template source becomes unavailable

- **WHEN** the source App is no longer normal
- **THEN** catalog membership and trial listing rules stay unchanged, but opening template details, previewing the App or starting a trial is rejected, including when generation rechecks after admission
- **AND** a rejected trial does not consume a trial use

#### Scenario: Public visitor opens a disabled App

- **WHEN** a visitor opens the WebApp or uses an existing public session
- **THEN** an otherwise published and enabled site returns `403 webapp_disabled` with the message `App unavailable`, starting at the access-mode check and also for existing passports
- **AND** missing, unpublished or manually closed sites still return `404 app_not_found`

#### Scenario: Reuse an integration credential after disablement

- **WHEN** a caller uses a previously issued Service API key, OpenAPI token or MCP server code for a disabled resource
- **THEN** the interface returns its existing unavailable-resource response without starting a run

#### Scenario: Restore availability

- **WHEN** an App becomes available again
- **THEN** a new request can run only through an already enabled, published and authorized entry point; restoring availability does not start a run or enable an entry point

### Requirement: Recheck availability before starting triggered work

A disabled App SHALL receive no new trigger work or charges. Previously accepted work SHALL check the target again before starting.

#### Scenario: Disable between dispatch and execution

- **WHEN** a target becomes disabled after its trigger was accepted but before execution
- **THEN** it does not run or advance its last run time, including on repeated delivery

#### Scenario: Mixed subscription

- **WHEN** the same plugin event targets a disabled App and an available App
- **THEN** only the available target is dispatched and charged

#### Scenario: An unavailable scheduled or webhook target

- **WHEN** a schedule becomes due or a webhook arrives for a disabled App
- **THEN** no execution is enqueued or charged, and the trigger configuration remains unchanged
