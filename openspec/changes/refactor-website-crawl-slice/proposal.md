# Proposal

## Why

Workspace members crawl websites to create knowledge from a Firecrawl, WaterCrawl, or Jina Reader account, then poll the crawl until its pages are ready. That behavior is implemented by one large legacy service. The service reads the caller's workspace from framework globals, reaches storage, cache, and provider HTTP clients directly, and is shared by the console crawl endpoints, knowledge document creation, indexing, extraction, and the website re-sync task. Both console endpoints also convert every exception, including programming faults, into a "crawl failed" response that carries the raw exception text.

This change migrates the capability to the backend architecture standard (unified admission, framework-neutral application services, ports, one composition root, import-boundary contracts) without changing what callers observe. It is tracked as sheet row API-127 under langgenius/dify#39993.

There is no canonical spec for website crawling yet. This change adds one that records the behavior the refactor must preserve, plus two deliberate, narrow behavior corrections.

## What Changes

- Adds the `website-crawl` capability spec, which documents current crawl, status, ownership, stored-source, and retention behavior.
- **Behavior correction 1 (error reporting):** expected crawl failures (invalid input, unsupported provider, unknown or unowned job, provider or network rejection) are still reported as a crawl failure with the same descriptive message. Unexpected internal faults are no longer reported as crawl failures carrying internal exception text. They are reported as generic server errors.
- **Behavior correction 2 (workspace admission):** a signed-in account with no active workspace is rejected by standard console admission before any crawl work starts, the same as other migrated console endpoints. Today it fails later inside the crawl.
- **API documentation correction:** the API reference documents request-validation failures for both crawl operations under the wrong response class. It is corrected to the class callers actually receive (unprocessable input). The crawl-failed response is already documented correctly. This changes the generated API reference and contract text only, not the runtime response.

Other differences from `main`, all on error paths or internals:

- A sub-page Firecrawl or WaterCrawl crawl refuses `includes` or `excludes` that are not text.
- A 422 for an unsupported provider carries the validation error type `enum`.
- Malformed provider answers, a page without content, and a missing WaterCrawl API key report named messages instead of internal exception text.
- A stored credential whose base URL or API key is not text is refused.
- An unsupported provider on a stored source reports "Invalid provider" during extraction.
- Extraction reports crawl failures as its own input error with the same message.
- A storage outage while reading an ownership record fails document creation as a server error, not as an invalid record.
- Expired-record cleanup skips a record with an empty job identifier instead of stopping.
- A progress read fetches the workspace credential once; dataset cleanup reads documents in two short sessions.
- Logger names follow the new modules.
- The provider enum is described in the API reference as "A website crawl provider."

Out of scope:

- Any role or RBAC restriction on crawling. Any workspace member can crawl today, and this change keeps that. Adding a restriction needs a separate design review.
- New providers, new crawl options, and changes to provider request parameters.
- Changes to how knowledge documents store website sources.

## Capabilities

### New Capabilities

- `openspec/specs/website-crawl/spec.md`: start a crawl, poll its progress, workspace ownership of crawl jobs, use of crawled pages as stored knowledge sources, and retention of crawl records.

### Modified Capabilities

- None.

## Impact

- Callers: request and response shapes, crawl options, job identifiers, progress fields, and failure messages are unchanged. The corrections and differences listed above are the only observable ones.
- Knowledge: document creation, indexing estimate, indexing execution, extraction, and website re-sync keep their current website-source behavior and messages.
- Data: no schema migration. Crawl ownership records and cached crawl results written before the change stay valid after it.
- Acceptance: crawling depends on external provider accounts, which the end-to-end runner cannot provision. Behavior is therefore specified with Markdown scenarios and verified by backend integration and unit tests against fake providers (see `design.md`), not with executable Gherkin.
- Breaking changes: none for well-formed use. Clients that parsed internal exception text out of crawl failures caused by server faults will see a generic server error instead.
