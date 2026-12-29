# Tracing Delivery coverage gaps

| Scenario                                                                                 | Status   | Note                                                                                                |
| ---------------------------------------------------------------------------------------- | -------- | --------------------------------------------------------------------------------------------------- |
| Disabled app without enterprise telemetry emits no trace events                          | partial  | Verify that a disabled application also publishes no events.                                        |
| Policy lookup failure fails open                                                         | partial  | Assert that policy failures are logged and the original execution completes.                        |
| Full emission buffer drops new events without blocking execution                         | untested | Fill the buffer, then check that another event returns immediately and logs a warning.              |
| Unready source record is redelivered up to the redelivery limit                          | partial  | Exercise missing, running and unfinished workflow runs through the tenth redelivery and final drop. |
| Late node records do not trigger workflow redelivery                                     | untested | Delay node commits past assembly and verify that an empty or partial node set causes no redelivery. |
| EE - Enterprise telemetry receives all trace records independently                       | partial  | Force an enterprise sink failure and verify delivery to the remaining sinks.                        |
| Deterministic trace and span identity across retries                                     | partial  | Rebuild a message trace twice and compare every span ID.                                            |
| Workflow hierarchy wraps iteration and loop rounds and drops cyclic or ambiguous parents | partial  | Check that cyclic and ambiguous parents are omitted.                                                |
| Auxiliary operation attaches to its message trace root                                   | partial  | Check non-tool auxiliary operations against the original message root.                              |
| Scheduled retry aborts after destination changes                                         | partial  | Disable tracing before the retry and verify that no request is sent.                                |
| Retryable provider failure persists only the canonical trace and retries with backoff    | partial  | Inspect the persisted job for raw records and provider credentials.                                 |
| Rejected or unknown-outcome export does not retry                                        | partial  | Inspect failure logs for credentials and trace payloads.                                            |
| Expired payload cleanup preserves legacy payloads and retired tasks drop cleanly         | partial  | Deliver a retired task and check that it deletes only its own legacy payload without exporting.     |
| HTTP provider egress blocks SSRF destinations and isolates cookies                       | partial  | Check that a blocked request becomes a permanent provider rejection.                                |
| gRPC provider egress rejects non-routable addresses and pins resolved IP                 | partial  | Check the channel target against the vetted IP after a DNS change.                                  |
