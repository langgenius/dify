from unittest.mock import MagicMock

import pytest
from pytest_mock import MockerFixture
from sqlalchemy.orm import Session

from core.app.apps.pipeline.pipeline_generator import PipelineGenerator
from core.app.entities.app_invoke_entities import InvokeFrom
from models.dataset import Pipeline
from models.model import Account
from models.workflow import Workflow, WorkflowType
from services.rag_pipeline.pipeline_generate_service import PipelineGenerateService


@pytest.fixture
def pipeline_generator(mocker: MockerFixture) -> MagicMock:
    return mocker.create_autospec(PipelineGenerator, instance=True, spec_set=True)


def _make_pipeline(*, tenant_id: str = "tenant-1") -> Pipeline:
    pipeline = Pipeline(tenant_id=tenant_id, name="Pipeline", description="")
    pipeline.id = "pipeline-1"
    return pipeline


def _make_account(*, account_id: str = "user-1") -> Account:
    account = Account(name="Pipeline User", email=f"{account_id}@example.com")
    account.id = account_id
    return account


def _make_workflow(*, workflow_id: str = "wf-1") -> Workflow:
    return Workflow(
        id=workflow_id,
        tenant_id="tenant-1",
        app_id="pipeline-1",
        type=WorkflowType.RAG_PIPELINE,
        version=Workflow.VERSION_DRAFT,
        graph="{}",
        _features="{}",
        created_by="user-1",
    )


@pytest.mark.parametrize(
    ("invoke_from", "persist_workflow", "expected_error"),
    [
        (InvokeFrom.DEBUGGER, False, "Workflow not initialized"),
        (InvokeFrom.WEB_APP, False, "Workflow not published"),
        (InvokeFrom.DEBUGGER, True, None),
        (InvokeFrom.WEB_APP, True, None),
    ],
)
def test_get_workflow(invoke_from, persist_workflow, expected_error, sqlite_session: Session) -> None:
    pipeline = _make_pipeline()
    workflow = _make_workflow()
    if persist_workflow:
        if invoke_from != InvokeFrom.DEBUGGER:
            workflow.version = "published"
            pipeline.is_published = True
            pipeline.workflow_id = workflow.id
        sqlite_session.add_all([pipeline, workflow])
        sqlite_session.flush()

    if expected_error:
        with pytest.raises(ValueError, match=expected_error):
            PipelineGenerateService._get_workflow(pipeline, invoke_from, sqlite_session)
    else:
        result = PipelineGenerateService._get_workflow(pipeline, invoke_from, sqlite_session)
        assert result == workflow


# --- generate_single_iteration ---


def test_generate_single_iteration_delegates(
    mocker: MockerFixture, sqlite_session: Session, pipeline_generator: MagicMock
) -> None:
    mocker.patch.object(PipelineGenerateService, "_get_workflow", return_value=_make_workflow())

    generator_cls = mocker.patch("services.rag_pipeline.pipeline_generate_service.PipelineGenerator")
    generator_instance = pipeline_generator
    generator_instance.single_iteration_generate.return_value = "raw-iter"
    generator_cls.convert_to_event_stream.return_value = "stream-iter"

    pipeline = _make_pipeline()
    pipeline.id = "p1"
    user = _make_account(account_id="u1")
    session = sqlite_session

    result = PipelineGenerateService.generate_single_iteration(
        pipeline, user, "node-1", {"key": "val"}, session, generator=pipeline_generator
    )

    assert result == "stream-iter"
    generator_instance.single_iteration_generate.assert_called_once()
    assert generator_instance.single_iteration_generate.call_args.kwargs["session"] is session


# --- generate_single_loop ---


def test_generate_single_loop_delegates(
    mocker: MockerFixture, sqlite_session: Session, pipeline_generator: MagicMock
) -> None:
    mocker.patch.object(PipelineGenerateService, "_get_workflow", return_value=_make_workflow())

    generator_cls = mocker.patch("services.rag_pipeline.pipeline_generate_service.PipelineGenerator")
    generator_instance = pipeline_generator
    generator_instance.single_loop_generate.return_value = "raw-loop"
    generator_cls.convert_to_event_stream.return_value = "stream-loop"

    pipeline = _make_pipeline()
    pipeline.id = "p1"
    user = _make_account(account_id="u1")
    session = sqlite_session

    result = PipelineGenerateService.generate_single_loop(
        pipeline, user, "node-1", {"key": "val"}, session, generator=pipeline_generator
    )

    assert result == "stream-loop"
    generator_instance.single_loop_generate.assert_called_once()
    assert generator_instance.single_loop_generate.call_args.kwargs["session"] is session
