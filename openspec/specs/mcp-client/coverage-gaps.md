# Coverage gaps for MCP Client

Each row identifies assertions still needed for a scenario in the [specification](spec.md).

| Scenario                                                                  | Status   | Note                                                                                                                     |
| ------------------------------------------------------------------------- | -------- | ------------------------------------------------------------------------------------------------------------------------ |
| Duplicate MCP provider name, server identifier, or URL hash is rejected   | untested | Attempt separate collisions on provider name, server identifier and URL and check no record is added.                    |
| Non-Enterprise deployments coerce identity forwarding to off              | untested | Read back identity mode after creation and update on Community and Cloud.                                                |
| URL update probes connection without holding locks and resets auth on 401 | untested | Compare state after a changed URL returns 401 and after an unchanged or masked URL skips probing.                        |
| SSE endpoint event from a different origin is rejected                    | untested | Reject a cross-origin endpoint event before any JSON-RPC message is sent.                                                |
| Runtime 401 triggers token refresh and single transparent retry           | partial  | Verify the refreshed bearer token on reconnection and ensure retries stop after one attempt or with identity forwarding. |
| OAuth callback rejects expired or replayed state                          | untested | Submit an expired state and replay a consumed state and verify stored tokens are unchanged.                              |
| EE - Enterprise identity forwarding fails closed without user context     | partial  | Check that missing context prevents connecting and that the provider URL is the audience for the forwarded token.        |
| MCP TextContent JSON parsing and structuredContent mapping                | partial  | Compare the exact JSON value and variable name and value produced from the two response fields.                          |
