@workspace @authenticated @core
Feature: Rename active workspace

  # spec: workspace-lifecycle/renaming-the-active-workspace-persists-the-updated-name
  Scenario: Rename the active workspace and verify persistence
    Given I am signed in as the default E2E admin
    When I open workspace members settings
    And I rename the active workspace to a new disposable E2E name
    Then the active workspace name should persist after reopening workspace members settings
