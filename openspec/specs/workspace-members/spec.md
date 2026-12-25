# Workspace Members

## Purpose

Define the observable behavior of workspace member listing, member management permissions, email invitations, pending invitation revocation, invitation acceptance, role changes, member removal, and ownership transfer. Workspace creation and lifecycle are specified in [Workspace Lifecycle](../workspace-lifecycle/spec.md), and custom RBAC in [Workspace RBAC](../workspace-rbac/spec.md). Tracked in https://github.com/langgenius/dify/issues/47602.

## Requirements

### Requirement: List, search, and paginate workspace members

Workspace members SHALL be able to list either the full roster or a paginated page (1-based page, 1 to 100 items per page, default 50) filtered by case-insensitive literal substring match on name or email. Results SHALL be ordered deterministically by name then account ID, report total matching members and total pending members, and support listing `dataset_operator` members specifically.

#### Scenario: Paginated search filters literally and reports accurate totals

- **GIVEN** a workspace with active and pending members whose names and emails contain mixed case and punctuation
- **WHEN** a member requests a page with a search keyword
- **THEN** matching members are returned in deterministic name-then-ID order, alongside the full matching count and pending count

#### Scenario: EE - Member list resolves localized RBAC roles when RBAC is enabled

- **GIVEN** an Enterprise workspace with RBAC enabled
- **WHEN** a member lists the workspace roster in a supported language
- **THEN** each entry includes both the legacy role and the member's localized RBAC roles

#### Scenario: Dataset-operator listing returns only dataset operators

- **GIVEN** a workspace with `dataset_operator` members and members in other roles
- **WHEN** a caller lists dataset operators
- **THEN** only members with the `dataset_operator` role are returned

### Requirement: Report workspace seat availability

Full and paginated workspace rosters SHALL report each member's seat status in the selected workspace separately from account status. Disabling a seat SHALL NOT hide the member, change their roles, or count them as pending.

#### Scenario: Distinguish seat availability from account status

- **GIVEN** an active account with a disabled seat in one workspace and an active seat in another
- **WHEN** an authorized member lists or searches the roster in each workspace
- **THEN** each roster reports its own seat status and the same active account status
- **AND** a new listing after seat restoration reports the restored seat as active

### Requirement: Authorize member management operations

No member SHALL add, update, or remove themselves. Without RBAC, only `owner` and `admin` SHALL manage members, an `admin` SHALL NOT remove the `owner`, and nobody SHALL modify the `owner` role directly. With RBAC enabled, adding or removing members SHALL require workspace member-management permission, changing roles SHALL require workspace role-management permission, and direct operations on the RBAC owner SHALL be forbidden.

#### Scenario: Self-operation is always rejected

- **GIVEN** a member with member-management permission
- **WHEN** they attempt to add, update, or remove themselves
- **THEN** the operation is rejected and their membership is unchanged

#### Scenario: Legacy role rules restrict member management and protect the owner

- **GIVEN** RBAC is disabled in a workspace with an owner, an admin, and normal members
- **WHEN** a normal member attempts member management, an admin attempts to remove the owner, or anyone attempts to edit the owner's role directly
- **THEN** each request is rejected as forbidden

#### Scenario: EE - RBAC enforces member-management and role-management permissions

- **GIVEN** an Enterprise workspace with RBAC enabled
- **WHEN** a member without workspace member-management permission tries to add or remove a member, a member without workspace role-management permission tries to change a role, or anyone tries to remove or directly edit the RBAC owner
- **THEN** each request is rejected as forbidden

### Requirement: Invite members by email with quota and seat enforcement

Invitations SHALL collapse duplicate canonical emails within a batch, reject invalid or disabled roles (`owner` without RBAC, or `dataset_operator` when disabled), enforce workspace invite policy, and check seat capacity atomically (occupied seats = joined members + live pending invitations). If a batch exceeds capacity, the entire batch SHALL be rejected without issuing any invitation.

#### Scenario: Batch invitation deduplicates emails and reports per-email outcomes

- **GIVEN** a batch containing canonically equivalent duplicate emails, an existing member, and a new email
- **WHEN** an authorized member sends the batch
- **THEN** canonical duplicates produce a single invitation, unknown emails create a pending account without a personal workspace, and each email is reported as `success` (with an activation link), `already_member`, or `failed`
- **AND** invitation emails select the recipient's saved locale, falling back to the request locale and then `en-US`, and fall back to `en-US` when a non-empty `EMAIL_ENABLED_LOCALES` allowlist excludes the selected locale

#### Scenario: Re-inviting a pending email consumes no extra seat

- **GIVEN** an email with an active pending invitation in a workspace near capacity
- **WHEN** an authorized member re-invites that email and delivery is enqueued
- **THEN** no extra seat is counted and the new link replaces the previous link as the sole live link for that email in the workspace

#### Scenario: Exceeding member or seat capacity rejects the whole batch

- **GIVEN** a workspace where joined members plus pending invitations leave fewer free seats than new invitees in the batch
- **WHEN** an authorized member submits the batch under Cloud plan limits or Enterprise member/seat quotas
- **THEN** the entire batch is rejected and no invitation link or pending account is created

#### Scenario: Failed delivery discards the new link and keeps any earlier link valid

- **GIVEN** an email that already has a live invitation link
- **WHEN** a re-invitation fails to enqueue email delivery
- **THEN** the new link is discarded and the earlier link remains valid

#### Scenario: EE - RBAC-enabled invitation joins the member immediately

- **GIVEN** an Enterprise workspace with RBAC enabled
- **WHEN** an authorized member invites a new pending account or an existing active non-member with a valid RBAC role
- **THEN** the account is added to the workspace immediately with legacy role `normal` and assigned the requested RBAC role
- **AND** an already-active account is reported as `already_member` after role assignment rather than receiving a setup link

### Requirement: List and revoke pending workspace invitations

Listing pending invitations SHALL require member-add permission for the active workspace and return only live invitations for non-members whose current email still matches. Revoking a pending invitation SHALL require member-remove permission for the active workspace, invalidate live links, remove any legacy pending membership without touching active members, and release the reserved seat.

#### Scenario: Pending invitation list omits joined members and changed emails

- **GIVEN** live invitation links where one recipient already joined and another changed their account email
- **WHEN** an authorized member lists pending invitations
- **THEN** neither entry is returned

#### Scenario: Revoking a pending invitation removes it and persists across reloads

- **GIVEN** an authorized member has invited an email as a pending workspace member
- **WHEN** the member revokes that pending invitation
- **THEN** the pending invitation is invalidated, removed from the pending list across reloads, and releases the reserved seat

#### Scenario: Revoking a nonexistent pending invitation fails as not found

- **GIVEN** an email with neither a live invitation link nor a pending membership in the workspace
- **WHEN** an authorized member attempts to revoke it
- **THEN** the request fails as not found and active memberships are unaffected

### Requirement: Verify and accept workspace invitations

Checking an invitation SHALL return uncached validity details (workspace, email, account status, setup requirement, and whether the current session matches) or report the invitation as invalid. Accepting an invitation SHALL reject mismatched signed-in sessions, suspended email domains, frozen accounts, incomplete required setup, and revoked or superseded links.

#### Scenario: Checking an invitation reflects current validity and session match

- **GIVEN** a live invitation link for a workspace that allows invitations
- **WHEN** a caller checks the link while signed out, signed in as the invited account, or signed in as another account
- **THEN** the response reports the workspace, email, setup requirement, and whether the active session matches the invited account

#### Scenario: Accepting a pending-account invitation activates the account and retires the link

- **GIVEN** a pending invited account with valid setup details (name, language, timezone) and a live invitation link
- **WHEN** the invitee accepts the invitation while the workspace has capacity
- **THEN** the account becomes active, membership is created as the current workspace, access is synchronized, and the link is retired so it cannot be replayed

#### Scenario: Mismatched session, suspended domain, or frozen account fails without consuming the link

- **GIVEN** a live invitation link and a signed-in session for a different account, a suspended email domain, or a frozen account
- **WHEN** acceptance is attempted
- **THEN** acceptance is rejected and the link remains unconsumed

#### Scenario: Workspace-full acceptance fails while keeping the link valid for retry

- **GIVEN** a live invitation link for a workspace that has reached member or seat capacity
- **WHEN** the invitee attempts to accept
- **THEN** acceptance is rejected as full and the link remains valid so acceptance can succeed once capacity frees up

#### Scenario: Revoked, superseded, or previously consumed links cannot grant membership

- **GIVEN** an invitation link that was revoked, replaced by a resend, or already used to restore a membership that was later removed
- **WHEN** acceptance is attempted with that link
- **THEN** acceptance is rejected and no membership is created

### Requirement: Update member roles

Role updates SHALL reject invalid or disabled roles, non-members, redundant same-role assignments, and unauthorized owner changes. Only the current workspace owner SHALL assign the `owner` role.

#### Scenario: Valid role update changes member role and rejects invalid changes

- **GIVEN** a workspace member with an existing non-owner role
- **WHEN** an authorized operator assigns a different enabled non-owner role versus repeating the same role, supplying an invalid/disabled role, or targeting a non-member
- **THEN** the valid change updates the member's role, while each invalid or redundant request is rejected

#### Scenario: EE - Role update synchronizes the built-in RBAC role

- **GIVEN** an Enterprise workspace with RBAC enabled
- **WHEN** an authorized operator changes a member's non-owner legacy role
- **THEN** the member's corresponding built-in RBAC role is updated accordingly

### Requirement: Remove workspace members and hand over maintained resources

Removing a member SHALL revoke all pending invitations for that account in the workspace, delete the membership, transfer the member's maintained Apps, Datasets, and KnowledgeFS resources to the workspace owner, and keep the account and its memberships in other workspaces intact.

#### Scenario: Removing a member hands over resources and revokes workspace invitations

- **GIVEN** a member who maintains Apps, Datasets, and KnowledgeFS resources and also belongs to another workspace
- **WHEN** an authorized operator removes them from the active workspace
- **THEN** their pending invitations in the active workspace are revoked, their membership is deleted, their maintained resources transfer to the workspace owner, and their account and other workspace memberships stay intact

#### Scenario: EE - Member removal cleans up external Enterprise and RBAC bindings idempotently

- **GIVEN** an Enterprise workspace where local membership was removed but external Enterprise or RBAC binding cleanup failed
- **WHEN** member removal is retried
- **THEN** external Enterprise and RBAC bindings are cleaned up idempotently without recreating membership

### Requirement: Replace one released Cloud member seat

In Cloud, removing an active non-owner member with an active account from an active workspace SHALL transfer their seat to the highest-ranked disabled non-owner with an active account, if any. Removal and restoration SHALL succeed or fail together and serialize with plan adjustments and invitation acceptance. Restoration SHALL change only seat availability while preserving role and permissions.

#### Scenario: Backfill one disabled member by recency and account ID order

- **GIVEN** an active Cloud workspace with multiple disabled non-owner memberships
- **WHEN** an authorized operator removes an active non-owner member with an active account
- **THEN** the owner and remaining active memberships stay active, and at most one disabled non-owner membership with an active account is restored, ordered by most recent account activity (missing activity last) and then ascending account ID
- **AND** only the restored member's seat availability changes while their role and permissions remain preserved

#### Scenario: Do not backfill on ineligible removal or no eligible candidate

- **WHEN** a disabled membership or non-active account is removed, or no eligible disabled active-account candidate exists
- **THEN** no disabled member is restored

#### Scenario: Transfer a seat without a new admission check

- **GIVEN** a plan upgrade has restored some members and one eligible disabled member remains
- **WHEN** an authorized operator removes an active non-owner member while subscription information is unavailable
- **THEN** the remaining candidate becomes active and the workspace keeps its post-upgrade active count

#### Scenario: Failed removal or duplicate request does not restore an extra member

- **WHEN** member removal or seat restoration fails, or a duplicate removal request arrives for an already-removed member
- **THEN** failed operations commit neither removal nor restoration, and duplicate requests do not restore an additional member

### Requirement: Support Enterprise internal member joins

Enterprise internal member joins SHALL add or update an existing account in an active workspace, rejecting the `owner` role, missing or archived workspaces, and email mismatches.

#### Scenario: EE - Enterprise internal join validates target and syncs active member access

- **GIVEN** an Enterprise internal member-join request
- **WHEN** the request specifies the `owner` role, a missing/archived workspace, or an email that does not match the account, versus a valid non-owner role
- **THEN** invalid requests are rejected, while a valid join updates membership and triggers RBAC access sync for newly joined active members

### Requirement: Transfer workspace ownership with email verification

Ownership transfer SHALL require the owner-transfer feature and the current workspace owner, using a three-step email verification flow (send 6-digit code -> verify code -> execute transfer) with rate limits and atomic role swap.

#### Scenario: Verified three-step ownership transfer swaps roles and notifies both owners

- **GIVEN** the current workspace owner, another active workspace member, and an enabled owner-transfer feature
- **WHEN** the owner requests a confirmation code, verifies it, and executes the transfer with the returned single-use token
- **THEN** the target becomes `owner`, the former owner becomes `normal` atomically, the token is invalidated, and both parties receive email notifications

#### Scenario: Rate limits and failure lockouts guard confirmation and verification

- **GIVEN** an owner-transfer flow
- **WHEN** IP send limits are exceeded, the owner requests another code within the 1-minute cooldown, or five verification attempts fail
- **THEN** further sends or verification attempts are rejected until the limit expires, and a valid verification resets the failure counter

#### Scenario: Invalid callers, self-transfer, bad tokens, and non-members are rejected

- **GIVEN** a workspace with an owner, another member, and a non-member account
- **WHEN** a non-owner initiates or executes transfer, the owner targets themselves, the token is invalid or bound to another email, or the target is not a workspace member
- **THEN** the transfer is rejected without changing ownership

#### Scenario: EE - Ownership transfer updates RBAC owner assignment

- **GIVEN** an Enterprise workspace with RBAC enabled
- **WHEN** ownership transfer completes
- **THEN** the new owner receives the RBAC owner role and the former owner loses it
- **AND** if the former owner has no other RBAC roles left, they fall back to the no-access role; otherwise their remaining roles are kept
