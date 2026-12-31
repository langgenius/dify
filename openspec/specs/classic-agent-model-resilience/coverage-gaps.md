# Coverage gaps: Classic Agent Model Resilience

All scenarios await verification in the implementation change.

| Scenario | Status | Note |
| --- | --- | --- |
| Keep the published model by default | untested | Compatibility tests pending |
| Update routing without republishing | untested | Operational persistence and activation are pending |
| Reject an invalid policy update | untested | Policy validation tests pending |
| Use profile-specific parameters | untested | Profile validation and runtime assembly are pending |
| A model still has a working credential | untested | Real provider credential exhaustion test is pending |
| Classify a failed request | untested | Runtime and policy tests are pending |
| Stop on a permission or policy denial | untested | Denial and moderation tests pending |
| Exhaust the profile sequence | untested | Runtime and policy tests are pending |
| Stop failover after response delivery | untested | Runtime and policy tests are pending |
| Preserve completed tool effects | untested | Real tool execution and recovery test is pending |
| Reject an incompatible fallback | untested | Capability and context preflight are pending |
| Inspect a successful fallback | untested | Runtime integration and correlated attempt logs are pending |
