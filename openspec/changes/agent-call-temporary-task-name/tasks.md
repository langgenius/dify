# Tasks

## 1. Acceptance

- [x] 1.1 Map the Markdown scenarios to pytest cases for the runtime tool, inner transport and both Parent scopes.
- [x] 1.2 Verify a missing or ignored name produces the same receipt as an unnamed retry and no serialized field.

## 2. Implementation and Verification

- [x] 2.1 Add a nullable column and test upgrade and downgrade with a pre-existing Call.
- [x] 2.2 Expose the optional tool argument and test truncation, redaction, replay and the temporary-only boundary.
- [x] 2.3 Verify the shared Thinking and Logs projections and inheritance across a new Parent run.
- [ ] 2.4 Upgrade a copy of the old dev database and check both Agent App and Workflow with parallel children and a continuation.
