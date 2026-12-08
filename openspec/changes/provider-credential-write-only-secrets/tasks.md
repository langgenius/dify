# Tasks

## 1. Acceptance

- [x] 1.1 Cover keep, set, clear, rejected clear of a required secret, and the legacy placeholder for tool credentials, tool OAuth clients, trigger subscriptions (credentials and manual properties), trigger drafts, trigger OAuth clients, and dynamic option lookups.

## 2. Implementation and Verification

- [x] 2.1 Add the shared secret state and merge function and route every in-scope service through it.
- [x] 2.2 Add secret patches to the in-scope Console requests, secret state to their responses, and the discriminated form schema projection; declare the business error.
- [x] 2.3 Regenerate the Console OpenAPI and TypeScript, Zod, and oRPC contracts and adjust existing Console callers' types.
- [x] 2.4 Run the targeted service, controller, and Console tests, the import and response contract lints, and the web type check.
