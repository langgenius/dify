"""WaterCrawl gateway."""

import json
from collections.abc import Generator
from datetime import datetime
from enum import StrEnum
from typing import Any
from urllib.parse import urljoin

import httpx

from services.data_source.website_crawl.contracts import (
    CrawledPage,
    CrawlOptions,
    CrawlStatus,
    ProviderCrawlProgress,
    ProviderCrawlStart,
    ProviderCredential,
)
from services.data_source.website_crawl.errors import (
    WebsiteCrawlCredentialError,
    WebsiteCrawlJobError,
    WebsiteCrawlProviderAnswerError,
    WebsiteCrawlProviderError,
)
from services.data_source.website_crawl.gateways.http import SsrfSafeHttp, json_object, provider_failures

_REQUEST_TIMEOUT = httpx.Timeout(30.0, connect=5.0)
# The crawl-status stream is a long-lived SSE connection that can stay open for the whole crawl, so it
# keeps an unbounded read while still capping the initial connection.
_STREAM_TIMEOUT = httpx.Timeout(None, connect=10.0)
_RESULTS_PAGE_SIZE = 100
_INVALID_RESPONSE = "Invalid WaterCrawl response"
_STREAM_EXPECTED = "Generator expected"


class _JobState(StrEnum):
    """WaterCrawl's crawl request states."""

    NEW = "new"
    RUNNING = "running"
    FINISHED = "finished"
    CANCELING = "canceling"
    CANCELED = "canceled"
    FAILED = "failed"


class WaterCrawlGateway:
    def __init__(self, *, http: SsrfSafeHttp) -> None:
        self._http = http

    def start_crawl(self, credential: ProviderCredential, url: str, options: CrawlOptions) -> ProviderCrawlStart:
        spider_options: dict[str, Any] = {
            "max_depth": 1,
            "page_limit": 1,
            "allowed_domains": [],
            "exclude_paths": [],
            "include_paths": [],
        }
        # Path filters apply to a sub-page crawl only; a single-page crawl never reads them.
        if options.crawl_sub_pages:
            spider_options["page_limit"] = options.limit
            spider_options["max_depth"] = options.max_depth
            spider_options["include_paths"] = options.include_paths()
            spider_options["exclude_paths"] = options.exclude_paths()
        page_options = {
            "exclude_tags": [],
            "include_tags": [],
            "wait_time": 1000,
            "include_html": False,
            "only_main_content": options.only_main_content,
            "include_links": False,
            "timeout": 15000,
            "accept_cookies_selector": "#cookies-accept",
            "locale": "en-US",
            "actions": [],
        }
        with provider_failures():
            result = self._create_crawl_request(credential, url, spider_options, page_options)
            return ProviderCrawlStart(status=CrawlStatus.ACTIVE, job_id=result.get("uuid"))

    def get_progress(self, credential: ProviderCredential, job_id: str) -> ProviderCrawlProgress:
        return self._read_job(credential, job_id)[0]

    def read_job_page(self, credential: ProviderCredential, job_id: str, url: str) -> CrawledPage | None:
        with provider_failures():
            return next(self._results(credential, job_id, {"url": url}), None)

    def scrape(self, credential: ProviderCredential, url: str, *, only_main_content: bool) -> CrawledPage:
        """Scrape one page synchronously. WaterCrawl applies its own main-content default."""
        with provider_failures():
            created = self._create_crawl_request(credential, url, {}, {})
            job_id = created.get("uuid")
            if not isinstance(job_id, str):
                raise WebsiteCrawlProviderError(_INVALID_RESPONSE)
            events = self._monitor(credential, job_id)
            try:
                result = next((event.get("data") for event in events if event.get("type") == "result"), None)
            finally:
                # Stop reading at the first result and release the connection.
                events.close()
            if not isinstance(result, dict):
                raise WebsiteCrawlProviderAnswerError("Invalid scrape response. Expected a JSON dictionary.")
            return _page(result)

    def verify_job(self, credential: ProviderCredential, job_id: str) -> None:
        if self._read_job(credential, job_id)[1] != job_id:
            raise WebsiteCrawlJobError("Crawl job response does not match requested job")

    def _read_job(self, credential: ProviderCredential, job_id: str) -> tuple[ProviderCrawlProgress, object]:
        """Return the job's progress and the job identifier WaterCrawl reported for it."""
        with provider_failures():
            response = _json(self._get(credential, f"/api/v1/core/crawl-requests/{job_id}/"))
            if "status" not in response:
                raise WebsiteCrawlProviderError(_INVALID_RESPONSE)
            pages: tuple[CrawledPage, ...] = ()
            match response["status"]:
                case _JobState.NEW | _JobState.RUNNING:
                    status = CrawlStatus.ACTIVE
                case _JobState.FINISHED:
                    status = CrawlStatus.COMPLETED
                    pages = tuple(self._results(credential, job_id, {}))
                case _JobState.CANCELING | _JobState.CANCELED | _JobState.FAILED:
                    status = CrawlStatus.ERROR
                case remote_status:
                    raise WebsiteCrawlProviderAnswerError(f"Unknown WaterCrawl status: {remote_status!r}")

            options = json_object(response.get("options", {}), invalid=_INVALID_RESPONSE)
            spider_options = json_object(options.get("spider_options", {}), invalid=_INVALID_RESPONSE)
            progress = ProviderCrawlProgress(
                status=status,
                total=spider_options.get("page_limit", 1),
                current=response.get("number_of_documents", 0),
                pages=pages,
                elapsed_seconds=_elapsed_seconds(response.get("duration")),
            )
            return progress, response.get("uuid")

    def _results(self, credential: ProviderCredential, job_id: str, query: dict[str, Any]) -> Generator[CrawledPage]:
        page_number = 0
        has_more = True
        while has_more:
            page_number += 1
            response = _json(
                self._get(
                    credential,
                    f"/api/v1/core/crawl-requests/{job_id}/results/",
                    params={**query, "prefetched": "true", "page": page_number, "page_size": _RESULTS_PAGE_SIZE},
                )
            )
            results = response.get("results")
            if "next" not in response or not isinstance(results, list):
                raise WebsiteCrawlProviderError(_INVALID_RESPONSE)
            for result in results:
                yield _page(json_object(result, invalid=_INVALID_RESPONSE))
            has_more = bool(results) and response["next"] is not None

    def _create_crawl_request(
        self,
        credential: ProviderCredential,
        url: str,
        spider_options: dict[str, Any],
        page_options: dict[str, Any],
    ) -> dict[str, Any]:
        data = {
            "url": url,
            "options": {"spider_options": spider_options, "page_options": page_options, "plugin_options": {}},
        }
        return _json(self._post(credential, "/api/v1/core/crawl-requests/", data))

    def _monitor(self, credential: ProviderCredential, job_id: str) -> Generator[dict[str, Any]]:
        """Yield the events of a crawl's status stream until the stream ends, then close it."""
        response = self._get(
            credential,
            f"/api/v1/core/crawl-requests/{job_id}/status/",
            params={"prefetched": "true"},
            stream=True,
        )
        _raise_for_rejection(response)
        _require_event_stream(response)
        try:
            for raw_line in response.iter_lines():
                line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else raw_line
                if line.startswith("data:"):
                    yield json_object(json.loads(line[5:].strip()), invalid=_INVALID_RESPONSE)
        finally:
            response.close()

    def _get(
        self,
        credential: ProviderCredential,
        endpoint: str,
        *,
        params: dict[str, Any] | None = None,
        stream: bool = False,
    ) -> httpx.Response:
        return self._http.get(
            _url(credential, endpoint),
            headers=_headers(credential),
            params=params,
            json=None,
            max_retries=0,
            stream_response=stream,
            timeout=_STREAM_TIMEOUT if stream else _REQUEST_TIMEOUT,
        )

    def _post(self, credential: ProviderCredential, endpoint: str, data: dict[str, Any]) -> httpx.Response:
        return self._http.post(
            _url(credential, endpoint),
            headers=_headers(credential),
            params=None,
            json=data,
            max_retries=0,
            stream_response=False,
            timeout=_REQUEST_TIMEOUT,
        )


def _url(credential: ProviderCredential, endpoint: str) -> str:
    # With no configured base URL this is a relative URL, which the HTTP layer rejects.
    return urljoin(credential.base_url or "", endpoint)


def _headers(credential: ProviderCredential) -> dict[str, str]:
    if credential.api_key is None:
        raise WebsiteCrawlCredentialError("No API key provided")
    return {
        "x-api-key": credential.api_key,
        "content-type": "application/json",
        "accept": "application/json",
        "user-agent": "WaterCrawl-Plugin",
        "accept-language": "en-US",
    }


def _raise_for_rejection(response: httpx.Response) -> None:
    """Raise for an error status with the message shown to callers.

    The body may be a JSON API error or a plain-text or HTML proxy error.
    """
    if 400 <= response.status_code < 500:
        if response.status_code == 401:
            raise WebsiteCrawlProviderError(
                "WaterCrawl API key is invalid or expired. Please check your API key and try again."
            )
        try:
            body: Any = response.json()
        except ValueError:
            body = {}
        if not isinstance(body, dict):
            body = {}
        message = body.get("message") or response.text or "Unknown error occurred"
        if response.status_code == 403:
            raise WebsiteCrawlProviderError(f"You are exceeding your WaterCrawl API limits. {message}")
        raise WebsiteCrawlProviderError(f"WaterCrawlBadRequestError: {message} \n {json.dumps(body.get('errors', {}))}")
    response.raise_for_status()


def _media_type(response: httpx.Response) -> str:
    return response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()


def _json(response: httpx.Response) -> dict[str, Any]:
    _raise_for_rejection(response)
    if _media_type(response) != "application/json":
        raise WebsiteCrawlProviderError(f"Unknown response type: {response.headers.get('Content-Type', '')}")
    try:
        return json_object(response.json() or {}, invalid=_INVALID_RESPONSE)
    except ValueError as error:
        raise WebsiteCrawlProviderAnswerError("Invalid JSON response from WaterCrawl") from error


def _require_event_stream(response: httpx.Response) -> None:
    """Accept only an event stream where one was asked for."""
    media_type = _media_type(response)
    if response.status_code != 204:
        if media_type == "text/event-stream":
            return
        if media_type == "application/json":
            _json(response)
        elif media_type != "application/octet-stream":
            raise WebsiteCrawlProviderError(f"Unknown response type: {response.headers.get('Content-Type', '')}")
    raise WebsiteCrawlProviderAnswerError(_STREAM_EXPECTED)


def _elapsed_seconds(duration: object) -> float:
    if not duration:
        return 0
    if not isinstance(duration, str):
        raise WebsiteCrawlProviderError(_INVALID_RESPONSE)
    try:
        parsed = datetime.strptime(duration, "%H:%M:%S.%f")
    except ValueError as error:
        raise WebsiteCrawlProviderAnswerError(str(error)) from error
    return parsed.hour * 3600 + parsed.minute * 60 + parsed.second + parsed.microsecond / 1_000_000


def _page(result: dict[str, Any]) -> CrawledPage:
    body = result.get("result", {})
    if isinstance(body, str):
        raise WebsiteCrawlProviderAnswerError("Invalid result object. Expected a dictionary.")
    body = json_object(body, invalid=_INVALID_RESPONSE)
    metadata = json_object(body.get("metadata", {}), invalid=_INVALID_RESPONSE)
    return CrawledPage(
        title=metadata.get("og:title") or metadata.get("title"),
        description=metadata.get("description"),
        source_url=result.get("url"),
        markdown=body.get("markdown"),
    )
