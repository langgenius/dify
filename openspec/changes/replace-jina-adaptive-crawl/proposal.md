# Proposal

## Why

Jina Reader's former multi-page crawl service is no longer available. Restore sub-page crawling by discovering links and reading pages through Reader, without changing the knowledge-source identity or the crawl API.

## What Changes

- Start a workspace-owned background Jina Reader crawl with a bounded page limit, then report and retain its terminal results.
- Discover only linked pages within the seed page's final origin; sitemap discovery is not supported and its Jina-only control is removed.
- Keep single-page reading, preview, import, and the stored provider instance compatible. A retired remote crawl job cannot be read and must be crawled again.
- Leave other providers, credential management, and the public request and response shapes unchanged.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `openspec/specs/website-crawl/spec.md`: extend the requirements introduced by the pending `refactor-website-crawl-slice` change with the Jina-specific multi-page behavior.

## Impact

Existing Jina single-page and fresh re-sync reads keep their provider instance. Retired multi-page jobs fail closed when their old results are requested. No database migration is required.
