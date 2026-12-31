# Coverage gaps: developer-connectors

These scenarios have no linked test in this repository. The notes identify the missing assertions.

| Scenario                                    | Status   | Note                                                                                   |
| ------------------------------------------- | -------- | -------------------------------------------------------------------------------------- |
| Configure QwenWork                          | untested | Compare configuration checks with valid and invalid member credentials.                |
| Configure WorkBuddy                         | untested | Check host-only configuration and the reconnect path.                                  |
| A server cannot offer discovery             | untested | Compare an unavailable endpoint with a valid empty grant.                              |
| Use a restricted token                      | untested | Compare the permitted run and the unavailable submission action.                       |
| A different CLI is already installed        | untested | Run setup alongside a different CLI and inspect both versions.                         |
| Read Node.js events or collect text         | untested | Use separate copies of a multi-event stream.                                           |
| An error arrives inside a successful stream | untested | Inject an error after one answer fragment.                                             |
| Read a Node.js request failure              | untested | Assert each field on a rate-limited response.                                          |
| Consume PHP streaming and failure responses | untested | Inspect the first chunk before completion and the status and body on a failed request. |
| Use an uploaded file                        | untested | Repeat multipart upload and reuse with each SDK.                                       |
