# Tasks

Verification commands run from the repository root. "Targeted tests" means `make test TARGET_TESTS=./api/tests/unit_tests/<path>`.

## 1. Acceptance

- [x] 1.1 Confirm no executable Gherkin applies: the delta spec has Markdown scenarios only.
- [x] 1.2 Pin storage keys, Redis keys, the receipt JSON, and provider-instance hashes captured from `main`. Verify: `repositories/data_source/test_website_crawl_job_repository.py`, `domain/website_crawl/test_provider.py`.
- [x] 1.3 Keep the scenario-to-test map below current.

## 2. Implementation and Verification

- [x] 2.1 Domain: `api/domain/website_crawl/{provider,job_ref,errors}.py`. Verify: `domain/website_crawl/`.
- [x] 2.2 Job repository over injected storage and Redis. Verify: `repositories/data_source/test_website_crawl_job_repository.py`.
- [x] 2.3 Document repository reads: `list_dataset_website_sources`, `list_website_sources_of_jobs`. Verify: `repositories/knowledge/test_document_repository.py`.
- [x] 2.4 Provider gateways and the credential gateway. Verify: `services/data_source/website_crawl/gateways/`.
- [x] 2.5 Contracts and errors. Verify: `test_contracts.py`, `test_errors.py`.
- [x] 2.6 One service per capability: `access`, `claiming`, `stored_sources`, `pages`, `crawling`, `retention`. Verify: the mirrored test module of each.
- [x] 2.7 Composition: `build_website_crawl_services` and the three worker builders. Verify: `extensions/test_ext_application_services.py`.
- [x] 2.8 Consumers translate crawl errors at their own boundary. Verify: `services/knowledge/documents/test_source_authorization.py`, `services/knowledge/indexing/adapters/test_sources.py`, `services/extraction/test_processor.py`.
- [x] 2.9 Controller: admission, one use case per handler, 422 documented. Verify: `controllers/console/datasets/test_website.py`.
- [x] 2.10 Delete the old service, helper modules, and their tests.
- [x] 2.11 Three import-boundary contracts. Verify: `lint-imports`.
- [x] 2.12 Regenerate the API contracts and the Markdown reference.
- [x] 2.13 Run `make lint`, `make type-check`, and the unit suite.
- [x] 2.14 Run `openspec validate refactor-website-crawl-slice --strict`.

## Scenario-to-test map

Paths are relative to `api/tests/unit_tests/`. `crawl/` stands for `services/data_source/website_crawl/`.

| Scenario                                                        | Test                                                                                                                              |
| --------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------- |
| Any workspace role may crawl                                    | `controllers/console/datasets/test_website.py::test_starts_a_crawl_for_the_admitted_workspace`                                    |
| Account without an active workspace is rejected before crawling | `controllers/console/test_flask_admission.py::test_workspace_less_session_is_rejected_by_console_profile_without_revocation`      |
| Multi-page crawl returns a job handle                           | `crawl/test_crawling.py::test_returns_the_job_and_records_that_the_workspace_started_it`                                          |
| Jina Reader single page returns content immediately             | `crawl/test_crawling.py::test_a_jina_single_page_is_returned_as_sent_and_records_no_job`                                          |
| Missing URL or options is rejected                              | `crawl/test_crawling.py::test_requires_a_url_before_anything_else`, `::test_requires_options`                                     |
| Unsupported provider is rejected                                | `controllers/console/datasets/test_website.py::test_rejects_an_invalid_payload_before_calling_the_use_case`                       |
| Provider rejects the crawl                                      | `crawl/test_crawling.py::test_records_nothing_when_the_provider_rejects_the_request`                                              |
| Started job is owned by the starting workspace                  | `crawl/test_claiming.py::test_a_recorded_job_is_claimed_without_asking_the_provider`                                              |
| Malformed job identifier is rejected                            | `crawl/test_crawling.py::test_a_malformed_job_id_is_refused`                                                                      |
| Progress of a running job                                       | `crawl/test_crawling.py::test_reports_the_progress_of_a_job_the_workspace_started`                                                |
| Completed Firecrawl results are retained for import             | `crawl/test_crawling.py::test_completed_firecrawl_results_are_retained_and_timed_from_the_start_marker`                           |
| Unrecorded Jina Reader job is refused                           | `crawl/test_claiming.py::test_an_unrecorded_jina_job_is_refused`                                                                  |
| Another workspace cannot read a job it did not start            | `crawl/test_claiming.py::test_an_unrecorded_job_the_provider_does_not_confirm_stays_unclaimed`                                    |
| Provider endpoint changed after the job started                 | `crawl/test_claiming.py::test_a_job_recorded_on_another_endpoint_is_not_evidence`                                                 |
| Provider outage is a crawl failure                              | `controllers/console/datasets/test_website.py::test_reports_each_crawl_failure_with_its_message`                                  |
| Internal fault is not reported as a crawl failure               | `controllers/console/datasets/test_website.py::test_website_crawl_api_does_not_disguise_an_unexpected_failure_as_a_crawl_failure` |
| Document creation pins the provider instance                    | `services/knowledge/documents/test_source_authorization.py::test_a_claimed_job_is_written_with_the_endpoint_it_ran_on`            |
| Legacy stored source without an instance must be recrawled      | `crawl/test_stored_sources.py::test_a_job_stored_without_its_endpoint_fails_closed`                                               |
| Re-sync after an endpoint change fails                          | `crawl/test_stored_sources.py::test_rejects_a_source_recorded_on_another_endpoint`                                                |
| Referenced job keeps its records                                | `crawl/test_retention.py::test_keeps_a_job_a_document_still_references`                                                           |
| Cleanup failure does not fail the crawl                         | `crawl/test_crawling.py::test_a_failing_cleanup_does_not_fail_the_crawl`                                                          |
| Records written before the migration remain valid               | `repositories/data_source/test_website_crawl_job_repository.py::test_receipt_written_by_an_earlier_release_is_found`              |
