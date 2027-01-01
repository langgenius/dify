# Coverage gaps for App MCP Server

Each row identifies assertions still needed for a scenario in the [specification](spec.md).

| Scenario                                                                         | Status   | Note                                                                                                                   |
| -------------------------------------------------------------------------------- | -------- | ---------------------------------------------------------------------------------------------------------------------- |
| Read-only member can inspect while only editors and above can mutate or rotate   | untested | Check read, create and rotation permissions for a normal member with RBAC disabled.                                    |
| Creating a duplicate MCP server returns conflict                                 | untested | Try duplicate creation and compare the original server code after the conflict.                                        |
| Inactive, missing, or rotated server code returns uniform opaque not-found error | untested | Compare error bodies and cache headers for unknown, inactive and rotated codes with malformed and oversized requests.  |
| Protocol version negotiation and unsupported header rejection                    | partial  | Verify fallback to the latest version for an unsupported initialization version before testing the unsupported header. |
| Calling tools/call before initialize without forwarded identity fails            | untested | Call a fresh server without initialization or forwarded identity and check the missing-user error code.                |
| Tool metadata and structured results depend on the MCP protocol version          | partial  | Exercise both protocol versions on a workflow app, including list metadata, absence of `query` and JSON tool results.  |
| Chat and Agent apps require query and aggregate streaming agent messages         | untested | Check required `query`, separation of `tone` and concatenation of streamed agent messages.                             |
