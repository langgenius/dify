@workspace @authenticated @core
Feature: Invite and revoke a pending workspace member

  # spec: workspace-members/revoking-a-pending-invitation-removes-it-and-persists-across-reloads
  Scenario: Invite a disposable member by email, confirm reload persistence, and revoke the pending invitation
    Given I am signed in as the default E2E admin
    When I open workspace members settings
    And I invite a disposable email as an "editor"
    Then the invitation link confirmation dialog should be shown
    When I close the invitation confirmation dialog
    Then the invited email should appear as a pending invitation
    When I refresh the current page
    Then the invited email should appear as a pending invitation
    When I revoke the pending invitation for the invited email
    Then the invited email should not appear as a pending invitation
    When I refresh the current page
    Then the invited email should not appear as a pending invitation
