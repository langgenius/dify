# API-127: data structure review

Question: the slice's data classes were mostly created for convenience. Which are worth reshaping in this refactor?

Short answer: of 18 structures, 10 are worth reshaping or deleting, 1 is borderline (I recommend doing it), and 7 should stay as they are. Nothing in the external contract changes: wire schemas, stored JSON, storage keys and messages all stay the same.

The rule I used: reshape a structure only when it is untyped, mutable, duplicated, or carries the wrong layer's concerns. Keep it when it is already a typed immutable record, or when its shape is a wire or storage format.

## Worth reshaping or deleting

| # | Today | What's wrong | New shape |
|---|---|---|---|
| 1 | `WebsiteCrawlApiRequest`, `WebsiteCrawlStatusApiRequest` (dataclasses with `from_args(dict)`) | Second copy of the controller's Pydantic payload. Built through a Pydantic → dict → dataclass round trip. Named after "Flask-RESTful parsed arguments", which no longer exist | **Delete.** The handler maps the payload straight into the command (row 2) |
| 2 | `CrawlRequest` + `CrawlOptions` (mutable dataclasses, `provider: str`, comma strings split on every call) | Mutable, provider is a bare string, include/exclude paths re-parsed by helper methods | `StartCrawlCommand(provider: WebsiteCrawlProvider, url: str, options: CrawlOptions)`, frozen. `CrawlOptions` frozen, with `include_paths` and `exclude_paths` as tuples parsed once. Same defaults: limit 1, sub-pages off, main-content off, sitemap on |
| 3 | `ScrapeRequest(provider, url, tenant_id, only_main_content)` | `tenant_id` is never read. A request object for a two-argument call | **Delete.** `scrape(credential, url, only_main_content)` takes plain arguments |
| 4 | `CrawlStatusDict`, `CrawlStatusPageDict` (TypedDicts) + `cast(...)` | Internal data passed as dicts and forced through `cast`, so the type checker verifies nothing | `ProviderCrawlProgress(status, total, current, pages: tuple[CrawledPage, ...], elapsed, retained_documents)`, frozen. Every gateway returns it |
| 5 | Provider wire types: `FirecrawlDocumentData`, `CrawlStatusResponse`, `WatercrawlDocumentData`, `CrawlJobResponse`, `WatercrawlCrawlStatusResponse`, `MapResponse`, `SearchResponse` | Provider-specific shapes leak into the shared service. `MapResponse` and `SearchResponse` belong to dead methods | Each provider's wire types become private to its gateway. The two dead ones are deleted. Gateways return only the shared records |
| 6 | Page content as `dict[str, Any]` from `get_crawl_url_data_by_ref` / `get_scrape_url_data_by_ref` | The caller has to know each provider's keys. `extraction/processor.py` switches between `"markdown"`/`"source_url"` and Jina's `"content"`/`"url"` | `ProviderPage(title, description, source_url, content)`, frozen. Each gateway normalizes its own keys, so the key switch in the extraction processor goes away. The resulting document text and metadata are the same |
| 7 | `WebsiteJobRef` (Pydantic model with a regex field), used as a domain identity, a storage schema and an extraction input at once | One class serves three roles. The identity rule lives in a Pydantic field pattern, and the job-ID rule lives somewhere else | Domain value object: frozen dataclass `WebsiteJobRef(tenant_id, provider, provider_instance_id, job_id)` that validates itself. Field names stay (including `tenant_id`), so consumers and the stored JSON keys don't change. The storage schema becomes row 13's concern |
| 8 | `WebsiteCrawlDataSourceInfo` + a second `WebsiteCrawlProvider` enum + `_website_job_ref()` returning `tuple[str, str, str \| None]` (in the cleanup service) | Third copy of the provider list. A positional tuple for a three-field record. Its job-ID check (no `/`, `\`, NUL) differs from the main one | `StoredWebsiteSource(provider, job_id, provider_instance_id \| None)`, frozen, parsed in one domain function. The lenient job-ID check is kept for stored references, on purpose, so cleanup treats old documents exactly as today |
| 9 | Credentials as `tuple[Any, Any]` (API key, raw config dict), read with `config.get("base_url")` | Fully untyped. The key name differs per provider (`firecrawl_api_key` vs `api_key`) and is chosen by an `if/elif` | `ProviderCredential(provider, api_key: str \| None, base_url: str \| None, instance_id: str)`, frozen. Built once from the raw mapping using the provider enum's `credential_key` |
| 10 | Provider as a bare string, with the set `{"firecrawl","watercrawl","jinareader"}` copied in 6 places | Copies drift. Adding a provider means editing all of them | One `WebsiteCrawlProvider` StrEnum in the domain, carrying plugin id, credential key, default endpoint, whether it caches results and whether it can verify a job remotely. String values are unchanged |

## Borderline: I recommend doing it

| # | Today | Why it's borderline | New shape |
|---|---|---|---|
| 11 | `CrawledPage` and `ScrapedPage` are Pydantic models in the service layer that the controller uses directly as response schemas. `ScrapedPage` carries `extra="allow"` and an OpenAPI hint (`x-dify-preserve-unknown-fields`) | They work, and other slices also keep Pydantic models in service entities. But a response-schema hint is a transport concern sitting in the service | The service returns a frozen `CrawledPage` record and passes the Jina page through as a mapping. The Pydantic `CrawledPage` and `ScrapedPage` response models move to the controller under the same names, so the generated schema is identical. Cost: about 30 lines |

## Keep as is

| # | Structure | Why keep |
|---|---|---|
| 12 | `WebsiteCrawlPayload`, `WebsiteCrawlStatusQuery` (controller, Pydantic) | This is the wire contract. `options: dict[str, object]` is loose, but typing it would change the published request schema, which is out of scope |
| 13 | `WebsiteCrawlReceipt` (Pydantic, `extra="forbid"`, stored as JSON in object storage) | It is a stored format. Receipts written before the deploy must still parse, so the shape stays byte-for-byte. It only moves into the repository as its private storage schema |
| 14 | `WebsiteCrawlStartedResponse`, `WebsitePageCrawledResponse`, `WebsiteCrawlResponse`, `WebsiteCrawlProgressResponse` (controller) | Response contract. Unchanged |
| 15 | `CrawlStarted`, `PageCrawled`, `CrawlProgress` (frozen dataclasses) | Already typed, immutable use-case results. They move into `contracts.py`. One small tidy-up: `CrawlProgress.data` becomes a tuple. `time_consuming: str \| float \| None` stays, because Firecrawl reports a string like `"12.34"` and the others a number, and the response must not change |
| 16 | `WebsiteJobSelection(provider, job_id)` (frozen dataclass) | Already the right shape for "what the caller picked". `provider` stays a string here because it arrives from stored and user data. It is parsed into the enum inside the use case |
| 17 | Knowledge-side types: `knowledge_entities.WebsiteInfo`, `DocumentWriteWebsiteSource`, `extraction.contracts.WebsiteInfo` | They belong to the knowledge and extraction slices, not this one. Only their import of `WebsiteJobRef` changes |
| 18 | Storage and Redis key layouts | Stored format. Unchanged. The builder functions move into the repository |

## One new type

`ClaimDecision` in the domain: the result of the ownership rule (claimed, needs remote proof, or refused with a reason). It replaces a chain of early returns and raises spread across three private methods, so the rule can be tested as plain values.

## Effect on the plan

Rows 1–10 are already in `design.md` (decisions 1–3). Rows 6, 8 and 11 add detail the design did not spell out. If you approve this review, I'll add those three to `design.md` before coding.
