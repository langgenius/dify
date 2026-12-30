from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.workflow.system_variables import SystemVariableKey
from core.workflow.variable_prefixes import CONVERSATION_VARIABLE_NODE_ID
from graphon.variables.segments import StringSegment
from graphon.variables.variables import StringVariable
from models import App, AppMode
from models.enums import DraftVariableType
from models.workflow import WorkflowDraftVariable
from services.workflow_draft_variable_service import WorkflowDraftVariableService
from tests.helpers.unit.model_factories import make_app, make_workflow


def _string_value(variable: WorkflowDraftVariable, session: Session) -> str:
    """Read a persisted draft and fail if its value is not a string segment."""
    segment = variable.get_value(session=session)
    assert isinstance(segment, StringSegment)
    return segment.value


class TestWorkflowDraftVariableService:
    @pytest.fixture
    def user_id(self) -> str:
        """Give each test a fresh owner ID shared with its workflow app."""
        return str(uuid4())

    @pytest.fixture
    def workflow_app(self, db_session_with_containers: Session, user_id: str) -> App:
        """Persist a workflow app owned by the test user in the isolated session."""
        app = make_app(app_id=str(uuid4()), tenant_id=str(uuid4()), mode=AppMode.WORKFLOW, created_by=user_id)
        db_session_with_containers.add(app)
        db_session_with_containers.commit()
        return app

    def test_get_draft_variables_by_selectors_success(
        self, db_session_with_containers: Session, workflow_app: App, user_id: str
    ) -> None:
        """Given overlapping drafts, return only the requested node and name pairs for this user."""
        session = db_session_with_containers
        app_id = workflow_app.id
        session.add_all(
            [
                WorkflowDraftVariable.new_conversation_variable(
                    app_id=app_id, user_id=user_id, name="var1", value=StringSegment(value="first")
                ),
                WorkflowDraftVariable.new_conversation_variable(
                    app_id=app_id, user_id=user_id, name="var2", value=StringSegment(value="second")
                ),
                WorkflowDraftVariable.new_node_variable(
                    app_id=app_id,
                    user_id=user_id,
                    node_id="test_node_1",
                    name="var3",
                    value=StringSegment(value="output"),
                    node_execution_id=str(uuid4()),
                ),
                # Both the node and name appear in the selectors, but not as a pair.
                WorkflowDraftVariable.new_conversation_variable(
                    app_id=app_id, user_id=user_id, name="var3", value=StringSegment(value="unselected")
                ),
                WorkflowDraftVariable.new_conversation_variable(
                    app_id=app_id, user_id=str(uuid4()), name="var1", value=StringSegment(value="other user")
                ),
            ]
        )
        session.commit()
        selectors = [
            [CONVERSATION_VARIABLE_NODE_ID, "var1"],
            [CONVERSATION_VARIABLE_NODE_ID, "var2"],
            ["test_node_1", "var3"],
        ]

        service = WorkflowDraftVariableService(session)
        retrieved_variables = service.get_draft_variables_by_selectors(app_id, selectors, user_id=user_id)

        assert len(retrieved_variables) == 3
        assert {(var.node_id, var.name): _string_value(var, session) for var in retrieved_variables} == {
            (CONVERSATION_VARIABLE_NODE_ID, "var1"): "first",
            (CONVERSATION_VARIABLE_NODE_ID, "var2"): "second",
            ("test_node_1", "var3"): "output",
        }

    def test_prefill_conversation_variable_default_values_success(
        self, db_session_with_containers: Session, workflow_app: App, user_id: str
    ) -> None:
        """With no existing drafts, prefill both editable defaults for an editor distinct from the app owner."""
        session = db_session_with_containers
        workflow = make_workflow(
            tenant_id=workflow_app.tenant_id,
            app_id=workflow_app.id,
            created_by=user_id,
            conversation_variables=[
                StringVariable(
                    id=str(uuid4()),
                    name="conv_var1",
                    value="default_value1",
                    selector=[CONVERSATION_VARIABLE_NODE_ID, "conv_var1"],
                ),
                StringVariable(
                    id=str(uuid4()),
                    name="conv_var2",
                    value="default_value2",
                    selector=[CONVERSATION_VARIABLE_NODE_ID, "conv_var2"],
                ),
            ],
        )
        session.add(workflow)
        session.commit()
        editor_id = str(uuid4())

        service = WorkflowDraftVariableService(session)
        service.prefill_conversation_variable_default_values(workflow, user_id=editor_id)

        draft_variables = session.scalars(
            select(WorkflowDraftVariable).where(
                WorkflowDraftVariable.app_id == workflow_app.id,
                WorkflowDraftVariable.node_id == CONVERSATION_VARIABLE_NODE_ID,
            )
        ).all()
        assert len(draft_variables) == 2
        assert {var.name: _string_value(var, session) for var in draft_variables} == {
            "conv_var1": "default_value1",
            "conv_var2": "default_value2",
        }
        for var in draft_variables:
            assert var.app_id == workflow_app.id
            assert var.user_id == editor_id
            assert var.node_id == CONVERSATION_VARIABLE_NODE_ID
            assert var.editable is True
            assert var.get_variable_type() == DraftVariableType.CONVERSATION

    def test_get_conversation_id_from_draft_variable_success(
        self, db_session_with_containers: Session, workflow_app: App, user_id: str
    ) -> None:
        """Given a read-only system draft, return its stored conversation ID."""
        session = db_session_with_containers
        conversation_id = str(uuid4())
        session.add(
            WorkflowDraftVariable.new_sys_variable(
                app_id=workflow_app.id,
                user_id=user_id,
                name=SystemVariableKey.CONVERSATION_ID,
                value=StringSegment(value=conversation_id),
                node_execution_id=str(uuid4()),
            )
        )
        session.commit()

        service = WorkflowDraftVariableService(session)
        assert service._get_conversation_id_from_draft_variable(workflow_app.id, user_id) == conversation_id

    def test_get_conversation_id_from_draft_variable_not_found(
        self, db_session_with_containers: Session, workflow_app: App, user_id: str
    ) -> None:
        """Return None when the user's app has no conversation ID draft."""
        service = WorkflowDraftVariableService(db_session_with_containers)
        assert service._get_conversation_id_from_draft_variable(workflow_app.id, user_id) is None
