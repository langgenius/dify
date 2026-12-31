# Coverage gaps for Custom API Tools

Each row identifies assertions still needed for a scenario in the [specification](spec.md).

| Scenario                                                                            | Status   | Note                                                                                                            |
| ----------------------------------------------------------------------------------- | -------- | --------------------------------------------------------------------------------------------------------------- |
| Auto-detection converts Swagger and synthesizes OpenAPI operation identifiers       | untested | Compare a converted Swagger definition with an unnamed OpenAPI operation, including its synthesized identifier. |
| Environment header selects matching server and applies server variable defaults     | untested | Select staging by header and check that the resolved server URL uses the default region.                        |
| Remote schema fetch fails on network block, failure response, or invalid schema     | untested | Exercise a blocked URL, a failed response and an invalid body. Check the error and unchanged provider list.     |
| Reject duplicate provider name or more than 100 operations on creation              | untested | Try a whitespace-padded duplicate and a 101-operation schema and verify neither is stored.                      |
| Updating preserves unchanged masked secret credentials                              | untested | Submit masked credentials during a metadata update and verify the original secret still authenticates.          |
| Non-admin workspace member cannot mutate custom API providers when RBAC is disabled | untested | Attempt creation, editing and deletion as both editor and normal member with RBAC disabled.                     |
| Invalid preview parameters prevent trial execution                                  | untested | Exercise each rejected input and verify the trial never starts and no provider changes.                         |
| Preview test returns error result payload on upstream failure                       | untested | Check that an upstream failure produces an `error` payload and leaves the matching provider unchanged.          |
| Path, query, header auth, and multipart or JSON body assembly                       | untested | Inspect the encoded path, omitted empty query, bearer header and JSON body of one request.                      |
| Upstream error status fails invocation                                              | partial  | Exercise a 502 response and check that the invocation error includes its status.                                |
| JSON objects produce structured output only for JSON responses                      | partial  | Invoke with identical JSON-shaped bodies under both media types and check the complete output messages.         |
