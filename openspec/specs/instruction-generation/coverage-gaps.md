# Coverage gaps: instruction-generation

These scenarios have no linked test in this repository. The notes identify the missing assertions.

| Scenario                           | Status   | Note                                                                             |
| ---------------------------------- | -------- | -------------------------------------------------------------------------------- |
| Start a model or agent instruction | untested | Compare the prompt requests for both node types.                                 |
| Replace the default code template  | untested | Exercise empty and default content in both languages.                            |
| Revise a workflow node             | untested | Compare a one-line edit to a default template with the unchanged template.       |
| Revise a basic app prompt          | untested | Use a basic app with no workflow and verify the revision uses its original text. |
| Look up a missing target           | untested | Remove each successive target and count model invocations.                       |
| An unsupported node is selected    | untested | Compare a supported node with an unrelated type in the same draft.               |
| No starting point is available     | untested | Compare the empty combination with existing basic app content.                   |
| A model is unavailable             | untested | Compare setup, quota and unsupported-model failures.                             |
