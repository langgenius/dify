# Classic Human Input Forms

## Purpose

Define how recipients open, attach files to and submit classic Human Input forms. These are the original forms, distinct from the verification and delivery rules for Human Input V2. [Workflow execution](../workflow-execution/spec.md) governs the owning run’s pause, stop and resumption.

## Requirements

### Requirement: Present the appropriate recipient link for each caller

A paused run SHALL expose an actionable form link only for a recipient the caller’s surface may use. Console SHALL prefer Backstage over Console when both are available. Web App, Service API and OpenAPI pause responses SHALL expose only a standalone Web App recipient link. Other recipients SHALL be represented by their distinct approval channels.

#### Scenario: A mixed-recipient pause offers different links by surface

- **GIVEN** a classic form has Backstage, Console, standalone Web App and email recipients
- **WHEN** an editor sees the Console pause and a caller receives a Web App, Service API or OpenAPI pause response
- **THEN** the editor receives the Backstage link and the other caller receives the standalone Web App link
- **AND** neither response exposes an email recipient’s private link

#### Scenario: An email-only pause exposes the channel without a public response link

- **GIVEN** the form has email recipients and no standalone Web App recipient
- **WHEN** a caller receives a Web App pause response
- **THEN** the response identifies email as an approval channel only once and supplies no actionable form link

### Requirement: Resolve Console and public form views separately

Console SHALL require a signed-in account in the owning workspace and a Console or Backstage recipient. A direct public link SHALL accept standalone Web App, member email, external email and classic Backstage recipients. An unknown or ineligible link SHALL appear missing. The public view SHALL require an active form and an available site in an unarchived workspace.

#### Scenario: Console reveals only the owning workspace’s form definition

- **GIVEN** a signed-in editor in the owning workspace has a Console or Backstage link for an unsubmitted form
- **WHEN** the editor opens the link and then tries from a different active workspace
- **THEN** the first view exposes the form definition, inputs, actions and expiration time
- **AND** the other workspace cannot find the form and a standalone Web App link is also unavailable through Console

#### Scenario: A public page shows the rendered task and site

- **GIVEN** the app has an available site and an active classic form with defaults and actions
- **WHEN** a recipient opens the standalone Web App, member email, external email or Backstage link directly
- **THEN** the page provides the rendered content, input definitions, resolved default values as text, configured actions, expiry and app site information
- **AND** a Console-only link returns no public form

#### Scenario: A missing site or archived workspace prevents public viewing

- **GIVEN** a recipient has an otherwise valid public form link
- **WHEN** the recipient opens it after the app site becomes unavailable or the workspace is archived
- **THEN** access is denied and the form contents are withheld

#### Scenario: Runtime choices are shown as resolved options

- **GIVEN** a select input takes its options from a variable available in the paused run
- **WHEN** a permitted recipient opens the form in Console or on its public page
- **THEN** the recipient sees the resolved choices as a fixed list without the workflow variable selector

#### Scenario: An unsubmitted but expired form differs between views

- **GIVEN** the deadline has passed for an unsubmitted form with a Backstage recipient
- **WHEN** a signed-in editor in the owning workspace retrieves the definition and the direct public link is opened
- **THEN** Console can still return the definition with its original expiration time, the public view reports expiry and neither surface accepts a submission

### Requirement: Authorize attachments for an active public form

A permitted public recipient SHALL be able to request an upload grant that identifies the form and recipient and states its expiry. Uploads SHALL require a valid grant and an active form before accepting local content or retrieving a remote file. [File handling](../file-handling/spec.md) also governs upload validation.

#### Scenario: An active form accepts local and remote attachments

- **GIVEN** a public recipient has an active form that permits the file type and upload method
- **WHEN** the recipient obtains a grant and uploads a local file or imports a remote file
- **THEN** the grant reports the form’s expiry and each successful upload produces a file reference associated with this form

#### Scenario: A grant does not outlive the form

- **GIVEN** the recipient obtained an upload grant before the form was completed
- **WHEN** another recipient submits the form or its deadline arrives before upload
- **THEN** an upload using the earlier grant is refused and a new grant cannot be issued for the closed form

#### Scenario: Invalid upload authorization blocks both file sources

- **GIVEN** a caller has no valid form upload grant
- **WHEN** the caller selects local content or submits a remote location
- **THEN** the upload is refused before the local content is accepted or the remote file fetched

### Requirement: Validate an answer before accepting it

Console and public submissions SHALL use a configured action and valid inputs. Text and fixed-choice inputs SHALL require strings. Fixed choices SHALL belong to the declared options. Single and multiple attachments SHALL satisfy the configured file restrictions and workspace ownership checks.

#### Scenario: Invalid actions and field values leave the task open

- **GIVEN** a waiting form requires a text answer and a fixed-choice selection
- **WHEN** a recipient supplies an unknown action, omits a required input, submits a non-text answer or selects an undeclared option
- **THEN** the response is rejected as invalid and the recipient can correct the answer while the form remains open

#### Scenario: One foreign attachment invalidates the submission

- **GIVEN** a form permits a single file and a list of files
- **WHEN** the recipient references another workspace’s file in either field or exceeds a declared file limit
- **THEN** the whole response is rejected and the workflow stays paused for a valid answer

### Requirement: Settle one response for the owning run

A form SHALL accept at most one response, across all recipients. A form deadline or an enabled global runtime limit measured from form creation SHALL prevent late submission. Only accepted runtime answers SHALL request continuation of their owning run. Delivery tests SHALL NOT resume a workflow.

#### Scenario: The first accepted response wins across recipients

- **GIVEN** a paused run awaits one form with two authorized recipients
- **WHEN** both submit valid but different actions, or the first recipient repeats a click
- **THEN** one response is accepted and requests continuation
- **AND** the other attempt reports an already submitted form without changing the recorded answer or requesting a second continuation

#### Scenario: The earlier applicable deadline closes submissions

- **GIVEN** a waiting runtime form has a node deadline and an enabled global limit
- **WHEN** the recipient submits exactly at or after the earlier deadline
- **THEN** the response is rejected as expired and cannot advance the run
- **AND** disabling the global limit leaves the node deadline in force

#### Scenario: A delivery test never advances a live workflow

- **GIVEN** a recipient opens an active classic delivery-test form
- **WHEN** the recipient submits a valid response
- **THEN** the test accepts the response without resuming a workflow run
