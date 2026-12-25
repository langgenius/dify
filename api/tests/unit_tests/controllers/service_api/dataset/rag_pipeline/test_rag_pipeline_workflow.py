"""Exercise dataset-token admission, scoped pipeline execution and file upload through the Service API."""

import io
from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from flask.testing import FlaskClient
from flask_login import LoginManager
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from controllers.service_api import bp, flask_admission
from core.app.apps.pipeline.pipeline_generator import PipelineGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from dify_app import DifyApp
from enums.account import TenantAccountRole
from enums.creator import CreatorUserRole
from extensions.ext_application_services import build_application_services
from extensions.ext_redis import RedisClientWrapper
from models.account import Account, TenantAccountJoin
from models.dataset import Dataset, Pipeline
from models.enums import ApiTokenType, PermissionEnum
from models.model import ApiToken, DatasetApiTokenBinding
from models.oauth import DatasourceProvider
from models.workflow import Workflow
from services.data_source.credential_gateway import (
    ActorAwareDatasourceCredentialGateway,
    DatasourceCredentialNotFoundError,
)
from services.entities.upload_file import FileUploadActor, UploadFileRecord
from services.errors.file import FileTooLargeError, UnsupportedFileTypeError
from services.feature_service import FeatureService
from services.file_service import FileService
from services.knowledge.documents.contracts import (
    DocumentVectorSpaceLimitExceededError,
    DocumentVectorSpaceUnavailableError,
)
from tests.helpers.unit.model_factories import make_account, make_dataset, make_tenant, make_workflow

WORKSPACE = "10000000-0000-0000-0000-000000000001"
OWNER = "10000000-0000-0000-0000-000000000002"
DATASET = "10000000-0000-0000-0000-000000000003"
PIPELINE = "10000000-0000-0000-0000-000000000004"
CREDENTIAL = "10000000-0000-0000-0000-000000000005"
BASE = f"/v1/datasets/{DATASET}/pipeline"
FILE_URL = "/v1/datasets/pipeline/file-upload"


@pytest.fixture
def client(
    sqlite_session_factory: sessionmaker[Session],
    redis_transport: tuple[RedisClientWrapper, object],
    monkeypatch: pytest.MonkeyPatch,
) -> FlaskClient:
    def workflow(version: str) -> Workflow:
        return make_workflow(
            tenant_id=WORKSPACE,
            app_id=PIPELINE,
            created_by=OWNER,
            version=version,
            graph={
                "nodes": [
                    {
                        "id": "source",
                        "data": {
                            "type": "datasource",
                            "title": version,
                            "provider_name": "docs",
                            "provider_type": "online_drive",
                            "datasource_name": "drive",
                            "plugin_id": "tools/docs",
                            "credential_id": CREDENTIAL,
                            "datasource_parameters": {"query": {"type": "variable", "value": ["source", "query"]}},
                        },
                    },
                    {"id": "end", "data": {"type": "end"}},
                ]
            },
            rag_pipeline_variables=[
                {"variable": key, "label": key, "type": "text-input", "belong_to_node_id": "source"}
                for key in ("unused", "query")
            ],
        )

    published = workflow("published")
    pipeline = Pipeline(tenant_id=WORKSPACE, name="Pipeline", is_published=True, workflow_id=published.id)
    pipeline.id = PIPELINE
    token = ApiToken(tenant_id=WORKSPACE, type=ApiTokenType.DATASET, token="dataset-token")
    with sqlite_session_factory.begin() as session:
        session.add_all(
            [
                make_tenant(tenant_id=WORKSPACE),
                make_account(account_id=OWNER),
                TenantAccountJoin(tenant_id=WORKSPACE, account_id=OWNER, role=TenantAccountRole.OWNER, current=True),
                make_dataset(
                    dataset_id=DATASET, tenant_id=WORKSPACE, pipeline_id=PIPELINE, created_by=OWNER, enable_api=True
                ),
                token,
                pipeline,
                published,
                workflow(Workflow.VERSION_DRAFT),
            ]
        )

    def authenticate(scope: str) -> ApiToken:
        assert scope == "dataset"
        assert flask_admission.peek_service_api_bearer_token() == "dataset-token"
        return token

    monkeypatch.setattr(flask_admission, "validate_and_get_api_token", authenticate)
    app = _get_service_rag_app()
    monkeypatch.setitem(
        app.extensions,
        "application_services",
        build_application_services(
            database_client=sqlite_session_factory,
            deployment_edition=dify_config.DEPLOYMENT_EDITION,
            initialization_password="",
            redis=redis_transport[0],
        ),
    )
    result = app.test_client()
    result.environ_base["HTTP_AUTHORIZATION"] = "Bearer dataset-token"
    return result


_SERVICE_RAG_APP: DifyApp | None = None


def _get_service_rag_app() -> DifyApp:
    global _SERVICE_RAG_APP
    if _SERVICE_RAG_APP is None:
        app = DifyApp(__name__)
        LoginManager(app)
        app.register_blueprint(bp)
        _SERVICE_RAG_APP = app
    return _SERVICE_RAG_APP


@pytest.mark.parametrize(("query", "version"), [("", "published"), ("?is_published=false", Workflow.VERSION_DRAFT)])
def test_datasource_list_projects_only_token_visible_metadata(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
    query: str,
    version: str,
) -> None:
    with sqlite_session_factory.begin() as session:
        for name, visibility in (("team", PermissionEnum.ALL_TEAM), ("owner", PermissionEnum.ONLY_ME)):
            credential = DatasourceProvider(
                tenant_id=WORKSPACE,
                provider="docs",
                plugin_id="tools/docs",
                name=name,
                auth_type="api-key",
                visibility=visibility,
                user_id=OWNER,
                encrypted_credentials={"secret": "unused"},
                is_default=name == "team",
            )
            if name == "team":
                credential.id = CREDENTIAL
            session.add(credential)
    response = client.get(f"{BASE}/datasource-plugins{query}")
    assert response.status_code == 200, response.get_json()
    [plugin] = response.get_json()
    [variable] = plugin.pop("user_input_variables")
    assert (variable["variable"], variable["label"], variable["belong_to_node_id"]) == ("query", "query", "source")
    assert [plugin] == [
        {
            "node_id": "source",
            "title": version,
            "plugin_id": "tools/docs",
            "provider_name": "docs",
            "datasource_type": "online_drive",
            "credentials": [{"id": CREDENTIAL, "name": "team", "type": "api-key", "is_default": True}],
        }
    ]


def run_payload(published: bool = True, mode: str = "blocking") -> dict[str, object]:
    return {
        "inputs": {},
        "datasource_type": "local_file",
        "datasource_info_list": [],
        "start_node_id": "source",
        "is_published": published,
        "response_mode": mode,
    }


def test_dataset_and_binding_must_belong_to_admitted_workspace(
    client: FlaskClient, sqlite_session_factory: sessionmaker[Session]
) -> None:
    assert client.post(f"/v1/datasets/{uuid4()}/pipeline/run", json=run_payload()).status_code == 404
    with sqlite_session_factory.begin() as session:
        dataset = session.get_one(Dataset, DATASET)
        dataset.pipeline_id = None
    assert client.get(f"{BASE}/datasource-plugins").status_code == 400
    with sqlite_session_factory.begin() as session:
        dataset = session.get_one(Dataset, DATASET)
        dataset.pipeline_id = PIPELINE
        session.get_one(Pipeline, PIPELINE).tenant_id = str(uuid4())
    assert client.post(f"{BASE}/run", json=run_payload()).status_code == 400


def test_missing_published_workflow_keeps_the_draft_accessible(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    with sqlite_session_factory.begin() as session:
        pipeline = session.get_one(Pipeline, PIPELINE)
        pipeline.is_published = False
    response = client.get(f"{BASE}/datasource-plugins")
    assert response.status_code == 400
    assert response.get_json()["message"] == "Pipeline or workflow not found"
    assert client.get(f"{BASE}/datasource-plugins?is_published=false").status_code == 200


@pytest.mark.parametrize(("published", "mode"), [(False, "blocking"), (False, "streaming"), (True, "streaming")])
def test_pipeline_run_selects_version_dataset_and_response(
    client: FlaskClient,
    sqlite_session_factory: sessionmaker[Session],
    monkeypatch: pytest.MonkeyPatch,
    published: bool,
    mode: str,
) -> None:
    admitted = str(uuid4())
    with sqlite_session_factory.begin() as session:
        token_id = session.scalars(select(ApiToken.id).where(ApiToken.tenant_id == WORKSPACE)).one()
        session.add(make_dataset(dataset_id=admitted, tenant_id=WORKSPACE, pipeline_id=PIPELINE, enable_api=True))
        session.add(DatasetApiTokenBinding(api_token_id=token_id, dataset_id=admitted))

    def generate(
        _self: PipelineGenerator,
        *,
        pipeline: Pipeline,
        dataset: Dataset,
        workflow: Workflow,
        user: Account,
        invoke_from: InvokeFrom,
        streaming: bool,
        credential_actor_id: str | None,
        **_options: object,
    ) -> dict[str, object] | Iterator[str]:
        assert (dataset.id, pipeline.id, user.id, credential_actor_id) == (admitted, PIPELINE, OWNER, None)
        assert workflow.version == ("published" if published else Workflow.VERSION_DRAFT)
        assert invoke_from == (InvokeFrom.PUBLISHED_PIPELINE if published else InvokeFrom.DEBUGGER)
        assert streaming == (mode == "streaming")
        if published:
            return {
                "batch": "batch",
                "dataset": {"id": dataset.id, "name": "Dataset", "description": "", "chunk_structure": "text_model"},
                "documents": [],
            }
        return iter(["finished"]) if streaming else {"workflow_run_id": "run", "task_id": "task", "data": {}}

    monkeypatch.setattr(PipelineGenerator, "generate", generate)
    assert client.post(f"{BASE}/run", json=run_payload(published, mode)).status_code == 403
    response = client.post(f"/v1/datasets/{admitted}/pipeline/run", json=run_payload(published, mode))
    assert response.status_code == 200, response.data
    if published:
        assert response.get_json()["dataset"]["id"] == admitted
    elif mode == "streaming":
        assert response.mimetype == "text/event-stream"
        assert b"event: finished" in response.data
    else:
        assert response.get_json()["workflow_run_id"] == "run"


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (DatasourceCredentialNotFoundError(), 404),
        (ValueError("invalid inputs"), 400),
        (RuntimeError("engine failed"), 500),
    ],
)
def test_run_translates_engine_errors(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch, error: Exception, status: int
) -> None:
    def fail(*_args: object, **_kwargs: object) -> None:
        raise error

    monkeypatch.setattr(PipelineGenerator, "generate", fail)
    assert client.post(f"{BASE}/run", json=run_payload()).status_code == status


@pytest.mark.parametrize("override", [None, "10000000-0000-0000-0000-000000000006"])
def test_node_stream_uses_workspace_credentials_and_validates_id(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch, override: str | None
) -> None:
    calls: list[tuple[str, str, str, str | None, str | None]] = []

    def resolve(
        _gateway: ActorAwareDatasourceCredentialGateway,
        tenant_id: str,
        provider: str,
        plugin: str,
        credential: str | None,
        *,
        actor_id: str | None,
    ) -> dict[str, object]:
        calls.append((tenant_id, provider, plugin, credential, actor_id))
        raise DatasourceCredentialNotFoundError()

    monkeypatch.setattr(ActorAwareDatasourceCredentialGateway, "resolve_pipeline_node", resolve)
    payload: dict[str, object] = {"inputs": {}, "datasource_type": "online_drive", "is_published": True}
    url = f"{BASE}/datasource/nodes/source/run"
    assert client.post(url, json={**payload, "credential_id": "invalid"}).status_code == 422
    response = client.post(url, json={**payload, "credential_id": override} if override else payload)
    assert response.status_code == 200
    assert response.mimetype == "text/event-stream"
    assert b"datasource_error" in response.data
    assert calls == [(WORKSPACE, "docs", "tools/docs", override or CREDENTIAL, None)]


def test_file_upload_validates_and_preserves_actor_and_limit(
    client: FlaskClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def size_limit(tenant_id: str) -> int:
        assert tenant_id == WORKSPACE
        return 15

    def upload(
        _files: FileService,
        *,
        actor: FileUploadActor,
        tenant_id: str,
        filename: str,
        content: bytes,
        mimetype: str,
        default_file_size_limit: int,
        allowed_extensions: frozenset[str] | None,
    ) -> UploadFileRecord:
        assert (actor, tenant_id, mimetype, default_file_size_limit, allowed_extensions) == (
            FileUploadActor(id=OWNER, creator_role=CreatorUserRole.ACCOUNT),
            WORKSPACE,
            "application/pdf",
            15,
            None,
        )
        if content == b"oversize":
            raise FileTooLargeError()
        if content == b"unsupported":
            raise UnsupportedFileTypeError()
        return UploadFileRecord(
            id=DATASET,
            tenant_id=tenant_id,
            storage_type="local",
            key=filename,
            name=filename,
            size=len(content),
            extension="pdf",
            mime_type=mimetype,
            created_by_role=actor.creator_role,
            created_by=actor.id,
            created_at=datetime(2024, 1, 1, tzinfo=UTC),
            hash=None,
            source_url="",
            used=False,
        )

    monkeypatch.setattr(FeatureService, "get_knowledge_file_size_limit", size_limit)
    monkeypatch.setattr(FileService, "upload_file", upload)
    assert client.post(FILE_URL).get_json()["code"] == "no_file_uploaded"
    assert (
        client.post(FILE_URL, data={"file": (io.BytesIO(b"x"), "x"), "second": (io.BytesIO(b"y"), "y")}).get_json()[
            "code"
        ]
        == "too_many_files"
    )
    for content, status in ((b"doc", 201), (b"oversize", 413), (b"unsupported", 415)):
        response = client.post(FILE_URL, data={"file": (io.BytesIO(content), "doc.pdf", "application/pdf")})
        assert response.status_code == status, response.get_json()
        if status == 201:
            assert (response.get_json()["created_by"], response.get_json()["created_at"]) == (
                OWNER,
                "2024-01-01T00:00:00+00:00",
            )


@pytest.mark.parametrize(
    ("error", "expected_status", "expected_message"),
    [
        (
            DocumentVectorSpaceLimitExceededError("storage full"),
            403,
            "The capacity of the vector space has reached the limit of your subscription.",
        ),
        (
            DocumentVectorSpaceUnavailableError(
                "Unable to verify vector space usage right now. Please try again later."
            ),
            503,
            "Unable to verify vector space usage right now. Please try again later.",
        ),
    ],
)
def test_pipeline_run_maps_vector_space_quota_errors(
    client: FlaskClient,
    monkeypatch: pytest.MonkeyPatch,
    error: Exception,
    expected_status: int,
    expected_message: str,
) -> None:
    def fail(*_args: object, **_kwargs: object) -> object:
        raise error

    monkeypatch.setattr(PipelineGenerator, "generate", fail)
    response = client.post(f"{BASE}/run", json=run_payload(published=True, mode="blocking"))
    assert response.status_code == expected_status, response.get_json()
    assert response.get_json()["message"] == expected_message
