# Tasks

## 1. Acceptance

- [x] 1.1 Define Markdown scenarios for the intended local sub-page feature; no executable Gherkin applies because the provider is external.

## 2. Implementation and Verification

- [x] 2.1 Preserve provider identity and implement bounded link discovery in the Jina gateway; verify domain and gateway unit tests.
- [x] 2.2 Integrate local job admission, dispatch, execution, polling and retained page reads; verify the crawl, page, job repository and worker-registration tests.
- [x] 2.3 Verify workspace ownership, expired and referenced results, and fresh single-page reads in the crawl and source suites.
- [x] 2.4 Remove the Jina sitemap control and clear the previous job selection on a single-page result; verify the website component tests.
- [x] 2.5 Run targeted lint, typing and OpenSpec validation.
