@apps @web-app-runtime @core @unauthenticated
Feature: Published chat answer failures
  Scenario Outline: A connection lost before the answer starts shows the generic reason in a <app type>
    Given a shared "<app type>" app has been created via API
    When I open the shared app URL
    And the connection drops while I send "connection-drop-marker" to the published chat
    Then the failed answer should show the generic failure reason

    Examples:
      | app type |
      | chatbot  |
      | chatflow |

  Scenario: A failure reported by the server shows the server's reason
    Given a shared "chatbot" app has been created via API
    When I open the shared app URL
    And I send "server-reason-marker" to the published chat
    Then the failed answer should show the reason the server returned
