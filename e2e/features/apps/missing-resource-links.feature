@apps @authenticated @core
Feature: Links to resources that no longer exist
  Scenario Outline: Opening the <page> page of a missing <resource> returns to its list
    Given I am signed in as the default E2E admin
    When I open the "<page>" page of a missing "<resource>"
    Then I should be back on the "<resource>" list

    Examples:
      | resource       | page          |
      | app            | overview      |
      | app            | configuration |
      | app            | workflow      |
      | app            | logs          |
      | knowledge base | documents     |
      | knowledge base | hitTesting    |
      | knowledge base | settings      |
