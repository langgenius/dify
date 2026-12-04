"""WaterCrawl gateway."""

import json
from collections.abc import Generator, Iterator
from datetime import datetime
from typing import Any
from urllib.parse import urljoin

import httpx

from services.data_source.website_crawl.contracts import (
    CrawledPage,
    CrawlOptions,
    ProviderCrawlProgress,
    ProviderCrawlStart,
    ProviderCredential,
    ProviderPage,
)
from services.data_source.website_crawl.errors import WebsiteCrawlJobError, WebsiteCrawlProviderError
from services.data_source.website_crawl.gateways.http import SsrfSafeHttp, provider_failures

_REQUEST_TIMEOUT = httpx.Timeout(30.0, connect=5.0)
# The crawl-status stream is a long-lived SSE connection that can stay open for the whole crawl, so it
# keeps an unbounded read while still capping the initial connection.
_STREAM_TIMEOUT = httpx.Timeout(None, connect=10.0)
_RESULTS_PAGE_SIZE = 100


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
        if options.crawl_sub_pages:
            spider_options["page_limit"] = options.limit
            spider_options["max_depth"] = options.max_depth
            spider_options["include_paths"] = list(options.include_paths)
            spider_options["exclude_paths"] = list(options.exclude_paths)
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
            return ProviderCrawlStart(status="active", job_id=result.get("uuid"))

    def get_progress(self, credential: ProviderCredential, job_id: str) -> ProviderCrawlProgress:
        return self._read_job(credential, job_id)[0]

    def read_page(self, credential: ProviderCredential, job_id: str, url: str) -> ProviderPage | None:
        if not job_id:
            return self.scrape(credential, url, only_main_content=True)
        with provider_failures():
            for page in self._results(credential, job_id, {"url": url}):
                return page
            return None

    def scrape(self, credential: ProviderCredential, url: str, *, only_main_content: bool) -> ProviderPage:
        """Scrape one page synchronously. WaterCrawl applies its own main-content default."""
        with provider_failures():
            created = self._create_crawl_request(credential, url, {}, {})
            result = None
            for event in self._monitor(credential, created["uuid"]):
                if event["type"] == "result":
                    result = event["data"]
                    break
            if not isinstance(result, dict):
                raise WebsiteCrawlProviderError("Invalid scrape response. Expected a JSON dictionary.")
            return _page(result)

    def verify_job(self, credential: ProviderCredential, job_id: str) -> None:
        if self._read_job(credential, job_id)[1] != job_id:
            raise WebsiteCrawlJobError("Crawl job response does not match requested job")

    def _read_job(self, credential: ProviderCredential, job_id: str) -> tuple[ProviderCrawlProgress, object]:
        """Return the job's progress and the job identifier WaterCrawl reported for it."""
        with provider_failures():
            response = self._json(self._request(credential, "GET", f"/api/v1/core/crawl-requests/{job_id}/"))
            remote_status = response["status"]
            pages: tuple[ProviderPage, ...] = ()
            if remote_status in {"new", "running"}:
                status = "active"
            elif remote_status == "finished":
                status = "completed"
                pages = tuple(self._results(credential, job_id, {}))
            elif remote_status in {"canceling", "canceled", "failed"}:
                status = "error"
            else:
                raise WebsiteCrawlProviderError(f"Unknown WaterCrawl status: {remote_status!r}")

            elapsed_seconds: float = 0
            duration = response.get("duration")
            if duration:
                parsed = datetime.strptime(duration, "%H:%M:%S.%f")
                elapsed_seconds = (
                    parsed.hour * 3600 + parsed.minute * 60 + parsed.second + parsed.microsecond / 1_000_000
                )
            progress = ProviderCrawlProgress(
                status=status,
                total=response.get("options", {}).get("spider_options", {}).get("page_limit", 1),
                current=response.get("number_of_documents", 0),
                pages=tuple(
                    CrawledPage(
                        title=page.title,
                        description=page.description,
                        source_url=page.source_url,
                        markdown=page.content,
                    )
                    for page in pages
                ),
                elapsed_seconds=elapsed_seconds,
            )
            return progress, response.get("uuid")

    def _results(self, credential: ProviderCredential, job_id: str, query: dict[str, Any]) -> Generator[ProviderPage]:
        page_number = 0
        while True:
            page_number += 1
            response = self._json(
                self._request(
                    credential,
                    "GET",
                    f"/api/v1/core/crawl-requests/{job_id}/results/",
                    params={**query, "prefetched": "true", "page": page_number, "page_size": _RESULTS_PAGE_SIZE},
                )
            )
            if not response["results"]:
                break
            for result in response["results"]:
                yield _page(result)
            if response["next"] is None:
                break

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
        return self._json(self._request(credential, "POST", "/api/v1/core/crawl-requests/", data=data))

    def _monitor(self, credential: ProviderCredential, job_id: str) -> Iterator[dict[str, Any]]:
        """Yield the events of a crawl's status stream until the stream ends."""
        response = self._request(
            credential,
            "GET",
            f"/api/v1/core/crawl-requests/{job_id}/status/",
            params={"prefetched": "true"},
            stream=True,
        )
        _raise_for_rejection(response)
        media_type = response.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if media_type != "text/event-stream":
            raise WebsiteCrawlProviderError("Generator expected")
        try:
            for raw_line in response.iter_lines():
                line = raw_line.decode("utf-8") if isinstance(raw_line, bytes) else raw_line
                if line.startswith("data:"):
                    yield json.loads(line[5:].strip())
        finally:
            response.close()

    def _request(
        self,
        credential: ProviderCredential,
        method: str,
        endpoint: str,
        *,
        params: dict[str, Any] | None = None,
        data: dict[str, Any] | None = None,
        stream: bool = False,
    ) -> httpx.Response:
        # With no configured base URL this is a relative URL, which the HTTP layer rejects.
        url = urljoin(credential.base_url or "", endpoint)
        return self._http.make_request(
            method,
            url,
            headers={
                "X-API-Key": credential.api_key,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "User-Agent": "WaterCrawl-Plugin",
                "Accept-Language": "en-US",
            },
            params=params,
            json=data,
            max_retries=0,
            stream_response=stream,
            timeout=_STREAM_TIMEOUT if stream else _REQUEST_TIMEOUT,
        )

    @staticmethod
    def _json(response: httpx.Response) -> dict[str, Any]:
        _raise_for_rejection(response)
        content_type = response.headers.get("Content-Type", "")
        if content_type.split(";", 1)[0].strip().lower() != "application/json":
            raise WebsiteCrawlProviderError(f"Unknown response type: {content_type}")
        try:
            return response.json() or {}
        except ValueError as error:
            raise WebsiteCrawlProviderError("Invalid JSON response from WaterCrawl") from error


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


def _page(result: dict[str, Any]) -> ProviderPage:
    if isinstance(result.get("result", {}), str):
        raise WebsiteCrawlProviderError("Invalid result object. Expected a dictionary.")
    metadata = result.get("result", {}).get("metadata", {})
    return ProviderPage(
        title=metadata.get("og:title") or metadata.get("title"),
        description=metadata.get("description"),
        source_url=result.get("url"),
        content=result.get("result", {}).get("markdown"),
    )
