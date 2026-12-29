# Coverage gaps: workflow-code-and-http

These scenarios have no linked test in this repository. The notes identify the missing assertions.

| Scenario                                                | Status   | Note                                                                                               |
| ------------------------------------------------------- | -------- | -------------------------------------------------------------------------------------------------- |
| A nested field is missing                               | untested | Omit only the nested property and check its reported path.                                         |
| The program returns an extra output                     | untested | Compare one exact match with an extra top-level key.                                               |
| An array mixes element types                            | untested | Place the mismatch after several valid elements.                                                   |
| Nested values exceed the depth limit                    | untested | Compare the deepest permitted structure with one additional level.                                 |
| Boolean values in number outputs                        | untested | Compare the scalar and array conversion together.                                                  |
| A scalar exceeds its limits                             | untested | Check both infinities and a finite value just beyond the precision limit.                          |
| Non-finite values reach different validation boundaries | untested | Check scalar and array validation independently of transport and observe downstream serialization. |
| A retry repairs the output                              | untested | Record both attempts and which edge ran.                                                           |
| Output validation keeps failing                         | untested | Exercise all three strategies with the same invalid output.                                        |
| Pass a nested object                                    | untested | Inspect the received JSON object and inner array.                                                  |
| Keep a number numeric                                   | untested | Compare the decoded value and type.                                                                |
| Encode an unquoted identifier                           | untested | Use a multiline body with an unquoted string selector.                                             |
| A selected key resolves to blank                        | untested | Check both blank forms under all three schemes.                                                    |
| Use the configured authorization scheme                 | untested | Inspect headers for all three schemes including both Basic input forms.                            |
