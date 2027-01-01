# Human Input V2 Forms and Recipient Verification

## Purpose

Define V2 form presentation, public email verification, signed-in recipients, attachments and the decision that releases a paused run. [Workflow execution](../workflow-execution/spec.md) covers continuation of the graph. [Classic forms](../human-input-classic-forms/spec.md) use their own recipient links and upload grants.

## Requirements

### Requirement: Present the frozen form to an eligible recipient

An active V2 delivery SHALL show the task as resolved when the form was prepared. A read MAY refresh expiring file links without changing that content. The displayed and enforced deadline SHALL be the earlier of form expiration and global timeout. A denied read SHALL NOT disclose form data or count as a view.

#### Scenario: An email recipient can read before requesting a code

- **GIVEN** a waiting form was delivered to an eligible email recipient using email verification
- **WHEN** the recipient opens the public link without a login session or verification code
- **THEN** the page shows the rendered task, inputs, resolved defaults, actions and earlier deadline
- **AND** reading records a view but neither sends a code nor accepts an answer

#### Scenario: Reopening refreshes file access without rewriting the task

- **GIVEN** a resolved form contains file links and its workflow draft has since changed
- **WHEN** an authorized recipient reopens the active form
- **THEN** the recipient sees the original resolved content with refreshed links for the same files and no later draft edits

#### Scenario: The earlier deadline governs every view

- **GIVEN** a waiting form has different node and global deadlines
- **WHEN** a permitted recipient opens the form at or after the earlier deadline
- **THEN** the form is unavailable as expired even if the other deadline is in the future
- **AND** the denied read does not add a successful view

### Requirement: Match delivery authentication to the current recipient

Public email access SHALL require an email-verification delivery and its matching address. A linked external contact SHALL still exist with that identity and address. An account contact SHALL use Console sign-in and retain access to the addressed contact in the form’s workspace. A Web App end-user delivery SHALL require the corresponding app and end user.

#### Scenario: A public link does not replace a signed-in delivery

- **GIVEN** a recipient holds a Console or Web App delivery link
- **WHEN** the recipient tries to read the public email form, request an email code or obtain a public upload grant with that link
- **THEN** the public flow grants no access and sends no verification email

#### Scenario: Recreating a contact at the same address does not restore a delivery

- **GIVEN** an external contact has received an email link
- **WHEN** the contact is removed and another contact is created using the original address
- **THEN** the original link remains unavailable and reveals no form data
- **AND** changing the original contact’s address also prevents use of the old link

#### Scenario: Console checks the recipient in the form’s workspace

- **GIVEN** an account contact receives a Console form and the intended user currently has another workspace open
- **WHEN** the user signs in and opens the link
- **THEN** the form is available if that account is still the addressed contact in the form’s workspace
- **AND** a different signed-in account sees no form and an anonymous visitor must sign in

#### Scenario: EE - An account contact can retain platform access after leaving a workspace

- **GIVEN** the intended account no longer belongs to the Enterprise workspace but remains available there as a platform contact
- **WHEN** the signed-in user opens the Console delivery
- **THEN** the same contact remains eligible
- **AND** after the platform contact also becomes unavailable the link no longer grants access

#### Scenario: Web App delivery is bound to its end user

- **GIVEN** a Web App initiator has an active V2 form
- **WHEN** another end user or a caller for another app attempts to use that delivery
- **THEN** the form is not found for that caller and the original app and end user can still respond

### Requirement: Request a verification code separately from a form read

A public access request SHALL send a six-digit code to the email address recorded for the eligible delivery. The response SHALL give the caller a challenge, remaining lifetime and resend delay without the code. The message SHALL omit both the form and challenge tokens. A request SHALL NOT submit the form.

#### Scenario: An access request sends proof to the delivery address

- **GIVEN** an eligible email delivery is still active and verification mail is available
- **WHEN** the recipient requests a code without specifying a language
- **THEN** the registered delivery address receives a code in the default English message without form or challenge tokens
- **AND** the page receives the challenge and timing information without the code and the task remains unanswered

#### Scenario: A throttled access request sends no extra message

- **GIVEN** a recipient has reached the sending limit
- **WHEN** the recipient requests another code before the limit clears
- **THEN** the request reports a waiting period and no additional email is sent

#### Scenario: An unsuccessful send provides no usable challenge

- **GIVEN** the recipient is eligible but delivery of the verification email fails
- **WHEN** the recipient requests access
- **THEN** no usable challenge is returned and the failed send does not invalidate another valid challenge
- **AND** if sending finishes only after the new challenge has expired the caller likewise receives no usable challenge

### Requirement: Verify the challenge and current recipient before accepting an email answer

Email submission SHALL require the challenge and matching code for the same delivery. The challenge SHALL expire after ten minutes or five failed code attempts. The form deadline, recipient identity and current delivery authorization SHALL still apply independently of email proof.

#### Scenario: Missing proof does not spend a code attempt

- **GIVEN** a public recipient has a live challenge
- **WHEN** the recipient submits without the required proof
- **THEN** the answer is rejected without using a guess or changing the waiting form
- **AND** a valid submission with matching proof remains possible

#### Scenario: A correct code cannot recover an exhausted or expired challenge

- **GIVEN** a recipient has a challenge for a waiting form
- **WHEN** the recipient enters five incorrect codes or waits until the challenge expires and then supplies the correct code
- **THEN** the old challenge cannot authorize an answer
- **AND** the recipient needs a fresh challenge while the form is still open

#### Scenario: Proof is bound to the intended recipient and delivery

- **GIVEN** two email deliveries have independent challenges
- **WHEN** a recipient presents one challenge for the other delivery or uses previously issued proof after the external contact’s address changes
- **THEN** the answer is refused and neither a different delivery nor an earlier address authorizes the submission

#### Scenario: A valid challenge cannot extend a form deadline

- **GIVEN** the challenge is still valid but the form reaches its earlier deadline
- **WHEN** the recipient submits the correct code with an otherwise valid answer
- **THEN** the form is expired and no answer or workflow continuation is accepted

### Requirement: Issue and recheck V2 public attachment grants

An eligible public email recipient SHALL be able to obtain an upload grant without first submitting email proof. The grant SHALL expire at the earlier form deadline. Every upload SHALL recheck the delivery, form and file owner. An upload grant SHALL NOT authorize an answer or count as a form view.

#### Scenario: Attach a file before email verification

- **GIVEN** a public form allows the attachment and the original initiator remains available
- **WHEN** the recipient requests an upload grant and uploads a local file or imports a remote one
- **THEN** the grant shows the earlier form deadline and the resulting file is attributed to the original initiator
- **AND** neither operation records a page read or removes the requirement to verify the answer

#### Scenario: An invalid or obsolete grant cannot upload files

- **GIVEN** a recipient has an earlier upload grant
- **WHEN** the recipient presents an altered, expired or classic grant, or uses a valid grant after its form closes or delivery loses authorization
- **THEN** the V2 attachment upload is refused and the recipient receives no usable new file reference

#### Scenario: Only an accepted attachment is restored to its run

- **GIVEN** a recipient uploaded a file and included it in a valid answer
- **WHEN** the workflow resumes after accepting that answer
- **THEN** the owning run can recover the submitted file
- **AND** a file without an accepted submission or a reference belonging to a different run does not grant that access

### Requirement: Settle the waiting form before continuing its run

A runtime answer SHALL require a valid action and fields, an authorized recipient, a waiting form and its own active workflow pause. Only the first accepted response SHALL determine the recorded action, inputs and submitting delivery. Successful acceptance SHALL request resumption of the original run. Updating messaging cards SHALL be independent of acceptance.

#### Scenario: The run must reach its active pause

- **GIVEN** the recipient has received a form while the workflow is still running toward the pause
- **WHEN** the recipient submits before the pause becomes active
- **THEN** the workflow is reported as not ready and the form has no accepted answer
- **AND** a valid retry after the pause becomes active can be accepted, while a stopped run rejects submission as expired

#### Scenario: Invalid fields do not record a successful decision

- **GIVEN** an eligible recipient has satisfied the delivery’s authentication requirement
- **WHEN** the recipient submits an unrecognized action or invalid form fields
- **THEN** the decision is rejected without a successful submission record or a request to continue the run
- **AND** an email recipient can correct the fields and retry with the same still-valid proof

#### Scenario: Two eligible responses cannot settle one form twice

- **GIVEN** two recipients can answer the same paused form, or a public recipient has two valid challenges
- **WHEN** the responders submit competing valid answers
- **THEN** only one action and its inputs and submitting delivery are accepted
- **AND** the losing or repeated submission cannot replace that answer or advance the run again

#### Scenario: Messaging update failure does not undo acceptance

- **GIVEN** an otherwise valid response settles a form with outstanding messaging cards
- **WHEN** updating those cards fails
- **THEN** the response remains recorded and the original workflow is still asked to continue

### Requirement: Keep verification history consistent with the outcome

Failed email verification SHALL record the reason without the code or challenge token. Successful email verification and the accepted answer SHALL appear together. If the success record cannot be saved, the form SHALL remain unanswered and the recipient SHALL be able to retry with proof that is still valid.

#### Scenario: A rejected proof records the failure without exposing the code

- **GIVEN** a recipient has a live challenge
- **WHEN** the recipient supplies an incorrect code
- **THEN** the answer is rejected and the verification history records the failed attempt for that recipient without the code or challenge token

#### Scenario: An unavailable success history prevents a partial submission

- **GIVEN** the form is waiting at its active pause and the recipient provides valid email proof
- **WHEN** the verification success cannot be recorded
- **THEN** the answer remains uncommitted, no successful verification is shown and no continuation is requested
- **AND** once recording is available again the recipient can retry with the same still-valid proof and complete the decision
