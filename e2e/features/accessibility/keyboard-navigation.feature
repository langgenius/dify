@accessibility @keyboard @browser-smoke
Feature: Keyboard navigation

  @authenticated
  # spec: console-accessibility/skip-the-navigation
  Scenario: Skip repeated navigation and move focus to the main content
    Given I am signed in as the default E2E admin
    When I open the default console entry
    Then I should be on the console home
    When I focus and activate the skip navigation link with the keyboard
    Then tabbing next should move keyboard focus into the console main content

  @unauthenticated
  # spec: console-accessibility/enter-the-console-by-keyboard
  Scenario: Sign in by following the form tab order
    Given I am not signed in
    When I open the sign-in page
    And I complete the sign-in form using only the keyboard
    Then I should be on the console home

  @authenticated
  # spec: console-accessibility/dismiss-the-account-menu
  Scenario: Closing the account menu restores focus to its trigger
    Given I am signed in as the default E2E admin
    When I open the apps console
    And I open and close the account menu using the keyboard
    Then the account menu trigger should regain keyboard focus

  @authenticated
  # spec: console-accessibility/dismiss-the-create-app-menu
  Scenario: Closing the create app menu restores focus to its trigger
    Given I am signed in as the default E2E admin
    When I open the apps console
    And I open and close the create app menu using the keyboard
    Then the create app menu trigger should regain keyboard focus
