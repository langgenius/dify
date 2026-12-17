import pytest
from faker import Faker
from sqlalchemy.orm import Session

from core.workflow.variable_prefixes import CONVERSATION_VARIABLE_NODE_ID, SYSTEM_VARIABLE_NODE_ID
from graphon.variables.segments import StringSegment
from models import App, Workflow
from models.enums import DraftVariableType
from models.workflow import WorkflowDraftVariable
from services.workflow_draft_variable_service import (
    WorkflowDraftVariableService,
)


def _get_random_variable_name(fake: Faker):
    return "".join(fake.random_letters(length=10))


class TestWorkflowDraftVariableService:
    """
    Comprehensive integration tests for WorkflowDraftVariableService using testcontainers.

    This test class covers all major functionality of the WorkflowDraftVariableService:
    - CRUD operations for workflow draft variables (Create, Read, Update, Delete)
    - Variable listing and filtering by type (conversation, system, node)
    - Variable updates and resets with proper validation
    - Variable deletion operations at different scopes
    - Special functionality like prefill and conversation ID retrieval
    - Error handling for various edge cases and invalid operations

    All tests use the testcontainers infrastructure to ensure proper database isolation
    and realistic testing environment with actual database interactions.
    """

    @pytest.fixture
    def mock_external_service_dependencies(self):
        """
        Mock setup for external service dependencies.

        WorkflowDraftVariableService doesn't have external dependencies that need mocking,
        so this fixture returns an empty dictionary to maintain consistency with other test classes.
        This ensures the test structure remains consistent across different service test files.
        """
        # WorkflowDraftVariableService doesn't have external dependencies that need mocking
        return {}

    def _create_test_app(
        self, db_session_with_containers: Session, mock_external_service_dependencies, fake: Faker | None = None
    ):
        """
        Helper method to create a test app with realistic data for testing.

        This method creates a complete App instance with all required fields populated
        using Faker for generating realistic test data. The app is configured for
        workflow mode to support workflow draft variable testing.

        Args:
            db_session_with_containers: Database session from testcontainers infrastructure
            mock_external_service_dependencies: Mock dependencies (unused in this service)
            fake: Faker instance for generating test data, creates new instance if not provided

        Returns:
            App: Created test app instance with all required fields populated
        """
        fake = fake or Faker()
        app = App()
        app.id = fake.uuid4()
        app.tenant_id = fake.uuid4()
        app.name = fake.company()
        app.description = fake.text()
        app.mode = "workflow"
        app.icon_type = "emoji"
        app.icon = "🤖"
        app.icon_background = "#FFEAD5"
        app.enable_site = True
        app.enable_api = True
        app.created_by = fake.uuid4()
        app.updated_by = app.created_by

        db_session_with_containers.add(app)
        db_session_with_containers.commit()
        return app

    def _create_test_workflow(self, db_session_with_containers: Session, app, fake: Faker | None = None):
        """
        Helper method to create a test workflow associated with an app.

        This method creates a Workflow instance using the proper factory method
        to ensure all required fields are set correctly. The workflow is configured
        as a draft version with basic graph structure for testing workflow variables.

        Args:
            db_session_with_containers: Database session from testcontainers infrastructure
            app: The app to associate the workflow with
            fake: Faker instance for generating test data, creates new instance if not provided

        Returns:
            Workflow: Created test workflow instance with proper configuration
        """
        fake = fake or Faker()
        workflow = Workflow.new(
            tenant_id=app.tenant_id,
            app_id=app.id,
            type="workflow",
            version="draft",
            graph='{"nodes": [], "edges": []}',
            features="{}",
            created_by=app.created_by,
            environment_variables=[],
            conversation_variables=[],
            rag_pipeline_variables=[],
        )

        db_session_with_containers.add(workflow)
        db_session_with_containers.commit()
        return workflow

    def _create_test_variable(
        self,
        db_session_with_containers: Session,
        app_id,
        node_id,
        name,
        value,
        variable_type: DraftVariableType = DraftVariableType.CONVERSATION,
        user_id: str | None = None,
        fake=None,
    ):
        """
        Helper method to create a test workflow draft variable with proper configuration.

        This method creates different types of variables (conversation, system, node) using
        the appropriate factory methods to ensure proper initialization. Each variable type
        has specific requirements and this method handles the creation logic for all types.

        Args:
            db_session_with_containers: Database session from testcontainers infrastructure
            app_id: ID of the app to associate the variable with
            node_id: ID of the node (or special constants like CONVERSATION_VARIABLE_NODE_ID)
            name: Name of the variable for identification
            value: StringSegment value for the variable content
            variable_type: Type of variable ("conversation", "system", "node") determining creation method
            fake: Faker instance for generating test data, creates new instance if not provided

        Returns:
            WorkflowDraftVariable: Created test variable instance with proper type configuration
        """
        fake = fake or Faker()
        if user_id is None:
            app = db_session_with_containers.query(App).filter_by(id=app_id).first()
            assert app is not None
            user_id = app.created_by
        if variable_type == "conversation":
            # Create conversation variable using the appropriate factory method
            variable = WorkflowDraftVariable.new_conversation_variable(
                app_id=app_id,
                user_id=user_id,
                name=name,
                value=value,
                description=fake.text(max_nb_chars=20),
            )
        elif variable_type == "system":
            # Create system variable with editable flag and execution context
            variable = WorkflowDraftVariable.new_sys_variable(
                app_id=app_id,
                user_id=user_id,
                name=name,
                value=value,
                node_execution_id=fake.uuid4(),
                editable=True,
            )
        else:  # node variable
            # Create node variable with visibility and editability settings
            variable = WorkflowDraftVariable.new_node_variable(
                app_id=app_id,
                user_id=user_id,
                node_id=node_id,
                name=name,
                value=value,
                node_execution_id=fake.uuid4(),
                visible=True,
                editable=True,
            )

        db_session_with_containers.add(variable)
        db_session_with_containers.commit()
        return variable

    def test_get_draft_variables_by_selectors_success(
        self, db_session_with_containers: Session, mock_external_service_dependencies
    ):
        """
        Test getting variables by selectors successfully.

        This test verifies that the service can retrieve multiple variables
        using selector pairs (node_id, variable_name) and returns the correct
        variables for each selector. This is useful for bulk variable retrieval
        operations in workflow execution contexts.
        """
        fake = Faker()
        app = self._create_test_app(db_session_with_containers, mock_external_service_dependencies, fake=fake)
        var1_value = StringSegment(value=fake.word())
        var2_value = StringSegment(value=fake.word())
        var3_value = StringSegment(value=fake.word())
        self._create_test_variable(
            db_session_with_containers, app.id, CONVERSATION_VARIABLE_NODE_ID, "var1", var1_value, fake=fake
        )
        self._create_test_variable(
            db_session_with_containers, app.id, CONVERSATION_VARIABLE_NODE_ID, "var2", var2_value, fake=fake
        )
        self._create_test_variable(
            db_session_with_containers,
            app.id,
            "test_node_1",
            "var3",
            var3_value,
            variable_type=DraftVariableType.NODE,
            fake=fake,
        )
        selectors = [
            [CONVERSATION_VARIABLE_NODE_ID, "var1"],
            [CONVERSATION_VARIABLE_NODE_ID, "var2"],
            ["test_node_1", "var3"],
        ]
        service = WorkflowDraftVariableService(db_session_with_containers)
        retrieved_variables = service.get_draft_variables_by_selectors(app.id, selectors, user_id=app.created_by)
        assert len(retrieved_variables) == 3
        var_names = [var.name for var in retrieved_variables]
        assert "var1" in var_names
        assert "var2" in var_names
        assert "var3" in var_names
        for var in retrieved_variables:
            if var.name == "var1":
                assert var.get_value(session=db_session_with_containers).value == var1_value.value
            elif var.name == "var2":
                assert var.get_value(session=db_session_with_containers).value == var2_value.value
            elif var.name == "var3":
                assert var.get_value(session=db_session_with_containers).value == var3_value.value

    def test_prefill_conversation_variable_default_values_success(
        self, db_session_with_containers: Session, mock_external_service_dependencies
    ):
        """
        Test prefill conversation variable default values successfully.

        This test verifies that the service can automatically create
        conversation variables with default values based on the workflow
        configuration when none exist. This is important for initializing
        workflow variables with proper defaults from the workflow definition.
        """
        fake = Faker()
        app = self._create_test_app(db_session_with_containers, mock_external_service_dependencies, fake=fake)
        workflow = self._create_test_workflow(db_session_with_containers, app, fake=fake)
        from graphon.variables.variables import StringVariable

        conv_var1 = StringVariable(
            id=fake.uuid4(),
            name="conv_var1",
            value="default_value1",
            selector=[CONVERSATION_VARIABLE_NODE_ID, "conv_var1"],
        )
        conv_var2 = StringVariable(
            id=fake.uuid4(),
            name="conv_var2",
            value="default_value2",
            selector=[CONVERSATION_VARIABLE_NODE_ID, "conv_var2"],
        )
        workflow.conversation_variables = [conv_var1, conv_var2]

        db_session_with_containers.commit()
        service = WorkflowDraftVariableService(db_session_with_containers)
        service.prefill_conversation_variable_default_values(workflow, user_id="00000000-0000-0000-0000-000000000001")
        draft_variables = (
            db_session_with_containers.query(WorkflowDraftVariable)
            .filter_by(app_id=app.id, node_id=CONVERSATION_VARIABLE_NODE_ID)
            .all()
        )
        assert len(draft_variables) == 2
        var_names = [var.name for var in draft_variables]
        assert "conv_var1" in var_names
        assert "conv_var2" in var_names
        for var in draft_variables:
            assert var.app_id == app.id
            assert var.node_id == CONVERSATION_VARIABLE_NODE_ID
            assert var.editable is True
            assert var.get_variable_type() == DraftVariableType.CONVERSATION

    def test_get_conversation_id_from_draft_variable_success(
        self, db_session_with_containers: Session, mock_external_service_dependencies
    ):
        """
        Test getting conversation ID from draft variable successfully.

        This test verifies that the service can extract the conversation ID
        from a system variable named "conversation_id". This is important
        for maintaining conversation context across workflow executions.
        """
        fake = Faker()
        app = self._create_test_app(db_session_with_containers, mock_external_service_dependencies, fake=fake)
        conversation_id = fake.uuid4()
        conv_id_value = StringSegment(value=conversation_id)
        self._create_test_variable(
            db_session_with_containers,
            app.id,
            SYSTEM_VARIABLE_NODE_ID,
            "conversation_id",
            conv_id_value,
            variable_type=DraftVariableType.SYS,
            fake=fake,
        )
        service = WorkflowDraftVariableService(db_session_with_containers)
        retrieved_conv_id = service._get_conversation_id_from_draft_variable(app.id, app.created_by)
        assert retrieved_conv_id == conversation_id

    def test_get_conversation_id_from_draft_variable_not_found(
        self, db_session_with_containers: Session, mock_external_service_dependencies
    ):
        """
        Test getting conversation ID when it doesn't exist.

        This test verifies that the service returns None when no
        conversation_id variable exists for the app. This ensures
        proper handling of missing conversation context scenarios.
        """
        fake = Faker()
        app = self._create_test_app(db_session_with_containers, mock_external_service_dependencies, fake=fake)
        service = WorkflowDraftVariableService(db_session_with_containers)
        retrieved_conv_id = service._get_conversation_id_from_draft_variable(app.id, app.created_by)
        assert retrieved_conv_id is None
