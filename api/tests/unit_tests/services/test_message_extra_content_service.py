from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from core.app.apps.advanced_chat.app_config_manager import AdvancedChatAppConfig
from core.app.apps.advanced_chat.app_runner import AdvancedChatAppRunner
from core.app.apps.message_based_app_queue_manager import MessageBasedAppQueueManager
from core.app.entities.app_invoke_entities import AdvancedChatAppGenerateEntity, InvokeFrom
from core.app.entities.queue_entities import QueueWorkflowPausedEvent
from core.app.layers.pause_state_persist_layer import PauseStateLayerConfig
from core.entities.execution_extra_content import HumanInputContent as HumanInputContentDomainModel
from core.helper import encrypter
from core.human_input_v2.shared.values import AccountId
from core.workflow.nodes.human_input.pause_reason import HumanInputRequired
from dify_app import DifyApp
from enums import DeploymentEdition
from extensions.application_services.workflow_writers import build_workflow_offload_uploader
from extensions.ext_storage import storage
from extensions.storage.opendal_storage import OpenDALStorage
from graphon.nodes.tool.entities import ToolNodeData
from graphon.variable_loader import DUMMY_VARIABLE_LOADER
from models import Account, App, Conversation, Message
from models.account import AccountStatus, Tenant, TenantAccountJoin, TenantAccountRole
from models.enums import WorkflowRunTriggeredFrom
from models.execution_extra_content import HumanInputContent as HumanInputContentModel
from models.human_input_v2 import ContactSubjectType, HumanInputContactIdentity
from models.model import AppMode, ConversationFromSource
from models.tools import WorkflowToolProvider
from models.workflow import Workflow, WorkflowNodeExecutionTriggeredFrom
from models.workflow import WorkflowType as ModelWorkflowType
from repositories.sqlalchemy_execution_extra_content_repository import SQLAlchemyExecutionExtraContentRepository
from repositories.workflow.execution_writer import SQLAlchemyWorkflowExecutionRepository
from repositories.workflow.node_execution_writer import SQLAlchemyWorkflowNodeExecutionRepository
from services.file_adapters import build_file_service
from services.human_input_v2.submission_service import HumanInputSubmissionService
from services.message_extra_content_service import load_message_extra_contents
from services.workflow_run_agg import WorkflowRunAgg
from tasks.app_generate.workflow_execute_task import resume_app_execution
from tasks.human_input_im_card_tasks import update_human_input_im_card_task
from tests.helpers.unit.config_override import apply_config_overrides
from tests.helpers.unit.model_factories import make_conversation, make_message
from tests.unit_tests.core.workflow.knowledge_retrieval_test_utils import make_knowledge_retriever


def _simple_workflow_graph(
    *,
    node_id: str,
    node_data: dict[str, object],
    source_handle: str,
    end_node_type: str = "end",
) -> dict[str, object]:
    if end_node_type == "answer":
        terminal_node: dict[str, object] = {
            "id": "answer",
            "data": {
                "type": "answer",
                "title": "Answer",
                "answer": f"{{{{#{node_id}.answer#}}}}",
            },
        }
        terminal_id = "answer"
    else:
        terminal_node = {
            "id": "end",
            "data": {
                "type": "end",
                "title": "End",
                "outputs": [{"variable": "answer", "value_selector": [node_id, "answer"]}],
            },
        }
        terminal_id = "end"
    return {
        "nodes": [
            {"id": "start", "data": {"type": "start", "title": "Start", "variables": list[object]()}},
            {"id": node_id, "data": node_data},
            terminal_node,
        ],
        "edges": [
            {"id": f"start-{node_id}", "source": "start", "target": node_id},
            {
                "id": f"{node_id}-{terminal_id}",
                "source": node_id,
                "target": terminal_id,
                "sourceHandle": source_handle,
            },
        ],
    }


@pytest.mark.parametrize("depth", [1, 2], ids=["direct-tool", "nested-tool"])
def test_chatflow_message_history_restores_workflow_tool_v2_forms(
    sqlite_engine: Engine,
    sqlite_session_factory: sessionmaker[Session],
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    depth: int,
) -> None:
    """Message history restores waiting and submitted HITLv2 Workflow Tool forms onto the visible outer Tool node."""
    monkeypatch.setattr(storage, "storage_runner", OpenDALStorage(scheme="fs", root=str(tmp_path)), raising=False)
    cipher = Fernet(Fernet.generate_key())
    monkeypatch.setattr(encrypter, "encrypt_token", lambda _tenant, token: cipher.encrypt(token.encode()).decode())
    monkeypatch.setattr(encrypter, "decrypt_token", lambda _tenant, token: cipher.decrypt(token.encode()).decode())
    monkeypatch.setattr(update_human_input_im_card_task, "apply_async", lambda **_kwargs: None)
    monkeypatch.setattr(resume_app_execution, "apply_async", lambda **_kwargs: None)
    apply_config_overrides(monkeypatch, DEPLOYMENT_EDITION=DeploymentEdition.CLOUD)

    tenant_id = str(uuid4())
    user_id = str(uuid4())
    chat_app_id = str(uuid4())
    chat_workflow_id = str(uuid4())
    run_id = str(uuid4())
    conversation_id = str(uuid4())
    message_id = str(uuid4())

    approval_data: dict[str, object] = {
        "type": "human-input",
        "version": "2",
        "title": "Child approval",
        "recipients_spec": [{"type": "initiator"}],
        "message_template": {"subject": "Review", "body": "Open {{#url#}}"},
        "debug_mode": {"enabled": False, "channels": list[str]()},
        "form_content": "Review: {{#$output.answer#}}",
        "inputs": [{"type": "paragraph", "output_variable_name": "answer"}],
        "user_actions": [{"id": "approve", "title": "Approve"}],
    }
    source_graph_json = json.dumps(
        _simple_workflow_graph(node_id="child-approval", node_data=approval_data, source_handle="approve")
    )

    with sqlite_session_factory.begin() as session:
        tenant = Tenant(name="Workspace")
        tenant.id = tenant_id
        account = Account(name="Approver", email="approver@example.com", status=AccountStatus.ACTIVE)
        account.id = user_id
        session.add_all(
            [
                tenant,
                account,
                TenantAccountJoin(tenant_id=tenant_id, account_id=user_id, role=TenantAccountRole.NORMAL),
                HumanInputContactIdentity(subject_type=ContactSubjectType.ACCOUNT, account_id=user_id),
            ]
        )

        outer_tool_data: dict[str, object] = {}
        for level in range(depth):
            source_app_id, source_workflow_id = str(uuid4()), str(uuid4())
            session.add(
                App(
                    id=source_app_id,
                    tenant_id=tenant_id,
                    name=f"Child {level}",
                    mode=AppMode.WORKFLOW,
                    enable_site=False,
                    enable_api=False,
                )
            )
            session.add(
                Workflow(
                    id=source_workflow_id,
                    tenant_id=tenant_id,
                    app_id=source_app_id,
                    type=ModelWorkflowType.WORKFLOW,
                    version="published",
                    graph=source_graph_json,
                    _features="{}",
                    created_by=user_id,
                )
            )
            provider = WorkflowToolProvider(
                tenant_id=tenant_id,
                app_id=source_app_id,
                user_id=user_id,
                version="published",
                name=f"child_tool_{level}",
                label=f"Child {level}",
                description="Child approval",
                icon="{}",
            )
            session.add(provider)
            session.flush()
            outer_tool_data = {
                "type": "tool",
                **ToolNodeData(
                    title=f"Tool {level}",
                    provider_type="workflow",
                    provider_id=provider.id,
                    provider_name=provider.name,
                    tool_name=provider.name,
                    tool_label=provider.label,
                    tool_configurations={},
                    tool_parameters={},
                ).model_dump(mode="json"),
            }
            if level + 1 < depth:
                source_graph_json = json.dumps(
                    _simple_workflow_graph(
                        node_id=f"inner-tool-{level}",
                        node_data=outer_tool_data,
                        source_handle="source",
                    )
                )

        chat_app = App(
            id=chat_app_id,
            tenant_id=tenant_id,
            name="Chatflow",
            mode=AppMode.ADVANCED_CHAT,
            enable_site=False,
            enable_api=False,
        )
        chat_workflow = Workflow(
            id=chat_workflow_id,
            tenant_id=tenant_id,
            app_id=chat_app_id,
            type=ModelWorkflowType.CHAT,
            version="draft",
            graph=json.dumps(
                _simple_workflow_graph(
                    node_id="outer-tool",
                    node_data=outer_tool_data,
                    source_handle="source",
                    end_node_type="answer",
                )
            ),
            _features="{}",
            created_by=user_id,
        )
        conversation = make_conversation(
            conversation_id=conversation_id,
            app_id=chat_app_id,
            mode=AppMode.ADVANCED_CHAT,
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=user_id,
        )
        message = make_message(
            message_id=message_id,
            app_id=chat_app_id,
            conversation_id=conversation_id,
            workflow_run_id=run_id,
            inputs={},
            query="Start",
            message=[],
            answer="",
            from_source=ConversationFromSource.CONSOLE,
            from_account_id=user_id,
        )
        session.add_all([chat_app, chat_workflow, conversation, message])

    with sqlite_session_factory() as session:
        chat_app = session.get(App, chat_app_id)
        chat_workflow = session.get(Workflow, chat_workflow_id)
        conversation = session.get(Conversation, conversation_id)
        message = session.get(Message, message_id)
        account = session.get(Account, user_id)
        assert chat_app is not None
        assert chat_workflow is not None
        assert conversation is not None
        assert message is not None
        assert account is not None

    entity = AdvancedChatAppGenerateEntity(
        task_id=str(uuid4()),
        user_id=user_id,
        workflow_run_id=run_id,
        conversation_id=conversation_id,
        app_config=AdvancedChatAppConfig(
            tenant_id=tenant_id,
            app_id=chat_app_id,
            workflow_id=chat_workflow_id,
            app_mode=AppMode.ADVANCED_CHAT,
        ),
        inputs={},
        files=[],
        stream=True,
        invoke_from=InvokeFrom.DEBUGGER,
        query="Start",
    )
    queue = MessageBasedAppQueueManager(
        entity.task_id, user_id, entity.invoke_from, conversation_id, AppMode.ADVANCED_CHAT, message_id
    )
    workflow_repository = SQLAlchemyWorkflowExecutionRepository(
        sqlite_engine,
        tenant_id=tenant_id,
        user=account,
        app_id=chat_app_id,
        triggered_from=WorkflowRunTriggeredFrom.DEBUGGING,
    )
    node_repository = SQLAlchemyWorkflowNodeExecutionRepository(
        sqlite_engine,
        tenant_id=tenant_id,
        user=account,
        app_id=chat_app_id,
        triggered_from=WorkflowNodeExecutionTriggeredFrom.WORKFLOW_RUN,
        upload_file=build_workflow_offload_uploader(
            files=build_file_service(session_factory=sqlite_session_factory), tenant_id=tenant_id, user=account
        ),
    )
    runner = AdvancedChatAppRunner(
        application_generate_entity=entity,
        queue_manager=queue,
        knowledge_retrieval=make_knowledge_retriever(),
        conversation=conversation,
        message=message,
        dialogue_count=1,
        variable_loader=DUMMY_VARIABLE_LOADER,
        workflow=chat_workflow,
        system_user_id=user_id,
        app=chat_app,
        execution_driver=WorkflowRunAgg.run,
    )
    application = DifyApp(__name__)
    with application.app_context():
        WorkflowRunAgg.run(
            runner,
            PauseStateLayerConfig(sqlite_engine, user_id),
            workflow_repository,
            node_repository,
        )

    events = [item.event for item in queue.listen()]
    paused = events[-1]
    assert isinstance(paused, QueueWorkflowPausedEvent), events
    reason = paused.reasons[0]
    assert isinstance(reason, HumanInputRequired)
    assert reason.node_id == "outer-tool"
    prepared = paused.human_input_v2_forms[reason.form_id]
    assert prepared.form_token is not None

    with sqlite_session_factory.begin() as session:
        session.add(
            HumanInputContentModel(
                workflow_run_id=run_id,
                message_id=message_id,
                form_id=reason.form_id,
            )
        )

    extra_repo = SQLAlchemyExecutionExtraContentRepository(sqlite_session_factory)
    # 1. Paused state: history restores waiting form definition and initiator token on outer-tool.
    paused_contents = load_message_extra_contents(
        repository=extra_repo,
        message_ids=[message_id],
        session_factory=sqlite_session_factory,
    )
    assert len(paused_contents) == 1
    assert len(paused_contents[0]) == 1
    waiting_item = paused_contents[0][0]
    assert isinstance(waiting_item, HumanInputContentDomainModel)
    assert waiting_item.submitted is False
    assert waiting_item.form_definition is not None
    assert waiting_item.form_definition.form_id == reason.form_id
    assert waiting_item.form_definition.form_version == "2"
    assert waiting_item.form_definition.node_id == "outer-tool"
    assert waiting_item.form_definition.display_in_ui is True
    assert waiting_item.form_definition.form_token == prepared.form_token.get_secret_value()
    assert waiting_item.form_submission_data is None

    # 2. Submitted state: history restores submitted card onto outer-tool without initiator token.
    HumanInputSubmissionService(session_factory=sqlite_session_factory).submit_console_form(
        account_id=AccountId(user_id),
        form_token=prepared.form_token.get_secret_value(),
        action="approve",
        inputs={"answer": "approved-chatflow"},
    )
    submitted_contents = load_message_extra_contents(
        repository=extra_repo,
        message_ids=[message_id],
        session_factory=sqlite_session_factory,
    )
    assert len(submitted_contents) == 1
    assert len(submitted_contents[0]) == 1
    submitted_item = submitted_contents[0][0]
    assert isinstance(submitted_item, HumanInputContentDomainModel)
    assert submitted_item.submitted is True
    assert submitted_item.form_definition is not None
    assert submitted_item.form_definition.node_id == "outer-tool"
    assert submitted_item.form_definition.form_token is None
    assert submitted_item.form_submission_data is not None
    assert submitted_item.form_submission_data.node_id == "outer-tool"
    assert submitted_item.form_submission_data.action_id == "approve"
    assert submitted_item.form_submission_data.submitted_data == {"answer": "approved-chatflow"}
