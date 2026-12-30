# Human Input V2 Channels, Contacts and Notifications

## Purpose

Define which contacts a workspace can select, which channel can deliver a V2 approval, and how messaging events affect decisions and notifications. [V2 forms](../human-input-v2-forms/spec.md) governs reading, verification and final acceptance of a response.

## Requirements

### Requirement: Resolve contacts in the requesting workspace

The available directory SHALL reflect the requesting workspace. A workspace member SHALL appear as a workspace contact. An external contact SHALL belong to the workspace that manages it. Selecting recipients SHALL NOT by itself authorize directory administration.

#### Scenario: A workspace membership grants contact visibility locally

- **GIVEN** an account belongs to one workspace and has no membership or other contact access in a second workspace
- **WHEN** editors in each workspace search for the account or resolve its contact identifier
- **THEN** the account is selectable in the first workspace and unavailable by search or direct lookup in the second

#### Scenario: External contacts remain distinct from members with matching email

- **GIVEN** a workspace member and an external contact in that workspace share a normalized email address
- **WHEN** an authorized user searches by that address
- **THEN** both contacts are returned as distinct recipients
- **AND** another workspace cannot update the original external contact using its identifier

#### Scenario: An editor may select recipients without managing the directory

- **GIVEN** a workspace uses built-in roles and an editor has no administrative privileges
- **WHEN** the editor opens the contact picker and attempts to change an external contact
- **THEN** selection is allowed and directory modification is denied
- **AND** removing a workspace member from the directory must go through membership management

#### Scenario: EE - Organization search and workspace selection have different scopes

- **GIVEN** an authorized Enterprise administrator searches for an account outside the active workspace
- **WHEN** the administrator searches the organization candidates with no keyword and then with a matching keyword
- **THEN** the empty search returns no candidates and the targeted search can find the account
- **AND** adding the platform contact makes it selectable in that workspace without making it a member

#### Scenario: EE - Membership takes precedence over a platform entry

- **GIVEN** the same account is a member in one Enterprise workspace and available only through a platform entry in another
- **WHEN** an administrator inspects that contact in each workspace
- **THEN** the contact has the same identity, appears as a workspace contact where it is a member and as a platform contact in the other workspace

### Requirement: Keep configuration tests and edits separate from active delivery

Testing proposed or saved channel settings SHALL NOT persist test overrides. An edit or deletion SHALL require the correct channel and current configuration version. Successful edits SHALL advance the version. Stale edits SHALL NOT overwrite later changes.

#### Scenario: Test credentials without activating them

- **GIVEN** an administrator has a saved channel and proposes different credentials
- **WHEN** the administrator tests the candidate or tests saved settings with temporary overrides
- **THEN** the test reports the connection outcome without persisting the proposed credentials or advancing the saved version
- **AND** a failed test also leaves the active settings intact

#### Scenario: A stale edit cannot overwrite rotated credentials

- **GIVEN** two administrators open the same channel version and one saves new credentials
- **WHEN** the other administrator tries to test the saved channel, edit it or delete it with the former version
- **THEN** the request fails as stale and preserves the newer configuration
- **AND** after reloading, a valid edit based on the new version can succeed

#### Scenario: Recreating a channel retires its previous identity

- **GIVEN** an administrator deletes a channel and creates another for the same provider
- **WHEN** a caller submits a saved edit for the deleted channel
- **THEN** the original channel is unavailable and the replacement keeps its own settings even if both display the same version number

### Requirement: Select the notification channel for the deployment

Cloud form email delivery SHALL use the workspace email channel. Self-hosted form email delivery SHALL use the deployment mail configuration. Email verification codes SHALL use deployment verification mail independently of the notification channel. A new IM delivery SHALL require a current connected channel, eligible internal contact and effective binding to a synchronized identity.

#### Scenario: A Cloud notification does not fall back to deployment mail

- **GIVEN** a Cloud workspace has no configured notification email channel but deployment verification mail is available
- **WHEN** a new approval attempts email delivery
- **THEN** the workspace sends no notification through the deployment mail account
- **AND** an eligible recipient with an existing active email delivery can still request verification through deployment mail

#### Scenario: New email delivery uses the saved sender

- **GIVEN** a Cloud workspace has changed its email channel sender and credentials
- **WHEN** a new form is prepared for email delivery after the edit
- **THEN** the new notification uses the updated workspace sender and credentials
- **AND** an earlier connection test alone would have left the former sender in effect

#### Scenario: Self-hosted mail depends on deployment configuration

- **GIVEN** a self-hosted deployment has an eligible email recipient
- **WHEN** a new notification is attempted with deployment mail configured and then on a deployment without it
- **THEN** the configured deployment sends through its mail service while the unconfigured one has no available email delivery

#### Scenario: A disconnected channel or missing binding removes only the IM option

- **GIVEN** a visible account contact can receive email but has no usable IM channel, binding or synchronized identity
- **WHEN** an approval attempts both email and IM notification
- **THEN** the contact receives no IM notification and the eligible email delivery can still proceed

#### Scenario: EE - Workspace overrides take precedence over an organization default

- **GIVEN** Enterprise messaging is centrally managed and a contact has a default IM identity and a different workspace override
- **WHEN** two workspaces send approvals to the contact and only one has the override
- **THEN** that workspace targets its override and the other targets the organization default
- **AND** resetting the override makes subsequent deliveries use the default again

#### Scenario: A superseded synchronization cannot overwrite a new channel version

- **GIVEN** a directory synchronization started under an earlier IM configuration and the channel has since changed
- **WHEN** the old run attempts to apply its results
- **THEN** the stale run cannot change current identities or bindings
- **AND** a new synchronization can use the current configuration

### Requirement: Deliver one initial notification round per approval

The first preparation of a V2 form SHALL resolve recipients and attempt eligible delivery channels. Reopening the same approval SHALL reuse its resolved recipients without resending the initial notifications. A workflow SHALL pause when at least one recipient can respond and fail the step when nobody can respond.

#### Scenario: A partial notification failure still permits approval

- **GIVEN** an approval has multiple recipients or an eligible initiator in addition to an email recipient
- **WHEN** one email fails while another notification succeeds or the initiator can respond directly
- **THEN** the workflow pauses for an answer and distinguishes successful and unsuccessful delivery outcomes
- **AND** if all notifications fail and no initiator can answer, the step fails without pausing

#### Scenario: Revisiting a paused approval does not resend earlier notifications

- **GIVEN** a form already has initial delivery outcomes, including a failure
- **WHEN** the workflow revisits that same form
- **THEN** the original recipients and outcomes remain and no second initial notification round is sent, including for the failed attempt

#### Scenario: Card support determines the initial IM message

- **GIVEN** an internal recipient has both a valid IM binding and an email target
- **WHEN** the provider can represent the resolved form as an interactive card or must use a link
- **THEN** a supported card permits a provider action and an unsupported form receives a link with the recipient’s normal authentication requirement
- **AND** if an attempted card send fails, no substitute link is sent for that attempt and the independent email path remains available

### Requirement: Handle provider redelivery without accepting duplicate answers

A provider callback SHALL be accepted only after a valid event can be retained for processing. A repeated event with the same provider and event identity SHALL preserve the original event. A processed event SHALL NOT be applied again. A processing failure SHALL leave the event eligible for retry.

#### Scenario: An invalid or stale callback cannot decide a form

- **GIVEN** a card is awaiting a decision through an enabled webhook
- **WHEN** the provider request has an invalid signature or is outside the accepted freshness window
- **THEN** the callback is rejected and no decision is applied

#### Scenario: An identified event can be retried after dispatch fails

- **GIVEN** a valid event with a provider identifier was received but processing could not be started
- **WHEN** the provider retries the event
- **THEN** the failed delivery has not been acknowledged as accepted and the retry can process the original event without replacing its contents
- **AND** a later repeat of the processed event does not apply the action again

#### Scenario: The absence of an event identifier changes deduplication

- **GIVEN** a provider omits its event identifier or supplies only whitespace
- **WHEN** the same notification arrives twice
- **THEN** each arrival is treated as a separate event and both must still satisfy the single-answer rule for the form

#### Scenario: Failed processing remains retryable

- **GIVEN** an accepted callback cannot finish processing due to a temporary failure
- **WHEN** processing is retried after the failure clears
- **THEN** the failed attempt does not count as completed and the retry can finish
- **AND** subsequent processing of that completed event has no further effect

### Requirement: Revalidate card authorization and preserve the winning response

An IM decision SHALL match the original provider, provider organization, user and binding, and the contact SHALL still be eligible in the form’s workspace. Delivery order SHALL NOT allow a late conflicting decision to replace a committed answer. An identical authorized retry MAY repair missed continuation or card updates without resubmitting.

#### Scenario: Rebinding prevents a delayed card from authorizing an action

- **GIVEN** a recipient received a card and the workspace subsequently removed or replaced the effective binding
- **WHEN** a delayed action from the previous card arrives, even from the same provider user
- **THEN** the old action cannot submit the form because the original binding is no longer effective
- **AND** a loss of contact visibility likewise prevents approval

#### Scenario: A late conflicting decision cannot overwrite the accepted action

- **GIVEN** two eligible recipients act on an approval and the later provider event is processed first
- **WHEN** the earlier event arrives after a different answer was accepted
- **THEN** the recorded recipient, action and inputs remain unchanged and the conflicting event cannot advance the workflow

#### Scenario: A matching redelivery repairs missed continuation

- **GIVEN** an IM response was accepted but the request to continue failed and the owning run is still paused
- **WHEN** the same authorized recipient repeats the same action with the same inputs
- **THEN** continuation can be requested again without recording another answer
- **AND** after the run leaves the paused state a replay may repair card updates but does not request another continuation

#### Scenario: A card update retries the committed decision on the original message

- **GIVEN** a submitted form has multiple previously delivered cards and the provider still matches their organization
- **WHEN** the provider reports an unknown outcome for a card update
- **THEN** a retry targets the same card with the same static representation of the accepted answer
- **AND** an unavailable or mismatched provider does not redirect the update to a different organization or undo the decision
