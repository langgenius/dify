# Design

## Context

The `website-crawl` delta spec defines the behavior. This design covers how the code moves.

On `main`, `services/data_source/website_service.py` implements every crawl behavior. It reads the workspace from `flask_login.current_user`, reaches Redis, storage, and HTTP clients directly, and branches on provider strings. The console crawl routes, knowledge document creation, indexing, extraction, the website re-sync task, and dataset cleanup all share it.

References: #40452, #40692, #41729, #44307, #44483.

## Goals / Non-Goals

**Goals:**

- Each console handler declares admission and calls one use case.
- One `website_crawl` slice, split by capability, replaces the service and its helper modules. No wrapper stays behind.
- Storage keys, Redis keys, stored JSON, response fields, and messages stay compatible.

**Non-Goals:**

- Role or RBAC checks on crawling.
- New providers or options, or changes to the parameters sent to providers.
- Refactoring knowledge, indexing, or extraction beyond the lines that consume website crawl.

## Decisions

### 1. Layout

```text
api/domain/website_crawl/
  provider.py   WebsiteCrawlProvider with its traits; instance_id(base_url)
  job_ref.py    WebsiteJobRef, parse_job_id, single_page_ref, StoredWebsiteSource.may_reference
  errors.py     violated invariants only
api/services/data_source/website_crawl/
  contracts.py        records and ports
  errors.py           WebsiteCrawlError families; domain_rules()
  access.py           WebsiteProviderAccess: credential and endpoint of a workspace
  crawling.py         WebsiteCrawlService: start_crawl, get_crawl_status
  claiming.py         WebsiteJobClaimService: resolve_job_ref, claim_job
  stored_sources.py   WebsiteStoredSourceService: stored_job_ref, validate_stored_source
  pages.py            WebsitePageService: read_source_page
  retention.py        WebsiteCrawlRetentionService: cleanup_after_crawl_start, cleanup_dataset
  gateways/           firecrawl, watercrawl, jina_reader, credentials, http
api/repositories/data_source/website_crawl_job_repository.py
api/repositories/knowledge/document_repository.py   (two website source reads)
```

One service per capability, so no service is shared by unrelated callers:

| Capability               | Service                        | Callers                                     |
| ------------------------ | ------------------------------ | ------------------------------------------- |
| Start and poll a crawl   | `WebsiteCrawlService`          | console crawl routes                        |
| Claim a selected job     | `WebsiteJobClaimService`       | crawl status, document creation, estimate   |
| Validate a stored source | `WebsiteStoredSourceService`   | knowledge documents, indexing, re-sync task |
| Read a source page       | `WebsitePageService`           | extraction                                  |
| Remove unneeded records  | `WebsiteCrawlRetentionService` | crawl start, dataset cleanup                |

### 2. Domain

The domain holds what is true with no request, database, or caller: the provider list and traits, provider-instance identity, the job-ID format, and whether a stored source may reference a job. Default endpoints stay on the provider enum because instance identity hashes them.

The steps of a claim (receipt, weaker evidence, remote proof) are use-case policy and live in `claiming.py`.

### 3. Ports

| Port                           | Purpose                                                  | Implemented by                 |
| ------------------------------ | -------------------------------------------------------- | ------------------------------ |
| `WebsiteCrawlCredentialReader` | read a workspace's stored credential                     | `DatasourceCredentialGateway`  |
| `WebsiteCrawlGateway`          | `start_crawl`, `get_progress`, `scrape`                  | all three provider gateways    |
| `WebsiteJobPageReader`         | `read_job_page`                                          | WaterCrawl, Jina Reader        |
| `WebsiteJobVerifier`           | `verify_job`                                             | Firecrawl, WaterCrawl          |
| `WebsiteCrawlJobStore`         | receipts, start markers, retained results, cleanup turns | `WebsiteCrawlJobRepository`    |
| `WebsiteSourceReferenceQuery`  | a dataset's sources; the workspace's references to jobs  | `SQLAlchemyDocumentRepository` |

A provider is registered only for the ports it offers. Integration facts (plugin ids, credential fields, wire states, URLs other than the default endpoint) stay in the gateway that needs them.

`CrawlOptions` carries the option values as sent. A gateway that filters by path reads `includes` and `excludes` through `include_paths()` and `exclude_paths()`, only for a sub-page crawl.

### 4. Errors

`WebsiteCrawlRejectedError` covers what `main` raised as `ValueError`: bad input, an unusable credential, an unclaimable job, an unusable provider answer. `WebsiteCrawlProviderError` and `WebsiteCrawlStorageError` are failed dependencies.

| Caller               | Rejection                        | Failed dependency          |
| -------------------- | -------------------------------- | -------------------------- |
| console crawl routes | 500 `crawl_failed`               | 500 `crawl_failed`         |
| document creation    | `ValueError` (400)               | propagates (500)           |
| indexing estimate    | `IndexingInputSourceError` (404) | propagates (500)           |
| extraction           | `ValueError`, same message       | `ValueError`, same message |

A temporarily unavailable credential refresh keeps the shared `CredentialRefreshUnavailableError`: 500 `crawl_failed` on the crawl routes, 503 elsewhere, as on `main`.

Gateways translate only `httpx` failures, undecodable bodies, and a destination the outbound proxy refuses. Payload shapes are checked explicitly, so a programming error is never reported as a provider failure.

### 5. Controller

Both handlers use `@console_account_admission()` with no role check. The request model validates `provider` as the enum. The handler passes the option mapping as sent; `start_crawl` checks the URL, then the options, as on `main`.

### 6. Composition

`extensions/application_services/data_sources.py` builds the slice once. `DataSourceServices` exposes `website_crawl` and `website_sources` (claims, stored sources, pages). Workers get `build_website_stored_sources_for_worker`, `build_website_pages_for_worker`, and `build_website_crawl_retention_for_worker`, each wiring only what its caller uses.

### 7. Boundary contracts

- `data-source-website-crawl-application-boundary`: the eight application modules may not import `celery`, `configs`, `controllers`, `core`, `extensions`, `flask`, `flask_login`, `httpx`, `models`, `redis`, `repositories`, `services.data_source.provider_service`, the gateways package, `sqlalchemy`, `tasks`, or `werkzeug`.
- `data-source-website-crawl-gateway-boundary`: the gateways may not import `configs`, `controllers`, `extensions`, `flask`, `models`, `repositories`, `sqlalchemy`, `tasks`, or `werkzeug`.
- `console-website-crawl-controller-boundary`: the controller may not import `models`, `repositories`, `sqlalchemy`, the gateways package, or the database, Redis, and storage extensions.

### 8. Tests

Test paths mirror production paths. Tests are plain functions over in-memory fakes of the ports, with no `MagicMock` or `SimpleNamespace`. Gateways run against `httpx.MockTransport`; `test_outbound_proxy.py` runs them over the real SSRF-safe client to pin proxy refusal, timeouts, and stream closing. Stored formats are pinned to values captured from `main`.

Executable Gherkin is not used, because the end-to-end runner cannot provision provider accounts.

## Risks / Trade-offs

- **Stored data.** Receipts, retained results, and keys written before the change must still read. Mitigation: pinned-format tests.
- **Error classes for consumers.** Mitigation: each consumer translates at its own boundary, with a test per row of the table in Decision 4.
- **Overlap with other open PRs.** Conflicts are resolved at merge time.
