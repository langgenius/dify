# Design

## Context

This change builds on the website crawl slice introduced by `refactor-website-crawl-slice`. Preserve its admission, credential lookup, claim, storage-key and error translation contracts.

## Decisions

- The crawl use case validates the Jina sub-page input, creates a local job, records its scoped receipt, and dispatches it through a queue port. The existing dataset queue runs the worker. Only the worker reads pages; it obtains the workspace's current credential rather than putting a secret in the task message.
- The Jina gateway posts to the fixed Reader endpoint through the SSRF-safe HTTP owner (bounded timeout, no redirects or retries); link discovery and final-origin checks use parsed URLs. The single-page gateway keeps its existing contract.
- The worker uses the durable receipt timestamp for a ten-minute deadline, a scoped non-blocking worker lock, and a single terminal snapshot. Status polls never trigger further reads, and an already completed job is reusable on redelivery. Partially written snapshots are treated as not ready.
- Persist the existing Jina provider-instance digest rather than deriving a new one from Reader's endpoint. Reuse existing scoped receipt and result keys and retention rules; a Jina snapshot is not a substitute for the receipt or start marker when claiming a job. Firecrawl's retained page format remains unchanged.

## Verification

No live provider calls or executable Gherkin are required: as in the underlying slice, external accounts are not available to the acceptance runner. Verify the Markdown scenarios with scripted HTTP responses, in-memory storage and cache, the real application services and repository, the Celery loader, and focused frontend tests.
