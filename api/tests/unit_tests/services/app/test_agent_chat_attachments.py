"""Agent Chat reads image metadata through its injected database before accessing storage."""

import contextvars
from collections.abc import Iterator
from unittest.mock import create_autospec

import pytest
from flask import Flask
from sqlalchemy import Engine, create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool

from core.app.apps.base_app_queue_manager import AppQueueManager
from core.app.entities.app_invoke_entities import (
    AgentChatAppGenerateEntity,
)
from core.db import session_factory
from core.tools.__base.tool import Tool
from extensions.ext_database import db
from models.annotation_reply import AnnotationReplies
from models.base import TypeBase
from models.model import App, Conversation, Message, MessageAgentThought, MessageFile, UploadFile
from repositories.app.generation_repository import AppGenerationRepository
from services.agent.chat.ports import AgentDatasetTools, AgentToolInvoker
from services.app.generation.adapters import agent_chat as worker_module
from services.app.generation.adapters.agent_chat import AgentChatAppGenerator
from services.app.generation.ports import AgentMessageRecords
from tests.helpers.unit.model_factories import make_app
from tests.unit_tests.core.agent.test_base_agent_runner import (
    _app_generate,
    _conversation,
    _message,
)


@pytest.fixture(params=[False, True], ids=["retain-after-commit", "expire-after-commit"])
def agent_database(
    request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch
) -> Iterator[tuple[sessionmaker[Session], AppGenerationRepository, Engine]]:
    engine = create_engine("sqlite://", poolclass=QueuePool)
    TypeBase.metadata.create_all(
        engine,
        tables=[
            TypeBase.metadata.tables[model.__tablename__]
            for model in (App, Conversation, Message, MessageAgentThought, MessageFile, UploadFile)
        ],
    )
    assert isinstance(request.param, bool)
    sessions = sessionmaker(engine, expire_on_commit=request.param)
    with sessions.begin() as session:
        session.add_all([make_app(app_id="app1", tenant_id="tenant"), _conversation(), _message()])

    def forbidden(*_args: object, **_kwargs: object) -> None:
        pytest.fail("Agent Chat accessed a global database")

    monkeypatch.setattr(session_factory, "create_session", forbidden)
    monkeypatch.setattr(session_factory, "get_session_maker", forbidden)
    monkeypatch.setattr(db, "session", forbidden)
    monkeypatch.setattr(type(db), "engine", property(forbidden))
    try:
        yield sessions, AppGenerationRepository(sessions), engine
    finally:
        engine.dispose()


def test_worker_passes_records_and_dataset_factory_without_opening_session(
    agent_database: tuple[sessionmaker[Session], AppGenerationRepository, Engine],
    monkeypatch: pytest.MonkeyPatch,
    app: Flask,
    annotation_replies: AnnotationReplies,
) -> None:
    _, records, engine = agent_database
    calls: list[str] = []
    expected_records = records
    expected_tool_invoker = create_autospec(AgentToolInvoker, instance=True, spec_set=True)

    def datasets(**_kwargs: object) -> list[Tool]:
        return []

    class Runner:
        def __init__(
            self, *, records: AgentMessageRecords, dataset_tools: AgentDatasetTools, tool_invoker: AgentToolInvoker
        ) -> None:
            assert records is expected_records
            assert dataset_tools is datasets
            assert tool_invoker is expected_tool_invoker

        def run(self, application_generate_entity: AgentChatAppGenerateEntity, **kwargs: object) -> None:
            assert "session" not in kwargs
            assert isinstance(engine.pool, QueuePool)
            assert engine.pool.checkedout() == 0
            calls.append(application_generate_entity.task_id)

    monkeypatch.setattr(worker_module, "AgentChatAppRunner", Runner)
    generator = AgentChatAppGenerator(
        dataset_tools=datasets,
        tool_invoker=expected_tool_invoker,
        records=records,
        annotations=annotation_replies,
    )
    entity = _app_generate()
    generator._generate_worker(
        app,
        contextvars.copy_context(),
        entity,
        create_autospec(AppQueueManager, instance=True, spec_set=True),
        "conv1",
        "msg_current",
    )
    assert calls == ["task"]
