"""Local Jina jobs through the real use cases, provider gateway and scoped job repository."""

import datetime
import json

import httpx
import pytest

from domain.website_crawl.job_ref import WebsiteJobRef
from domain.website_crawl.provider import WebsiteCrawlProvider
from machinery.context import RequestContext
from services.data_source.website_crawl.contracts import (
    CrawledPage,
    CrawlProgress,
    CrawlStarted,
    StartCrawlCommand,
    WebsiteSourceMode,
)
from services.data_source.website_crawl.errors import WebsiteCrawlCredentialError, WebsiteCrawlJobError
from services.data_source.website_crawl.jina_crawl import JINA_CRAWL_TIMEOUT
from tests.unit_tests.services.data_source.website_crawl.conftest import NOW, TENANT, CrawlWorld

JINA = WebsiteCrawlProvider.JINA_READER
ROOT = "https://docs.example.com/start"
CHILD = "https://docs.example.com/child"
BROKEN = "https://docs.example.com/broken"
LEAF = "https://docs.example.com/leaf"
PAGES = (
    CrawledPage(title="Start", description=None, source_url=ROOT, markdown="Start content"),
    CrawledPage(title="Child", description=None, source_url=CHILD, markdown="Child content"),
    CrawledPage(title="Leaf", description=None, source_url=LEAF, markdown="Leaf content"),
)


def _start(world: CrawlWorld, context: RequestContext, *, limit: int = 4) -> CrawlStarted:
    started = world.crawling.start_crawl(
        context, StartCrawlCommand(provider=JINA, url=ROOT, options={"crawl_sub_pages": True, "limit": limit})
    )
    assert isinstance(started, CrawlStarted)
    return started


def _deliver(world: CrawlWorld) -> None:
    [(ref, url, limit, _)] = world.jina_tasks
    world.jina_worker.run(ref.workspace_id, ref.job_id, url, limit)


def test_a_bounded_subpage_crawl_is_polled_and_imported_without_rereading(
    world: CrawlWorld, context: RequestContext
) -> None:
    links = {
        ROOT: {
            "Child": CHILD,
            "Child section": f"{CHILD}#section",
            "External": "https://other.example.org/page",
            "Broken": BROKEN,
        },
        CHILD: {"Start": ROOT, "Leaf": LEAF, "Extra": "https://docs.example.com/extra"},
        LEAF: {},
    }
    pages = {page.source_url: page for page in PAGES}

    def handler(request: httpx.Request) -> httpx.Response:
        assert (request.method, str(request.url)) == ("POST", "https://r.jina.ai/")
        assert request.headers["Authorization"] == "Bearer refreshed-key"
        assert request.headers["X-With-Links-Summary"] == "all"
        url = json.loads(request.content)["url"]
        if url == BROKEN:
            return httpx.Response(404)
        page = pages[url]
        return httpx.Response(
            200,
            json={
                "code": 200,
                "data": {
                    "finalUrl": page.source_url,
                    "title": page.title,
                    "content": page.markdown,
                    "httpStatus": 200,
                    "links": links[url],
                },
            },
        )

    world.jina_handler = handler
    started = _start(world, context)
    ref = world.ref(JINA, started.job_id)
    assert world.jina_tasks == [(ref, ROOT, 4, 600)]
    assert world.job_store.receipt_created_at(ref) == NOW
    assert world.jina_requests == []
    assert world.crawling.get_crawl_status(context, provider=JINA, job_id=ref.job_id).status == "active"

    other = RequestContext(request_id="other", trace_id=None, account_id="other", active_workspace_id="tenant-2")
    with pytest.raises(WebsiteCrawlJobError, match="provider instance is not recorded"):
        world.crawling.get_crawl_status(other, provider=JINA, job_id=ref.job_id)
    with pytest.raises(WebsiteCrawlJobError, match="provider instance is not recorded"):
        world.claims.resolve_job_ref(workspace_id="tenant-2", provider=JINA, job_id=ref.job_id)

    # The local storage backend can expose an incomplete result while a worker is writing.
    receipt_key = next(key for key in world.storage.objects if key.endswith(".receipt.json"))
    result_key = receipt_key.removesuffix(".receipt.json") + ".json"
    world.storage.save(result_key, b"{")
    assert world.crawling.get_crawl_status(context, provider=JINA, job_id=ref.job_id).status == "active"

    with world.job_store.hold_jina_worker_lock(ref, timeout=600) as acquired:
        assert acquired
        _deliver(world)
        assert world.jina_requests == []

    world.configure(JINA, api_key="refreshed-key")
    world.clock.advance(seconds=2)
    _deliver(world)
    _deliver(world)

    progress = world.crawling.get_crawl_status(context, provider=JINA, job_id=ref.job_id)
    assert progress == CrawlProgress(
        status="completed", job_id=ref.job_id, total=4, current=4, data=PAGES, time_consuming=2.0
    )
    assert [json.loads(request.content)["url"] for request in world.jina_requests] == [ROOT, CHILD, BROKEN, LEAF]
    assert {request.max_retries for request in world.jina_http.sent} == {0}
    assert all(request.follow_redirects is False for request in world.jina_http.sent)
    assert world.job_store.load_jina_progress(ref) == progress

    stored = world.stored_sources.validate_stored_source(
        workspace_id=TENANT,
        source_info={"provider": JINA.value, "job_id": ref.job_id, "provider_instance_id": ref.provider_instance_id},
    )
    assert stored == world.claims.resolve_job_ref(workspace_id=TENANT, provider=JINA, job_id=ref.job_id)
    assert (
        world.pages.read_source_page(stored, CHILD, mode=WebsiteSourceMode.CRAWL, only_main_content=False) == PAGES[1]
    )
    assert (
        world.pages.read_source_page(
            stored, "https://docs.example.com/missing", mode=WebsiteSourceMode.CRAWL, only_main_content=False
        )
        is None
    )
    assert len(world.jina_requests) == 4


def test_an_expired_job_never_reads_pages(world: CrawlWorld, context: RequestContext) -> None:
    started = _start(world, context)
    world.clock.now = NOW + JINA_CRAWL_TIMEOUT

    _deliver(world)

    assert world.jina_requests == []
    assert world.crawling.get_crawl_status(context, provider=JINA, job_id=started.job_id) == CrawlProgress(
        status="failed", job_id=started.job_id, total=0, current=0, data=()
    )


@pytest.mark.parametrize("remaining_seconds", [30, 10])
def test_a_delayed_worker_in_finish_buffer_exits_without_saving_a_zero_attempt_failure(
    world: CrawlWorld, context: RequestContext, remaining_seconds: int
) -> None:
    started = _start(world, context)
    ref = world.ref(JINA, started.job_id)
    world.clock.now = NOW + JINA_CRAWL_TIMEOUT - datetime.timedelta(seconds=remaining_seconds)

    _deliver(world)

    assert world.jina_requests == []
    assert world.job_store.load_jina_progress(ref) is None
    assert world.crawling.get_crawl_status(context, provider=JINA, job_id=started.job_id).status == "active"


def test_a_worker_crossing_into_finish_buffer_after_lock_exits_without_saving_a_failure(
    world: CrawlWorld, context: RequestContext, monkeypatch: pytest.MonkeyPatch
) -> None:
    started = _start(world, context)
    ref = world.ref(JINA, started.job_id)
    world.clock.now = NOW + JINA_CRAWL_TIMEOUT - datetime.timedelta(seconds=31)
    original_load = world.job_store.load_jina_progress

    def slow_load(job_ref: WebsiteJobRef) -> CrawlProgress | None:
        world.clock.advance(seconds=2)
        return original_load(job_ref)

    monkeypatch.setattr(world.job_store, "load_jina_progress", slow_load)

    _deliver(world)

    assert world.jina_requests == []
    assert world.job_store.load_jina_progress(ref) is None


def test_a_job_that_finishes_after_its_deadline_does_not_publish_results(
    world: CrawlWorld, context: RequestContext
) -> None:
    started = _start(world, context, limit=1)

    def handler(_request: httpx.Request) -> httpx.Response:
        world.clock.now = NOW + JINA_CRAWL_TIMEOUT
        return httpx.Response(200, json={"code": 200, "data": {"content": "Late result"}})

    world.jina_handler = handler
    _deliver(world)

    assert len(world.jina_requests) == 1
    assert world.job_store.load_jina_progress(world.ref(JINA, started.job_id)) is None
    assert world.crawling.get_crawl_status(context, provider=JINA, job_id=started.job_id).status == "failed"


def test_a_job_whose_pages_all_fail_retains_its_failed_result(world: CrawlWorld, context: RequestContext) -> None:
    started = _start(world, context)
    world.jina_handler = lambda _: httpx.Response(500)
    _deliver(world)
    _deliver(world)

    progress = world.crawling.get_crawl_status(context, provider=JINA, job_id=started.job_id)
    assert progress.status == "failed"
    assert (progress.total, progress.current, progress.data) == (1, 1, ())
    assert len(world.jina_requests) == 1


def test_worker_requires_its_own_receipt_before_network_io(world: CrawlWorld, context: RequestContext) -> None:
    started = _start(world, context)

    with pytest.raises(WebsiteCrawlJobError, match="Jina Reader crawl job not found"):
        world.jina_worker.run("tenant-2", started.job_id, ROOT, 4)

    assert world.jina_requests == []


def test_a_snapshot_alone_does_not_allow_claiming_a_jina_job(world: CrawlWorld, context: RequestContext) -> None:
    ref = world.ref(JINA, "jina-" + "1" * 32)
    world.job_store.save_jina_progress(
        ref, CrawlProgress(status="completed", job_id=ref.job_id, total=1, current=1, data=(PAGES[0],))
    )

    with pytest.raises(WebsiteCrawlJobError, match="provider instance is not recorded"):
        world.crawling.get_crawl_status(context, provider=JINA, job_id=ref.job_id)


def test_a_credential_failure_becomes_a_terminal_background_failure(world: CrawlWorld, context: RequestContext) -> None:
    started = _start(world, context)
    world.credentials.error = WebsiteCrawlCredentialError("Credential unavailable")
    _deliver(world)
    world.credentials.error = None
    assert world.jina_requests == []
    assert world.crawling.get_crawl_status(context, provider=JINA, job_id=started.job_id).status == "failed"
