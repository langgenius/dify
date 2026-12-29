# Coverage gaps: enterprise-telemetry-export

These scenarios have no linked tests in this repository. Each row identifies the behavior that still needs verification.

| Scenario                                                          | Status   | Note                                                                             |
| ----------------------------------------------------------------- | -------- | -------------------------------------------------------------------------------- |
| EE - Read and resave an endpoint without changing its secrets     | untested | Verify masked readback and authentication after a round trip.                    |
| EE - New masked headers and omitted existing headers are distinct | untested | Inspect effective header names and replacement behavior after one combined edit. |
| EE - An empty address prevents enabling export                    | untested | Compare an empty endpoint with a corrected enable request.                       |
| EE - Unified export uses the metrics credentials for all signals  | untested | Check each signal at the unified destination with distinct prior credentials.    |
