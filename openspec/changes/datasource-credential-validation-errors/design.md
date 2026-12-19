# Design

## Context

The datasource credential service currently collapses provider validation errors into a parameter error. It also accepts a validation dispatch that returns no positive result. Installed plugins can report a typed invocation failure, but the SDK commonly carries different provider causes in the same credential validation exception.

## Decisions

Classify outcomes using the structured SDK error type and the validation result. Recognize both datasource and legacy tool-provider credential validation exception types used by datasource plugins. Recognize rate limits only when the provider reports the typed rate-limit error. Treat transport failures, unknown exceptions, and responses without a positive validation result as unavailable.

Both Console create and update operations declare the following business errors in their generated contracts.

| Outcome                                         | Error code                                       | HTTP status |
| ----------------------------------------------- | ------------------------------------------------ | ----------- |
| Known credential validation failure             | `data_source_credential_validation_failed`       | 400         |
| Typed provider rate limit                       | `data_source_credential_validation_rate_limited` | 429         |
| Unavailable, unknown, or unconfirmed validation | `data_source_credential_validation_unavailable`  | 502         |

Keep validation failures in the application layer and translate them at the Console boundary. Use a fixed primary response message and include the Dify server request identifier as diagnostic detail when available. Include provider text only as optional secondary detail for a known validation failure and only when safe to display. Keep exception chains and request correlation in server logs. Exclude credential values and traces from user-visible errors.

The Console uses the generated error code for its localized primary message. Save credentials only after validation is confirmed. Failed validation must roll back a name change in the same request along with the credential changes. Name-only updates bypass provider validation.

## Verification

Exercise both credential routes with controlled provider responses and verify persistence after failures. The datasource adapter, provider service, and Console datasource auth suites cover the backend acceptance cases. Controller tests verify the served errors against the generated contract. Focused Console credential form tests verify localized messages and diagnostic display. These deterministic checks cover the provider outcomes without depending on live providers or adding a Cucumber fixture.
