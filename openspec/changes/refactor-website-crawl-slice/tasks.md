# Tasks

Verification commands run from the repository root unless noted. "Targeted tests" means `make test TARGET_TESTS=./api/tests/unit_tests/<path>`.

## 1. Acceptance

- [x] 1.1 Confirm no executable Gherkin applies: the delta spec has Markdown scenarios only, because the end-to-end runner cannot provision crawl provider accounts. Verify: `grep -c '```gherkin' openspec/changes/refactor-website-crawl-slice/specs/website-crawl/spec.md` returns 0.
- [x] 1.2 Capture golden values from the current code before deleting it: storage keys, Redis keys, a receipt JSON, and the provider-instance hash for each provider and base-URL form. Verify: the values are pinned as constants in `tests/unit_tests/repositories/data_source/test_website_crawl_job_repository.py` and `tests/unit_tests/domain/website_crawl/test_provider.py`.
- [x] 1.3 Write the scenario-to-test map (spec scenario → test name) at the bottom of this file as tests are added. Verify: every scenario in the delta spec has at least one entry.

## 2. Implementation and Verification

### Domain

- [x] 2.1 Add `api/domain/website_crawl/{provider,job_ref,errors}.py`: provider enum with plugin ids, credential keys, and instance identity; job-ID format; stored-source parsing; claim policy; endpoint-changed rule. Verify: targeted tests `domain/website_crawl/`; `domain-boundary` contract passes.

### Persistence

- [x] 2.2 Add `api/repositories/data_source/website_crawl_job_repository.py` with injected storage and Redis; move the key builders and receipt model out of `website_crawl_cache.py`. Verify: targeted tests `repositories/data_source/test_website_crawl_job_repository.py`, including the 1.2 golden fixtures.
- [x] 2.3 Add `SQLAlchemyDocumentRepository.list_website_source_refs` (short session, tenant filter, optional dataset include or exclude). Verify: targeted tests `repositories/knowledge/test_document_repository.py` with cross-tenant and cross-dataset rows.

### Provider gateways

- [x] 2.4 Add `services/data_source/website_crawl/gateways/{firecrawl,watercrawl,jina_reader}.py` holding the HTTP code from `firecrawl.py`, `watercrawl_client.py`, `watercrawl_provider.py`, `watercrawl_exceptions.py`, and the Jina branches. Clients are injected, failures become `WebsiteCrawlProviderError` with today's message text, and the unused Firecrawl `map` and `search` are dropped. Verify: targeted tests `services/data_source/website_crawl/gateways/` with `httpx.MockTransport` (success, error status, malformed payload, job-ID mismatch).

### Application slice

- [x] 2.5 Add `contracts.py` (frozen records from design decision 10 and the four ports) and `errors.py`; fold in `entities/website.py`. Verify: `make type-check`.
- [x] 2.6 Add `jobs.py` (`resolve_job_ref`, `resolve_stored_job_ref`, `stored_job_ref`, `validate_stored_source`, `read_source_page`). Verify: targeted tests `services/data_source/website_crawl/test_jobs.py` with in-memory fakes, covering every ownership, endpoint-changed, and legacy-source scenario.
- [x] 2.7 Add `retention.py` (`cleanup_after_crawl_start`, `cleanup_dataset`), replacing `services/dataset_storage_cleanup_service.py`. Verify: targeted tests `test_retention.py`: referenced jobs kept, legacy refs kept, other tenants and instances untouched, storage failure propagates for dataset cleanup and is swallowed for receipt cleanup.
- [x] 2.8 Add `crawling.py` (`start_crawl`, `get_crawl_status`). Verify: targeted tests `test_crawling.py`: job handle, Jina single page with no job recorded, empty URL or options messages, provider failure records nothing, completed Firecrawl results retained, elapsed time formats per provider.

### Composition and consumers

- [x] 2.9 Add `build_website_crawl_services` in `extensions/application_services/data_sources.py`; expose `website_crawl` and `website_jobs`; delete `build_website_service` and `DataSourceServices.website`; pass `website_jobs` into `knowledge.py`. Verify: targeted tests `extensions/test_ext_application_services.py`.
- [x] 2.10 Move consumers to the slice and translate `WebsiteCrawlError` at each boundary: `knowledge/indexing/adapters/{sources,estimate,execution}.py`, `knowledge/documents/adapters.py`, `extraction/processor.py`, `tasks/sync_website_document_indexing_task.py`, `tasks/clean_dataset_task.py`. Drop the per-provider key switch in `extraction/processor.py` in favor of `ProviderPage`. Reuse the provider enum in `knowledge_fs/initial_source_import.py` and `provider_service.py`. Verify: targeted tests for each touched module; messages asserted unchanged.

### Transport

- [x] 2.11 Rewrite `controllers/console/datasets/website.py`: `@console_account_admission()`, payload → `StartCrawlCommand`, one use case per handler, catch only `WebsiteCrawlError`; move the `CrawledPage` and `ScrapedPage` response schemas into the controller under the same names; rename the HTTP error to `WebsiteCrawlRequestError` (code `crawl_failed`, 500); document validation failures as 422. Verify: targeted controller tests `controllers/console/datasets/test_website.py`: admission injects the workspace, each slice error maps to `crawl_failed` with its message, an unexpected exception is not mapped, and an invalid provider returns 422.
- [x] 2.12 Remove `controllers.console.datasets.website` from the `SimpleNamespace` stub in `tests/unit_tests/controllers/conftest.py`. Verify: controller test suite passes.

### Deletion and boundaries

- [x] 2.13 Delete `website_service.py`, `firecrawl.py`, `watercrawl_client.py`, `watercrawl_provider.py`, `watercrawl_exceptions.py`, `website_crawl_cache.py`, `entities/website.py`, `services/dataset_storage_cleanup_service.py`, their tests, and the `TID251` exemption. Verify: `grep -rn "website_service\|website_crawl_cache\|dataset_storage_cleanup_service\|watercrawl_provider\|WebsiteService\b" api` returns nothing.
- [x] 2.14 Add the three import-boundary contracts to `api/.importlinter` and remove any baseline exception that names a deleted module. Verify: `make lint` (ruff and import-linter) passes.

### Contract and final checks

- [x] 2.15 Regenerate API contracts and the Markdown reference: `pnpm -C packages/contracts gen-api-contract` and the Markdown refresh in `api/README.md`. Verify: the diff is limited to the two 400 → 422 entries; `errors.gen.ts` unchanged. Both were regenerated with the repository's generators after the second review; the only further difference is the named `WebsiteCrawlProvider` schema.
- [x] 2.16 Run `make lint`, `make type-check`, and the targeted suites for every path above. Verify: all pass; record the commands and results in the PR description.
- [x] 2.17 Run `openspec validate refactor-website-crawl-slice --strict` in CI or locally (the CLI could not be installed in the authoring environment). Verify: validation passes.
- [ ] 2.18 Open one PR against `main` with the project attribution lines, linking langgenius/dify#39993 and ENG-1611.

### Second review

- [x] 2.19 Carry provider traits on the `WebsiteCrawlProvider` members; type `provider` as the enum from the request models inward; add `CrawlStatus`. Verify: `domain/website_crawl/test_provider.py`, `controllers/console/datasets/test_website.py`, `test_crawling.py`.
- [x] 2.20 Move the page-reading rule into `WebsiteJobService.read_source_page`, put `stored_job_ref` on the job service and its consumer port, and reshape the credential port as `read_credential` behind `DatasourceCredentialGateway`. Verify: `test_jobs.py`, `gateways/test_credentials.py`, `services/extraction/test_processor.py`, `services/knowledge/indexing/adapters/test_sources.py`.
- [x] 2.21 Remove `_LEGACY_WEBSITE_PLUGIN_IDS`; add `build_website_crawl_retention_for_worker` and use the worker builders from `execution.py` and `clean_dataset_task.py`. Verify: `extensions/test_ext_application_services.py`, `tasks/test_clean_dataset_task.py`.
- [x] 2.22 Regenerate the Markdown reference and `packages/contracts/generated/api/console/website/*` with the repository's generators. Verify: the diff is limited to the named `WebsiteCrawlProvider` schema.

### Layer boundary audit

- [x] 2.23 Import crawl domain types from `domain.website_crawl`, stop re-exporting them from `contracts.py`, and remove the `website-crawl-domain-privacy` contract. Verify: `lint-imports`.
- [x] 2.24 Move the endpoint-changed and job-not-found checks, the instance-less stored-source rule, and stored-source parsing out of the domain; give `stored_job_ref` an optional provider instance and drop `resolve_stored_job_ref`. Verify: `domain/website_crawl/test_job_ref.py`, `test_jobs.py`, `repositories/knowledge/test_document_repository.py`, `services/knowledge/indexing/adapters/test_sources.py`.
- [x] 2.25 Express the retention reference rule once as `StoredWebsiteSource.may_reference`; stop branching on provider traits in the job repository; return `StoredProviderCredential` from the credential port. Verify: `test_retention.py`, `repositories/data_source/test_website_crawl_job_repository.py`, `gateways/test_credentials.py`.

### Alignment with the other refactor PRs

- [x] 2.26 Keep application records data only: `parse_crawl_options` in `crawling.py` and `_read_stored_source_identity` in `jobs.py` replace the record classmethods; the document repository reads its own stored source fields. Verify: `test_crawling.py`, `test_jobs.py`, `repositories/knowledge/test_document_repository.py`.
- [x] 2.27 Rename the controller contract to `console-website-crawl-controller-boundary`, translate crawl failures in one `_crawl_errors()` context manager, and name owner ids `workspace_id` in the slice's ports and use cases. Verify: `lint-imports`, `controllers/console/datasets/test_website.py`.
- [x] 2.28 Use the real job service over the crawl fakes instead of autospec mocks in `services/knowledge/indexing/adapters/test_execution.py` and `test_estimate.py`. Verify: both test modules.

### Review follow-up

- [x] 2.29 Refuse a stored credential whose `base_url` or API key is not text instead of reading it as missing and falling back to the provider's public endpoint, and keep the datasource plugin id and API key field of each provider in the credential gateway instead of the domain enum. Verify: `services/data_source/website_crawl/gateways/test_credentials.py`.
- [x] 2.30 Refuse `includes` or `excludes` that are not text instead of starting the crawl without the filter. Verify: `services/data_source/website_crawl/test_crawling.py`.
- [x] 2.31 Report a start marker and retained results as separate evidence; `decide_claim` accepts retained results only for a provider that retains completed results. Verify: `domain/website_crawl/test_job_ref.py`, `repositories/data_source/test_website_crawl_job_repository.py`.
- [x] 2.32 Group stored sources by job before the retention checks, so cleanup compares each job only with its own sources. Verify: `services/data_source/website_crawl/test_retention.py`.
- [x] 2.33 Correct the running WaterCrawl progress scenario: pages are listed only once the job completed.

## Scenario-to-test map

Paths are relative to `api/tests/unit_tests/`.

| Scenario                                                        | Test                                                                                                                                                                                                                                                                      |
| --------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Any workspace role may crawl                                    | `controllers/console/datasets/test_website.py::TestWebsiteCrawlApi::test_starts_a_crawl_for_the_admitted_workspace` (the handlers declare `console_account_admission()` with no role check; admission itself is covered by `controllers/console/test_flask_admission.py`) |
| Account without an active workspace is rejected before crawling | `controllers/console/test_flask_admission.py::test_workspace_less_session_is_rejected_by_console_profile_without_revocation`, `::test_workspace_required_reads_do_not_provision`                                                                                          |
| Multi-page crawl returns a job handle                           | `services/data_source/website_crawl/test_crawling.py::TestStartCrawl::test_returns_the_job_and_records_that_the_workspace_started_it`                                                                                                                                     |
| Jina Reader single page returns content immediately             | `test_crawling.py::TestStartCrawl::test_a_jina_single_page_is_returned_as_sent_and_records_no_job`; `controllers/console/datasets/test_website.py::TestWebsiteCrawlApi::test_single_page_response_preserves_nullable_and_extra_fields`                                    |
| Missing URL or options is rejected                              | `test_crawling.py::TestStartCrawl::test_requires_a_url`, `::test_options_are_required`                                                                                                                                                                                    |
| Unsupported provider is rejected                                | `controllers/console/datasets/test_website.py::TestWebsiteCrawlApi::test_rejects_an_invalid_payload_before_calling_the_use_case`, `TestWebsiteCrawlStatusApi::test_rejects_an_unknown_provider_before_calling_the_use_case`                                               |
| Provider rejects the crawl                                      | `test_crawling.py::TestStartCrawl::test_records_nothing_when_the_provider_rejects_the_request`; `gateways/test_firecrawl.py::TestStartCrawl::test_reports_a_rejection_with_the_providers_reason`                                                                          |
| Started job is owned by the starting workspace                  | `test_crawling.py::TestStartCrawl::test_returns_the_job_and_records_that_the_workspace_started_it`, `::test_the_job_belongs_to_the_endpoint_the_credential_points_to`                                                                                                     |
| Malformed job identifier is rejected                            | `test_crawling.py::TestStartCrawl::test_records_nothing_for_a_job_id_that_is_unsafe_to_record`, `TestGetCrawlStatus::test_a_malformed_job_id_is_refused`                                                                                                                  |
| Progress of a running job                                       | `test_crawling.py::TestGetCrawlStatus::test_reports_the_progress_of_a_job_the_workspace_started`                                                                                                                                                                          |
| Completed Firecrawl results are retained for import             | `test_crawling.py::TestGetCrawlStatus::test_completed_firecrawl_results_are_retained_and_timed_from_the_start_marker`; `test_jobs.py::TestReadSourcePageFromItsJob::test_firecrawl_pages_come_from_the_retained_results`                                                  |
| Unrecorded Jina Reader job is refused                           | `test_crawling.py::TestGetCrawlStatus::test_an_unknown_jina_job_is_refused`                                                                                                                                                                                               |
| Another workspace cannot read a job it did not start            | `test_crawling.py::TestGetCrawlStatus::test_a_job_of_another_workspace_needs_the_provider_to_confirm_access`                                                                                                                                                              |
| Provider endpoint changed after the job started                 | `test_jobs.py::TestResolveJobRef::test_a_job_recorded_on_another_endpoint_is_not_evidence`                                                                                                                                                                                |
| Provider outage is a crawl failure                              | `controllers/console/datasets/test_website.py::TestWebsiteCrawlApi::test_reports_each_crawl_failure_with_its_message`; `gateways/test_*.py::*::test_reports_a_network_failure`                                                                                            |
| Internal fault is not reported as a crawl failure               | `controllers/console/datasets/test_website.py::*::test_does_not_disguise_an_unexpected_failure_as_a_crawl_failure`                                                                                                                                                        |
| Document creation pins the provider instance                    | `test_jobs.py::TestResolveJobRef::*`; `services/knowledge/indexing/adapters/test_sources.py::test_datasource_adapters_resolve_file_website_and_notion_inputs`                                                                                                             |
| Legacy stored source without an instance must be recrawled      | `test_jobs.py::TestValidateStoredSource::test_a_job_stored_without_its_endpoint_fails_closed`, `TestResolveStoredJobRef::test_a_job_stored_without_its_endpoint_fails_closed`                                                                                             |
| Re-sync after an endpoint change fails                          | `test_jobs.py::TestValidateStoredSource::test_rejects_a_source_recorded_on_another_endpoint`, `TestReadSourcePageFromItsJob::test_a_job_recorded_on_another_endpoint_is_not_read`                                                                                         |
| Referenced job keeps its records                                | `test_retention.py::TestCleanupAfterCrawlStart::test_keeps_a_job_a_document_still_references`, `::test_a_reference_stored_without_its_endpoint_protects_the_job`                                                                                                          |
| Cleanup failure does not fail the crawl                         | `test_crawling.py::TestStartCrawl::test_a_failing_cleanup_does_not_fail_the_crawl`; `test_retention.py::TestCleanupAfterCrawlStart::test_a_storage_failure_is_swallowed`                                                                                                  |
| Records written before the migration remain valid               | `repositories/data_source/test_website_crawl_job_repository.py::TestPersistedFormat::*`; `domain/website_crawl/test_provider.py::test_instance_id_matches_the_recorded_identity`                                                                                          |
