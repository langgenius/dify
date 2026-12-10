# Workspace Members

## Purpose

Define the observable behavior of workspace member listing and search, member management authorization, email invitations, pending invitation listing and revocation, invitation verification and acceptance, role updates, member removal with resource handover, and multi-step ownership transfer. Workspace creation and lifecycle behavior are owned by [Workspace Lifecycle](../workspace-lifecycle/spec.md); RBAC role and permission behavior is owned by [Workspace RBAC](../workspace-rbac/spec.md). Part of the Spec-Driven Development pilot tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: List, search, and paginate workspace members

Workspace members SHALL be able to list the full roster or a paginated, filtered roster. Pagination SHALL use `page >= 1`, `limit` 1 through 100 (default 50), and case-insensitive literal name-or-email keyword matching. Results SHALL be deterministic, report `total` and `pending_total`, include legacy and resolved roles, and support a `dataset_operator`-only roster.

#### Scenario: Paginated member search matches name or email literally and reports total and pending counts

- **GIVEN** a workspace with active and pending members whose names and emails contain varied case and punctuation
- **WHEN** a member requests a page with a literal keyword and a valid limit
- **THEN** only members whose name or email contains that keyword case-insensitively are returned in deterministic name-then-account-ID order
- **AND** the response reports the total matching members and the total matching pending members independently of the returned page size

#### Scenario: EE - Member listing resolves localized RBAC roles when RBAC is enabled

- **GIVEN** an Enterprise workspace with RBAC enabled and members assigned localized RBAC roles
- **WHEN** a member lists the roster in a supported display language
- **THEN** each entry contains both the member's legacy role and the member's resolved localized RBAC role list
- **AND** roles for the page are resolved consistently for all displayed members

#### Scenario: Dataset operator listing returns only members with the dataset operator role

- **GIVEN** a workspace containing `dataset_operator` members and members with other roles
- **WHEN** a caller requests the dataset-operator member list
- **THEN** only members whose role is `dataset_operator` are returned

### Requirement: Enforce member management authorization

Operators SHALL NOT add, update, or remove themselves. Without RBAC, only `owner` and `admin` SHALL manage members; an `admin` SHALL NOT remove an `owner`, direct owner updates SHALL be forbidden, and only the owner SHALL transfer ownership. With RBAC, member add/remove SHALL require workspace member-management permission, role update SHALL require workspace role-management permission, and direct operations on the RBAC owner SHALL be forbidden.

#### Scenario: Self-operation is rejected for member updates and removal

- **GIVEN** a workspace member with member-management permission
- **WHEN** the member attempts to add, update, or remove their own membership through a member-management operation
- **THEN** the operation is rejected as a self-operation
- **AND** the membership and role remain unchanged

#### Scenario: Non-privileged members are denied member management and admins cannot remove the owner

- **GIVEN** RBAC is disabled and a workspace contains an owner, an admin, and normal members
- **WHEN** a normal member attempts member management, an admin attempts to remove the owner, or anyone attempts to update the owner directly
- **THEN** each attempt is rejected as forbidden
- **AND** the owner membership and all target memberships remain unchanged

#### Scenario: EE - RBAC-enabled member management enforces workspace member and role permissions

- **GIVEN** an Enterprise workspace with RBAC enabled
- **WHEN** a member without workspace member-management permission attempts to add or remove a member, a member without workspace role-management permission attempts to update a role, or anyone attempts to remove or directly update the RBAC workspace owner
- **THEN** each unauthorized attempt is rejected as forbidden
- **AND** members holding the required permission may perform the corresponding non-owner operation

### Requirement: Invite workspace members with quota and seat enforcement

Invitations SHALL deduplicate canonical emails, reject unavailable roles and policy denials, and use serialized capacity where joined members plus live pending invitations occupy seats. Capacity failure SHALL reject the whole batch. Legacy invitations SHALL create no immediate membership and at most one live link per email/workspace; delivery failure SHALL discard only the new link. RBAC invitations SHALL join immediately with the requested RBAC role. Outcomes SHALL be per email.

#### Scenario: Batch invitation deduplicates canonical emails and reports per-email outcomes

- **GIVEN** a batch containing equivalent email addresses that differ only by canonical email normalization, plus one existing member and one deliverable new email
- **WHEN** a permitted member submits the batch invitation
- **THEN** canonical duplicates are collapsed to one invitation outcome
- **AND** the response reports each distinct email as `success` with an activation link, `already_member`, or `failed` without stopping the whole batch for an individual delivery failure
- **AND** an unknown invited email becomes a `pending` account without a personal workspace, while delivery uses the recipient's saved locale, then the request locale, then `en-US`

#### Scenario: Re-inviting a pending email replaces the prior link without consuming an additional seat

- **GIVEN** an email with one live pending invitation in a workspace at or near capacity
- **WHEN** a permitted member re-invites the same email and the new invitation email is accepted for delivery
- **THEN** no additional occupied seat is counted for the resend
- **AND** the newly issued link becomes the only live link for that email in the workspace

#### Scenario: Exceeding member or seat capacity rejects the entire batch without issuing invitations

- **GIVEN** a workspace in which joined members plus live pending invitations leave fewer seats than the number of new invited members in a batch
- **WHEN** a permitted member submits the batch under Cloud plan, workspace-member, or Enterprise licensed-seat capacity
- **THEN** the batch is rejected as exceeding capacity
- **AND** no invitation link, pending account, membership, or delivery is created for any email in that batch

#### Scenario: Delivery failure discards the new link and preserves any prior valid link

- **GIVEN** an email with an existing live invitation link and a re-invitation whose delivery cannot be initiated
- **WHEN** the re-invitation is attempted
- **THEN** the attempted re-invitation fails
- **AND** the newly created link is discarded while the prior live link remains valid

#### Scenario: EE - RBAC-enabled invitation joins the member immediately and assigns the requested RBAC role

- **GIVEN** an Enterprise workspace with RBAC enabled and an invitation for a valid non-owner RBAC role
- **WHEN** the invited email belongs to a new pending account or an active account that is not yet a member
- **THEN** the account is joined immediately with legacy role `normal` and assigned the requested RBAC role
- **AND** an active account invitation reports `already_member` after role assignment rather than issuing a setup link, while a pending account still requires setup

### Requirement: List and revoke pending workspace invitations

Listing pending invitations SHALL require member-add permission, match the active workspace, and return only live invitations for non-members whose current email still matches. Revocation SHALL require member-remove permission and active-workspace match, invalidate live links, remove only legacy `pending` memberships, free the reserved seat, and fail as not found when no live link or pending membership exists.

#### Scenario: Pending invitation list excludes already-joined members and stale emails

- **GIVEN** live invitation records for a recipient who later joined the workspace and a recipient whose account email changed after the invitation
- **WHEN** a permitted member lists pending invitations for the active workspace
- **THEN** neither the joined recipient nor the stale-email invitation is returned
- **AND** only live invitations for non-members at their current email remain listed

#### Executable Scenario

```gherkin
@workspace @authenticated @core
Feature: Invite and revoke a pending workspace member

  Scenario: Invite a disposable member by email, confirm reload persistence, and revoke the pending invitation
    Given I am signed in as the default E2E admin
    When I open workspace members settings
    And I invite a disposable email as an "editor"
    Then the invitation link confirmation dialog should be shown
    When I close the invitation confirmation dialog
    Then the invited email should appear as a pending invitation
    When I refresh the current page
    Then the invited email should still appear as a pending invitation
    When I revoke the pending invitation for the invited email
    Then the invited email should no longer appear as a pending invitation
    When I refresh the current page
    Then the invited email should not appear as a pending invitation
```

#### Scenario: Revoking a nonexistent pending invitation fails as not found

- **GIVEN** an email with neither a live invitation link nor a pending membership in the active workspace
- **WHEN** a permitted member attempts to revoke that email's pending invitation
- **THEN** the revocation fails as not found
- **AND** active memberships and other invitations remain unchanged

### Requirement: Verify and accept workspace invitations

Invitation checks SHALL return fresh validity metadata or `is_valid: false` and enforce invite policy. Acceptance SHALL reject session mismatch, suspended domains, frozen accounts, and incomplete required setup. Under serialized capacity admission, acceptance SHALL re-verify the token, preserve it when capacity is full, activate account and membership as current on success, synchronize access, and retire the token; revoked, superseded, or membership-consumed tokens SHALL NOT re-grant access.

#### Scenario: Checking a valid invitation reports setup requirement and whether the active session matches

- **GIVEN** a live invitation token for a pending or active account and a workspace that permits invitations
- **WHEN** a caller checks the invitation with no signed-in session, a matching signed-in account, or a different signed-in account
- **THEN** the response identifies the workspace and invited email, reports account status and whether setup is required, and accurately reports whether the current session is the invited account
- **AND** the metadata is evaluated freshly rather than served as a stale cached validity result

#### Scenario: Accepting a pending-account invitation activates the account, grants membership, and retires the token

- **GIVEN** a pending invited account with complete setup fields and a live invitation token
- **WHEN** the invited account accepts the invitation and the workspace has capacity
- **THEN** the account becomes active, membership is granted in the invited role, the joined workspace becomes current, member access is synchronized, and the token is retired
- **AND** replaying the same token is rejected

#### Scenario: Mismatched signed-in session, suspended domain, or frozen account is rejected without consuming the token

- **GIVEN** a live invitation token and a recipient whose email domain is suspended or whose account is frozen, or a browser signed in as a different account
- **WHEN** acceptance is attempted
- **THEN** acceptance is rejected for the corresponding eligibility or session mismatch
- **AND** no membership is granted and the token remains available for an eligible retry

#### Scenario: Accepting when the workspace is at member capacity fails while keeping the invitation link valid for retry

- **GIVEN** a live invitation token for a workspace that has reached member or licensed-seat capacity
- **WHEN** the invited account attempts acceptance
- **THEN** acceptance fails because the workspace is full
- **AND** the token is not retired, so acceptance can succeed after capacity becomes available

#### Scenario: Revoked or superseded invitation link is rejected during acceptance

- **GIVEN** an invitation link that was explicitly revoked, superseded by a newer live link, or already used to restore a membership that was later removed
- **WHEN** acceptance is attempted with that link
- **THEN** acceptance is rejected as invalid
- **AND** no membership is created or restored

### Requirement: Update member roles, remove members with resource handover, and support Enterprise member joins

Role updates SHALL reject invalid, disabled, redundant, non-member, and unauthorized owner changes; only the current owner SHALL assign `owner`. Removal SHALL revoke workspace invitations, delete membership, transfer maintained Apps, Datasets, and KnowledgeFS resources to the workspace owner, preserve other account state, and support idempotent external cleanup replay. Enterprise internal joins SHALL validate workspace, account email, and non-owner role and synchronize access for active joins.

#### Scenario: Updating a member's role changes permissions and rejects redundant or invalid roles

- **GIVEN** a workspace member with a current valid role
- **WHEN** a permitted operator assigns a different enabled non-owner role, repeats the same role, supplies an invalid or disabled role, targets a non-member, or attempts owner modification without authority
- **THEN** the valid different-role assignment updates the member's permissions
- **AND** each redundant, invalid, non-member, or unauthorized owner change is rejected without changing the existing role

#### Scenario: EE - RBAC role update synchronizes the corresponding built-in role

- **GIVEN** an Enterprise workspace with RBAC enabled and a member assigned a non-owner legacy role
- **WHEN** a permitted operator updates that member to a different non-owner legacy role
- **THEN** the corresponding built-in RBAC role is synchronized before the member role update completes

#### Scenario: Removing a member transfers maintained resources to the workspace owner and revokes workspace-scoped invitations

- **GIVEN** a member who maintains Apps, Datasets, and KnowledgeFS resources and has pending invitations or active memberships in other workspaces
- **WHEN** a permitted operator removes the member from the active workspace
- **THEN** all pending invitations for that account in the active workspace are revoked before the membership is deleted
- **AND** maintained resource ownership transfers to the workspace owner while the account, its other workspace memberships, and its invitations outside the workspace remain intact

#### Scenario: EE - Member removal cleans up external Enterprise and RBAC bindings and supports idempotent retry

- **GIVEN** an Enterprise workspace with RBAC bindings or external Enterprise access state for a removed member
- **WHEN** local member removal succeeds but external cleanup must be retried, or the same removal operation is replayed after the membership is already gone
- **THEN** external Enterprise and RBAC bindings are cleaned up without recreating membership
- **AND** replay remains idempotent rather than reporting the already-removed member as an active workspace member

#### Scenario: EE - Enterprise internal member join rejects owner role and email mismatch

- **GIVEN** an Enterprise internal member-join request for an existing account and an active workspace
- **WHEN** the request supplies the `owner` role, names a missing or archived workspace, or supplies an email different from the account's current email
- **THEN** the join is rejected without changing membership
- **AND** a valid non-owner join adds or updates membership and triggers RBAC access synchronization for a newly joined active member

### Requirement: Transfer workspace ownership with verified email confirmation

Ownership transfer SHALL require the owner-transfer feature and current owner. Confirmation SHALL enforce send limits and cooldown, issue a localized 6-digit code and challenge token. Verification SHALL enforce a 5-failure lockout, validate owner email and token, and issue a single-use transfer token. Execution SHALL atomically promote the target and demote the prior owner, converge RBAC ownership when enabled, and notify both parties.

#### Scenario: Successful three-step ownership transfer promotes target, demotes previous owner, and notifies both

- **GIVEN** a current workspace owner, another active workspace member, and an enabled owner-transfer feature
- **WHEN** the owner sends the confirmation code, verifies it successfully, and executes the transfer with the verified token
- **THEN** the target member becomes `owner`, the prior owner becomes `normal`, and the change is atomic
- **AND** the verified token cannot be replayed and both the old and new owners receive transfer notifications

#### Scenario: Confirmation send rate limit and verification failure lockout reject excessive attempts

- **GIVEN** an owner-transfer confirmation flow
- **WHEN** sends from the same IP exceed the send rate limit, the same owner email is still within its 1-minute cooldown, or five verification attempts fail for that email
- **THEN** the excessive send or further verification is rejected as rate-limited or locked out
- **AND** a successful verification resets the failure count for subsequent use

#### Scenario: Transfer rejects non-owner callers, self-transfer, invalid tokens, and non-members

- **GIVEN** a workspace with an owner, a non-owner privileged member, and an account outside the workspace
- **WHEN** a non-owner starts or executes transfer, the owner targets themselves, the token is invalid or bound to another email, or the target is not a workspace member
- **THEN** the transfer is rejected without changing workspace ownership
- **AND** invalid or consumed transfer tokens cannot be reused

#### Scenario: EE - Ownership transfer converges RBAC owner role and falls back previous owner to no access when no roles remain

- **GIVEN** an Enterprise workspace with RBAC enabled and a previous owner whose only RBAC role is owner
- **WHEN** verified ownership transfer completes
- **THEN** the new owner receives the RBAC owner role and the previous owner loses it
- **AND** if the previous owner has no remaining RBAC role, the previous owner converges to `no_access`; otherwise their remaining roles are preserved
