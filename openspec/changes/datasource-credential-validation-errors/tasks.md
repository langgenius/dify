# Tasks

## 1. Acceptance

- [x] 1.1 Define controlled provider cases for rejection, typed rate limits, unavailability, and missing or negative confirmation. Cover a successful save, rollback on a failed update, and a name-only update.
- [x] 1.2 Check the acceptance cases through both Flask Console routes and the credential form. Cover safe diagnostic details, absence of sensitive data, and localization by error code.

## 2. Implementation and Verification

- [x] 2.1 Classify structured provider outcomes in the datasource validation path, require positive confirmation, and preserve the existing success paths.
- [x] 2.2 Declare the three Console business errors for credential creation and updates. Regenerate Console OpenAPI Markdown and the TypeScript, Zod, and oRPC contracts.
- [x] 2.3 Localize the primary credential validation messages and display supported diagnostics separately.
- [x] 2.4 Run the targeted plugin adapter, credential service, controller contract, and Console component tests. Run the response contract lint and strict OpenSpec validation.
