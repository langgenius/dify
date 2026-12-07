# Design

## Context

The `website-crawl` delta spec defines the behavior. This design covers how the code moves.

Today a single `services/data_source/website_service.py` (954 lines) implements every crawl behavior. It reads the workspace from `flask_login.current_user`, reaches `redis_client`, `storage`, and module-level `httpx` clients directly, and dispatches on provider strings in about eight places. Five flat helper modules sit beside it (`firecrawl.py`, `watercrawl_client.py`, `watercrawl_provider.py`, `watercrawl_exceptions.py`, `website_crawl_cache.py`), plus `services/dataset_storage_cleanup_service.py`. That last module queries `documents` through the module-level `session_factory` and holds a third copy of the provider enum.

Seven call sites construct or consume the service:

| Consumer                                                                                                                        | Uses                                                      |
| ------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------- |
| `controllers/console/datasets/website.py`                                                                                       | `crawl_url`, `get_crawl_status_typed`                     |
| `services/knowledge/documents/adapters.py`                                                                                      | `resolve_job_ref`, `validate_stored_source`               |
| `services/knowledge/indexing/adapters/sources.py`                                                                               | `resolve_job_ref`, `resolve_stored_job_ref`               |
| `services/extraction/processor.py` (from indexing estimate and execution)                                                       | `get_crawl_url_data_by_ref`, `get_scrape_url_data_by_ref` |
| `tasks/sync_website_document_indexing_task.py`                                                                                  | `validate_stored_source`                                  |
| `tasks/clean_dataset_task.py`                                                                                                   | `cleanup_dataset_crawl_cache`                             |
| composition: `extensions/application_services/{data_sources,knowledge}.py`, `services/knowledge/indexing/adapters/execution.py` | construct `WebsiteService` three ways                     |

The project rules: thin controllers, unified admission, Protocol ports, no wrappers or `Legacy` names, group by domain, `api/core` only shrinks, delete replaced code and tests. The references are #40452, #40692, #41729, #44307, and #44483.

## Goals / Non-Goals

**Goals:**

- Migrate both console handlers fully. Each declares admission and calls exactly one use case.
- Replace `WebsiteService` and its helper modules with one `website_crawl` slice that every consumer uses. Nothing old stays behind as a wrapper or a forwarding function.
- Keep every storage key, Redis key, stored JSON format, response field, and user-facing message byte-compatible.
- Add the slice's two import-boundary contracts.

**Non-Goals:**

- Role or RBAC checks on crawling.
- New providers or options, or changes to the parameters sent to providers.
- Refactoring the knowledge, indexing, or extraction slices beyond the lines that consume website crawl.

## Decisions

### 1. Layout: a pure domain package, an application slice, gateways, and one repository

```text
api/domain/website_crawl/
  provider.py   WebsiteCrawlProvider (StrEnum); each member carries its WebsiteCrawlProviderTraits
                (default_base_url, retains_completed_results, ...);
                instance_id(base_url)
  job_ref.py    WebsiteJobRef (frozen value), parse_job_id(), single_page_ref(),
                claim policy: decide_claim(evidence) -> Claimed | NeedsRemoteProof | Refused,
                StoredWebsiteSource.may_reference(ref)
  errors.py     WebsiteCrawlDomainError + the violated invariants only: invalid provider,
                endpoint, provider instance, job id, and an unclaimable job
api/services/data_source/website_crawl/
  contracts.py  records + Protocol ports (Decision 3)
  errors.py     WebsiteCrawlError base; WebsiteCrawlInputError, WebsiteCrawlCredentialError,
                WebsiteCrawlJobError, WebsiteCrawlProviderError, WebsiteCrawlStorageError;
                domain_rules() translates domain rule violations into these
  crawling.py   WebsiteCrawlService.start_crawl / get_crawl_status          (console)
  jobs.py       WebsiteJobService.resolve_job_ref / stored_job_ref / validate_stored_source /
                read_source_page                                             (knowledge, extraction, task)
  retention.py  WebsiteCrawlRetentionService.cleanup_after_crawl_start /
                cleanup_dataset                                              (crawl start, dataset deletion)
  gateways/firecrawl.py, gateways/watercrawl.py, gateways/jina_reader.py
  gateways/credentials.py   DatasourceCredentialGateway (reads the workspace's datasource credential)
api/repositories/data_source/website_crawl_job_repository.py
api/repositories/knowledge/document_repository.py   (+ list_website_source_refs)
```

Rationale: this follows the knowledge slices from #41729 and #44483 (contracts, application modules per use-case group, adapters), with pure rules in `domain/` as in #44307. The use-case groups are split by consumer, so the console slice does not import knowledge concerns.

`entities/website.py` is folded into `contracts.py`. The three provider enums (`website_crawl_cache._SUPPORTED_PROVIDERS`, `dataset_storage_cleanup_service.WebsiteCrawlProvider`, and the string literals) collapse into `domain.website_crawl.provider.WebsiteCrawlProvider`.

**Alternatives considered:**

- Keep `WebsiteService` as the adapter behind a thin new service (plan A). Rejected by review: it is a wrapper, and the slice could not get a boundary contract.
- One `application.py` for every use case. Rejected because console, knowledge, and retention callers have disjoint needs, and one module would recreate the god class.

### 2. Domain rules are pure and own the ownership policy

`job_ref.py` holds the rules that `WebsiteService` currently buries in private methods:

- The job-ID format: `[A-Za-z0-9_-]{1,255}`, message "Invalid crawl job ID".
- Provider-instance identity, moved from `website_crawl_cache.website_crawl_provider_instance_id` without changing the hash input.
- The claim decision. Evidence is a receipt, a timer, or retained results. Retained results count only for a provider that retains completed results (Firecrawl). Timer or retained-results evidence is promoted to a receipt. With no evidence, Firecrawl and WaterCrawl need remote proof, and Jina Reader is refused.
- The rule that a stored source without an instance fails closed, except a Jina single-page source.
- The endpoint-changed check.

The domain returns decisions. The application service performs the reads, writes, and provider calls those decisions require. This matches the `WorkflowCommentAgg` split in BACKEND_ARCHITECTURE.

### 3. Ports and who implements them

| Port (in `contracts.py`)       | Methods                                                                                                                                                                                                                                                                                                  | Implemented by                                                                                                                                                                |
| ------------------------------ | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `WebsiteCrawlCredentialReader` | `read_credential(workspace_id, provider) -> StoredProviderCredential(api_key, base_url)`; raises `WebsiteCrawlCredentialError`, also for a `base_url` or API key that is not text; the gateway owns each provider's plugin id and API key field                                                          | `DatasourceCredentialGateway` over `DatasourceProviderService`. It picks the provider's plugin and credential field and translates `DatasourceCredentialUnavailableError`     |
| `WebsiteCrawlGateway`          | `start_crawl(credential, url, options) -> ProviderCrawlStart`; `get_progress(credential, job_id) -> ProviderCrawlProgress`; `read_page(credential, job_id, url) -> CrawledPage \| None`; `scrape(credential, url, only_main_content) -> CrawledPage`; `verify_job(credential, job_id) -> None`           | None`; `scrape(credential, url, only_main_content) -> ProviderPage`; `verify_job(credential, job_id) -> None`                                                                 |
| `WebsiteCrawlJobStore`         | `find_evidence` (receipt, start marker, or retained results; raises on a mismatched receipt), `save_receipt`, `mark_started`/`started_at` (Redis timer), `save_retained_results`/`load_retained_results` (Firecrawl results), `claim_cleanup_turn`, `list_receipts_created_before`, `delete_job_records` | `WebsiteCrawlJobRepository` (object storage + Redis, both injected)                                                                                                           |
| `WebsiteSourceReferenceQuery`  | `list_website_source_refs(workspace_id, *, dataset_id=None, excluding_dataset_id=None) -> frozenset[StoredWebsiteSource]`. Rows are streamed and deduplicated, so memory holds one entry per referenced job                                                                                              | existing `SQLAlchemyDocumentRepository`, with one new short-session read filtered by tenant. This reuses the repository for the `documents` table instead of adding a new one |

`ProviderCredential` (provider, api_key, base_url, instance_id) is built in the application layer from the `StoredProviderCredential` the credential port returns; only the credential gateway knows the stored field names. That replaces today's `tuple[Any, Any]`. Every layer uses one page record, `CrawledPage(title, description, source_url, markdown)`. The repository writes Firecrawl's results from it with the same field names and order, so the cache file stays byte-identical, and a stored page without `markdown` still reads as empty.

Every class has one home. `contracts.py` defines the slice's commands, results, and ports and re-exports nothing; other slices (knowledge, extraction, the composition root) import `WebsiteJobRef`, `WebsiteCrawlProvider`, and `StoredWebsiteSource` from `domain.website_crawl`.

The domain holds only what is true with no request, database, or caller. Checks that need the workspace's current credential (endpoint changed, job not found), the fail-closed rule for a source stored without a provider instance, and the reading of a document's stored source fields (`_read_stored_source_identity` in `jobs.py`) are application code and raise `WebsiteCrawlJobError` directly. The job repository stores and deletes what it is told and does not branch on provider traits.

### 4. Error model and the public contract

- Domain errors are translated to `WebsiteCrawlJobError` or `WebsiteCrawlInputError` with the same message.
- Gateways catch `httpx.HTTPError`, provider error payloads, and the old client exceptions, and raise `WebsiteCrawlProviderError` with today's text. Firecrawl's "Failed to … Status code …" and WaterCrawl's messages are reproduced exactly.
- Console handlers catch only `WebsiteCrawlError` and raise the HTTP error, renamed `WebsiteCrawlError` → `WebsiteCrawlRequestError` to avoid a clash with the slice base, as #40452 did with `…RequestError`. It keeps `crawl_failed` and 500, so `errors.gen.ts` (keyed by code) does not change. Any other exception reaches the generic handler. That is behavior correction 1.
- Consumers keep their current contract by translating at their own boundary:

| Consumer                       | Today                                                                              | After                                                                                                                                        |
| ------------------------------ | ---------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- |
| `indexing/adapters/sources.py` | `except ValueError` → `IndexingInputSourceError(str)`                              | `except WebsiteCrawlError` → same                                                                                                            |
| `documents/adapters.py`        | `ValueError` propagates to the documents controller's existing error mapping       | `except WebsiteCrawlError` → `ValueError(str)`, the module's existing error type for website validation, so the mapped response is unchanged |
| `extraction/processor.py`      | `ValueError`/`Exception` propagate to indexing (records `str(error)`) and estimate | `except WebsiteCrawlError` → `ValueError(str)`, its existing error type for website input                                                    |
| sync task                      | `except Exception`                                                                 | unchanged                                                                                                                                    |

### 5. Admission and the controller

Both handlers use `@console_account_admission()` with default arguments. That covers setup, login/CSRF, initialized account, and active workspace in the same order as the old stack, with no `allowed_roles` and no `rbac_checks`. The handler:

1. Maps `WebsiteCrawlPayload` into `StartCrawlCommand`. `provider` is validated once by the request model as `WebsiteCrawlProvider`, which the controller imports from the domain, and the use case receives the enum. `options` is parsed with `parse_crawl_options` (a module-level function of `crawling.py`; application records carry data only), which keeps today's defaults (limit 1, sub-pages off, only-main-content off, sitemap on) and the "Options are required" rule in the application layer.
2. Calls `application_services().data_sources.website_crawl.start_crawl(request_context, command)`.
3. Serializes the result with the existing response models.

The empty-URL check lives in `start_crawl` and the empty-options check in `parse_crawl_options`, which the handler calls inside its crawl-failure handling, so both come back as crawl failures with the same message.

Response serialization is unchanged: `dump_response(..., exclude_unset=True)` for the start response, and `time_consuming` stays `str | float | None`.

### 6. OpenAPI documentation fix

Runtime check: `model_validate` turns a Pydantic failure into 422 `UnprocessableEntity` (`controllers/console/wraps.py:624-626`), not 400. The 500 `crawl_failed` response is already documented through `@error_responses`, so the generated reference is already right about it. The real mismatch is the two `@console_ns.response(400, …)` entries, "Invalid crawl parameters" and "Invalid provider". This change documents them as 422. The explicit `provider` parameter description on the status route stays, because the generated reference takes its description from it. It then regenerates `api/openapi/markdown/console-openapi.md` and `packages/contracts/generated/api/console/website/*`. The request models type `provider` as the `WebsiteCrawlProvider` enum, so the generated schema names it `WebsiteCrawlProvider` with the same three values. The runtime is unchanged.

### 7. Composition: build once, reuse everywhere

`extensions/application_services/data_sources.py` gets one `build_website_crawl_services(*, database_client, credentials, storage, redis, http_clients) -> WebsiteCrawlServices(crawling, jobs, retention)`.

- `DataSourceServices` exposes `website_crawl` (crawling) and `website_jobs`. `knowledge.py` receives `website_jobs` instead of constructing its own.
- `services/knowledge/indexing/adapters/execution.py` and `tasks/sync_website_document_indexing_task.py` call `build_website_crawl_services_for_worker` with their session factory, so construction exists only in the composition module. `tasks/clean_dataset_task.py` calls `build_website_crawl_retention_for_worker`, which wires only the job repository, the document query, and the retention service, because deleting a dataset never talks to a provider. Today's factory pattern for Celery entry points is kept.
- `build_website_service` and `DataSourceServices.website` are deleted.
- The pooled `httpx` clients are created in the composition module with the same timeouts and limits (30s read, 5s connect, 50 keep-alive, 100 max) and injected into `JinaReaderGateway`. `FirecrawlGateway` and `WaterCrawlGateway` receive the existing `ssrf_proxy` client, the same instance the Notion gateway uses.

### 8. Boundary contracts

Two contracts go into `api/.importlinter`:

- `data-source-website-crawl-application-boundary`: sources `domain.website_crawl`, `services.data_source.website_crawl.{contracts,errors,crawling,jobs,retention}`. Forbidden: `flask`, `flask_login`, `werkzeug`, `sqlalchemy`, `httpx`, `redis`, `celery`, `models`, `repositories`, `extensions`, `configs`, `controllers`, `tasks`, `core`, `services.data_source.provider_service`, `services.data_source.website_crawl.gateways`.
- `console-website-crawl-controller-boundary`: source `controllers.console.datasets.website`. Forbidden: `models`, `repositories`, `sqlalchemy`, `services.data_source.website_crawl.gateways`.

The `domain-boundary` contract already covers `domain.website_crawl`. I'll check the legacy layering baseline for any exception naming deleted modules and remove it.

### 9. Tests

Test paths mirror production paths (`api/README.md#testing`). There is no `MagicMock`, `SimpleNamespace`, or `patch` of module globals.

- Domain: plain-value tests for every rule in Decision 2.
- Application: `crawling`, `jobs`, and `retention` with small in-memory fakes of the four ports.
- Gateways: `httpx.MockTransport` fixtures covering each provider's success, error status, malformed payload, and job-ID mismatch. These replace the Firecrawl and WaterCrawl client tests under `tests/unit_tests/core/rag/extractor/`.
- Repository: `WebsiteCrawlJobRepository` against an in-memory storage fake and a dict-backed Redis fake, with key and format compatibility asserted against fixtures captured from the current code. `SQLAlchemyDocumentRepository.list_website_source_refs` uses the existing `sqlite_session_factory` fixture with cross-tenant rows.
- Controller: a fake `DataSourceServices` covering admission injection, the error mapping, and that an unexpected exception is not turned into `crawl_failed`. `controllers.console.datasets.website` is removed from the `SimpleNamespace` stub in `tests/unit_tests/controllers/conftest.py`.
- Updated: `test_processor.py`, `test_estimate.py`, `test_execution.py`, `test_sources.py`, the documents adapter tests, the clean-dataset and sync task tests, and `test_ext_application_services.py`.
- Deleted: `test_website_service.py`, `test_watercrawl_provider.py`, `test_dataset_storage_cleanup_service.py`, the two old client test files, and the `TID251` exemption in `tests/unit_tests/.ruff.toml`.

Executable Gherkin is not used, because the end-to-end runner cannot provision provider accounts (see proposal). Each spec scenario maps to at least one named backend test, recorded in `tasks.md`.

### 10. Data structures

Wire schemas, stored JSON, and storage keys do not change.

- Deleted: `WebsiteCrawlApiRequest`, `WebsiteCrawlStatusApiRequest`, `ScrapeRequest`, `CrawlStatusDict`, `CrawlStatusPageDict`, `MapResponse`, `SearchResponse`, `WebsiteCrawlDataSourceInfo`, and the duplicate provider enum in the cleanup service.
- Frozen records in `contracts.py`: `StartCrawlCommand`, `CrawlOptions` (include and exclude paths parsed once into tuples; the other option values are forwarded to the provider exactly as the caller sent them, so they are typed `object` instead of being cast), `ProviderCredential`, `ProviderCrawlStart`, `ProviderCrawlProgress`, `CrawledPage(title, description, source_url, markdown)`, `CrawlStarted`, `PageCrawled`, `CrawlProgress`, `WebsiteJobSelection`.
- Enums in `contracts.py`: `CrawlStatus` (`active`, `completed`, `error`) for the states the slice itself writes or compares, while any other provider state is passed through as the provider's own word; and `WebsiteSourceMode` (`crawl`, `scrape`) for how a knowledge source reads its page. `WebsiteJobService.read_source_page` owns the rule that picks between the job's copy, a fresh scrape, and Jina's direct read, so extraction no longer branches on the provider.
- `CrawledPage` is normalized by each gateway, so `extraction/processor.py` drops its per-provider key switch. The extracted document text and metadata are unchanged.
- Domain values: `WebsiteCrawlProvider`, `WebsiteJobRef` (frozen dataclass, same field names), `StoredWebsiteSource(provider, job_id, provider_instance_id | None)`, and `ClaimDecision`. The document repository builds `StoredWebsiteSource` from its stored JSON and accepts any non-empty stored job ID, because job records are keyed by a digest of the ID. The strict format applies to claims.
- `WebsiteCrawlReceipt` keeps its exact JSON shape and becomes the repository's private storage schema.
- The Pydantic response schemas `CrawledPage` and `ScrapedPage` move to the controller under the same names, so the generated schema is identical. The service returns the frozen `CrawledPage` record and passes a Jina single page through as a mapping.
- Provider wire TypedDicts become private to their gateway.

## Risks / Trade-offs

- **Large diff (about 2,500 lines, mostly moved).** Mitigation: commits are ordered domain → repository and gateways → use cases → consumers → controller → deletions, so each step can be reviewed and tests pass at every commit.
- **Byte compatibility of stored data.** Receipts, cached Firecrawl results, and keys written by the old code must still read after deploy. Mitigation: golden-fixture tests built from the current code's output before it is deleted.
- **Error-type change for consumers.** Code that caught `ValueError` from the old service would miss the new errors. Mitigation: all seven call sites are listed above and translated explicitly. A repository-wide search for the removed names is part of verification.
- **Overlap with other open PRs** touching `knowledge.py` or `execution.py`. Per Gareth's rule, conflicts are resolved at merge time.
- **OpenSpec CLI unavailable here.** `openspec validate --strict` has to run in CI or locally before merge.
