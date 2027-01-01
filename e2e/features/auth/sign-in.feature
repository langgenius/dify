@auth @smoke @core @unauthenticated
Feature: Sign in

  # spec: console-account/existing-member-signs-in-with-a-password
  Scenario: Sign in with valid credentials and reach the console home
    Given I am not signed in
    When I open the sign-in page
    And I sign in as the default E2E admin
    Then I should be on the console home
