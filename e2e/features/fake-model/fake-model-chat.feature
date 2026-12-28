@apps @web-app-runtime @fake-model @unauthenticated
Feature: Chat answered by a scripted fake model
  Scenario: A published Chatbot streams the answer the fake model scripted
    Given the fake model answers "fake-model-greeting" with "Scripted answer from the fake model."
    And a Chatbot backed by the fake model has been published
    When I open the shared app URL
    And I ask the published Chatbot "fake-model-greeting"
    Then the published Chatbot should answer "Scripted answer from the fake model."

  Scenario: A published Chatbot reports a model failure
    Given the fake model fails "fake-model-outage" with "Scripted upstream outage."
    And a Chatbot backed by the fake model has been published
    When I open the shared app URL
    And I ask the published Chatbot "fake-model-outage"
    Then the published Chatbot answer should fail
