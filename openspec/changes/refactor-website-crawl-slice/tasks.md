# Tasks

Verification commands run from the repository root unless noted. "Targeted tests" means `make test TARGET_TESTS=./api/tests/unit_tests/<path>`.

## 1. Acceptance

- [ ] 1.1 Confirm no executable Gherkin applies: the delta spec has Markdown scenarios only, because the end-to-end runner cannot provision crawl provider accounts. Verify: `grep -c '```gherkin' openspec/changes/refactor-website-crawl-slice/specs/website-crawl/spec.md` returns 0.
- [ ] 1.2 Capture golden fixtures from the current code before deleting it: storage keys, Redis keys, a receipt JSON, a cached Firecrawl result file, and the provider-instance hash for each provider and base-URL form. Verify: the fixtures are committed under `api/tests/unit_tests/repositories/data_source/` and a throwaway assertion against the old functions passes.
- [ ] 1.3 Write the scenario-to-test map (spec scenario → test name) at the bottom of this file as tests are added. Verify: every scenario in the delta spec has at least one entry.

## 2. Implementation and Verification

### Domain

- [ ] 2.1 Add `api/domain/website_crawl/{provider,job_ref,errors}.py`: provider enum with plugin ids, credential keys, and instance identity; job-ID format; stored-source parsing; claim policy; endpoint-changed rule. Verify: targeted tests `domain/website_crawl/`; `domain-boundary` contract passes.

### Persistence

- [ ] 2.2 Add `api/repositories/data_source/website_crawl_job_repository.py` with injected storage and Redis; move the key builders and receipt model out of `website_crawl_cache.py`. Verify: targeted tests `repositories/data_source/test_website_crawl_job_repository.py`, including the 1.2 golden fixtures.
- [ ] 2.3 Add `SQLAlchemyDocumentRepository.list_website_source_refs` (short session, tenant filter, optional dataset include or exclude). Verify: targeted tests `repositories/knowledge/test_document_repository.py` with cross-tenant and cross-dataset rows.

### Provider gateways

- [ ] 2.4 Add `services/data_source/website_crawl/gateways/{firecrawl,watercrawl,jina_reader}.py` holding the HTTP code from `firecrawl.py`, `watercrawl_client.py`, `watercrawl_provider.py`, `watercrawl_exceptions.py`, and the Jina branches. Clients are injected, failures become `WebsiteCrawlProviderError` with today's message text, and the unused Firecrawl `map` and `search` are dropped. Verify: targeted tests `services/data_source/website_crawl/gateways/` with `httpx.MockTransport` (success, error status, malformed payload, job-ID mismatch).

### Application slice

- [ ] 2.5 Add `contracts.py` (frozen records from design decision 10 and the four ports) and `errors.py`; fold in `entities/website.py`. Verify: `make type-check`.
- [ ] 2.6 Add `jobs.py` (`resolve_job_ref`, `resolve_stored_job_ref`, `validate_stored_source`, `read_crawled_page`, `scrape_page`). Verify: targeted tests `services/data_source/website_crawl/test_jobs.py` with in-memory fakes, covering every ownership, endpoint-changed, and legacy-source scenario.
- [ ] 2.7 Add `retention.py` (`cleanup_expired_receipts`, `cleanup_dataset`), replacing `services/dataset_storage_cleanup_service.py`. Verify: targeted tests `test_retention.py`: referenced jobs kept, legacy refs kept, other tenants and instances untouched, storage failure propagates for dataset cleanup and is swallowed for receipt cleanup.
- [ ] 2.8 Add `crawling.py` (`start_crawl`, `get_crawl_status`). Verify: targeted tests `test_crawling.py`: job handle, Jina single page with no job recorded, empty URL or options messages, provider failure records nothing, completed Firecrawl results retained, elapsed time formats per provider.

### Composition and consumers

- [ ] 2.9 Add `build_website_crawl_services` in `extensions/application_services/data_sources.py`; expose `website_crawl` and `website_jobs`; delete `build_website_service` and `DataSourceServices.website`; pass `website_jobs` into `knowledge.py`. Verify: targeted tests `extensions/test_ext_application_services.py`.
- [ ] 2.10 Move consumers to the slice and translate `WebsiteCrawlError` at each boundary: `knowledge/indexing/adapters/{sources,estimate,execution}.py`, `knowledge/documents/adapters.py`, `extraction/processor.py`, `tasks/sync_website_document_indexing_task.py`, `tasks/clean_dataset_task.py`. Drop the per-provider key switch in `extraction/processor.py` in favor of `ProviderPage`. Reuse the provider enum in `knowledge_fs/initial_source_import.py` and `provider_service.py`. Verify: targeted tests for each touched module; messages asserted unchanged.

### Transport

- [ ] 2.11 Rewrite `controllers/console/datasets/website.py`: `@console_account_admission()`, payload → `StartCrawlCommand`, one use case per handler, catch only `WebsiteCrawlError`; move the `CrawledPage` and `ScrapedPage` response schemas into the controller under the same names; rename the HTTP error to `WebsiteCrawlRequestError` (code `crawl_failed`, 500); document validation failures as 422 and drop the duplicate `provider` param doc. Verify: targeted controller tests `controllers/console/datasets/test_website.py`: admission injects the workspace, each slice error maps to `crawl_failed` with its message, an unexpected exception is not mapped, and an invalid provider returns 422.
- [ ] 2.12 Remove `controllers.console.datasets.website` from the `SimpleNamespace` stub in `tests/unit_tests/controllers/conftest.py`. Verify: controller test suite passes.

### Deletion and boundaries

- [ ] 2.13 Delete `website_service.py`, `firecrawl.py`, `watercrawl_client.py`, `watercrawl_provider.py`, `watercrawl_exceptions.py`, `website_crawl_cache.py`, `entities/website.py`, `services/dataset_storage_cleanup_service.py`, their tests, and the `TID251` exemption. Verify: `grep -rn "website_service\|website_crawl_cache\|dataset_storage_cleanup_service\|watercrawl_provider\|WebsiteService\b" api` returns nothing.
- [ ] 2.14 Add the two import-boundary contracts to `api/.importlinter` and remove any baseline exception that names a deleted module. Verify: `make lint` (ruff and import-linter) passes.

### Contract and final checks

- [ ] 2.15 Regenerate API contracts and the Markdown reference: `pnpm -C packages/contracts gen-api-contract` and the Markdown refresh in `api/README.md`. Verify: the diff is limited to the two 400 → 422 entries and the duplicate `provider` param; `errors.gen.ts` unchanged.
- [ ] 2.16 Run `make lint`, `make type-check`, and the targeted suites for every path above. Verify: all pass; record the commands and results in the PR description.
- [ ] 2.17 Run `openspec validate refactor-website-crawl-slice --strict` in CI or locally (the CLI could not be installed in the authoring environment). Verify: validation passes.
- [ ] 2.18 Open one PR against `main` with the project attribution lines, linking langgenius/dify#39993 and ENG-1611.

## Scenario-to-test map

Filled in during implementation (task 1.3).
