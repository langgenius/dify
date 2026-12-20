@apps @web-app-runtime @core @unauthenticated
Feature: Published chat answer failures
  # spec: webapp-runtime-and-conversations/connection-lost-before-the-answer-starts-shows-the-generic-failure-reason
  Scenario Outline: A connection lost before the answer starts shows the generic reason in a <app type>
    Given a shared "<app type>" app has been created via API
    When I open the shared app URL
    And the connection drops while I send "connection-drop-marker" to the published chat
    Then the failed answer should show the generic failure reason

    Examples:
      | app type |
      | chatbot  |
      | chatflow |

  # spec: webapp-runtime-and-conversations/server-reported-chat-failure-displays-the-server-s-reason
  Scenario: A failure reported by the server shows the server's reason
    Given a shared "chatflow" app has been created via API
    When I open the shared app URL
    And I send "before-deletion-marker" to the published chat
    Then the published Chatflow should answer "Echo: before-deletion-marker"
    When the conversation is deleted in another tab
    And I send "after-deletion-marker" to the published chat
    Then the failed answer should show the reason the server returned
