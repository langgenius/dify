from collections.abc import Generator
from contextlib import contextmanager
from http import HTTPStatus

from flask_restx import Resource
from pydantic import BaseModel, ConfigDict, Field, RootModel, field_validator

from controllers.common.schema import query_params_from_model, register_response_schema_models, register_schema_models
from controllers.console import console_ns
from controllers.console.datasets.error import WebsiteCrawlCredentialRequestError, WebsiteCrawlRequestError
from controllers.console.flask_admission import console_account_admission
from controllers.console.wraps import model_validate
from domain.website_crawl.provider import WebsiteCrawlProvider
from extensions.ext_application_services import application_services
from fields.base import ResponseModel
from libs.external_api import error_responses
from libs.helper import HttpUrlStr, dump_response
from machinery.context import RequestContext
from services.credentials.refresh import CredentialRefreshUnavailableError
from services.data_source.website_crawl.contracts import CrawlOptions, StartCrawlCommand
from services.data_source.website_crawl.errors import WebsiteCrawlCredentialError, WebsiteCrawlError


class WebsiteCrawlPayload(BaseModel):
    provider: WebsiteCrawlProvider
    url: HttpUrlStr
    options: CrawlOptions

    @field_validator("options", mode="before")
    @classmethod
    def _require_options(cls, value: object) -> object:
        """Reject an empty option object; any other value is left to the ``CrawlOptions`` validation."""
        if value == {}:
            raise ValueError("Options are required")
        return value


class WebsiteCrawlStatusQuery(BaseModel):
    provider: WebsiteCrawlProvider


class CrawledPage(BaseModel):
    title: str | None
    description: str | None
    source_url: str | None
    markdown: str | None


class ScrapedPage(BaseModel):
    # Remote page providers may return additional content fields. Keep those fields
    # when generated clients validate the response instead of stripping them.
    model_config = ConfigDict(
        extra="allow",
        json_schema_extra={"x-dify-preserve-unknown-fields": True},
    )

    title: str | None = None
    description: str | None = None
    url: str | None = None
    content: str | None = None


class WebsiteCrawlStartedResponse(ResponseModel):
    status: str
    job_id: str


class WebsitePageCrawledResponse(ResponseModel):
    status: str
    data: ScrapedPage


class WebsiteCrawlResponse(RootModel[WebsiteCrawlStartedResponse | WebsitePageCrawledResponse]):
    """A remote crawl job or the immediately available single-page content."""


class WebsiteCrawlProgressResponse(ResponseModel):
    status: str
    job_id: str
    total: int
    current: int
    data: list[CrawledPage]
    time_consuming: str | float | None = Field(default=None, exclude_if=lambda value: value is None)


register_schema_models(console_ns, WebsiteCrawlPayload, WebsiteCrawlStatusQuery)
register_response_schema_models(console_ns, WebsiteCrawlResponse, WebsiteCrawlProgressResponse)


@contextmanager
def _crawl_errors() -> Generator[None]:
    """Report a credential the workspace must fix as 400, and any other crawl failure as the legacy 500.

    Both carry the failure as their message. These routes have always reported a temporarily unavailable
    credential refresh as the 500, not as the 503 other routes give it.
    """
    try:
        yield
    except WebsiteCrawlCredentialError as error:
        raise WebsiteCrawlCredentialRequestError(str(error)) from error
    except (WebsiteCrawlError, CredentialRefreshUnavailableError) as error:
        raise WebsiteCrawlRequestError(str(error)) from error


@console_ns.route("/website/crawl")
class WebsiteCrawlApi(Resource):
    @error_responses(WebsiteCrawlRequestError, WebsiteCrawlCredentialRequestError)
    @console_ns.doc("crawl_website")
    @console_ns.doc(description="Crawl website content")
    @console_ns.expect(console_ns.models[WebsiteCrawlPayload.__name__])
    @console_ns.response(200, "Website crawl initiated successfully", console_ns.models[WebsiteCrawlResponse.__name__])
    @console_ns.response(HTTPStatus.UNPROCESSABLE_ENTITY, "Invalid crawl parameters")
    @console_account_admission()
    @model_validate(WebsiteCrawlPayload)
    def post(self, req_data: WebsiteCrawlPayload, request_context: RequestContext) -> tuple[dict[str, object], int]:
        with _crawl_errors():
            command = StartCrawlCommand(provider=req_data.provider, url=req_data.url, options=req_data.options)
            result = application_services().data_sources.website_crawl.start_crawl(request_context, command)
        return dump_response(WebsiteCrawlResponse, result, exclude_unset=True), 200


@console_ns.route("/website/crawl/status/<string:job_id>")
class WebsiteCrawlStatusApi(Resource):
    @error_responses(WebsiteCrawlRequestError, WebsiteCrawlCredentialRequestError)
    @console_ns.doc("get_crawl_status")
    @console_ns.doc(description="Get website crawl status")
    @console_ns.doc(params={"job_id": "Crawl job ID", "provider": "Crawl provider (firecrawl/watercrawl/jinareader)"})
    @console_ns.doc(params=query_params_from_model(WebsiteCrawlStatusQuery))
    @console_ns.response(
        200, "Crawl status retrieved successfully", console_ns.models[WebsiteCrawlProgressResponse.__name__]
    )
    @console_ns.response(HTTPStatus.UNPROCESSABLE_ENTITY, "Invalid provider")
    @console_account_admission()
    @model_validate(WebsiteCrawlStatusQuery)
    def get(
        self, req_data: WebsiteCrawlStatusQuery, request_context: RequestContext, job_id: str
    ) -> tuple[dict[str, object], int]:
        with _crawl_errors():
            result = application_services().data_sources.website_crawl.get_crawl_status(
                request_context,
                provider=req_data.provider,
                job_id=job_id,
            )
        return dump_response(WebsiteCrawlProgressResponse, result), 200
