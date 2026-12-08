@apps @chatflow @web-app-runtime @core @fake-model @container-answer-streaming @unauthenticated
Feature: Live replies from repeated Chatflow Answers
  # spec: webapp-runtime-and-conversations/loop-and-iteration-replies-stream-in-order
  Scenario Outline: A published <container> streams each reply before its producer finishes
    Given a published Chatflow repeats an Answer in a "<container>" with a controlled streaming model
    When I open the shared app URL
    And I send "container-stream" to the published Chatflow
    Then each round should display its first selected token before its producer finishes
    And all three replies should appear once in order before the final Answer and workflow completion

    Examples:
      | container |
      | Loop      |
      | Iteration |
