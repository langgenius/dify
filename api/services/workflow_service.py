import json
import logging
import time
import uuid
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import nullcontext
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import and_, exists, inspect, or_, select
from sqlalchemy.orm import Session, sessionmaker

from configs import dify_config
from constants.trigger import is_trigger_node_type
from constants.workflow_agent import WORKFLOW_AGENT_INPUT_TEXT_TRUNCATIONS_KEY
from core.app.apps.advanced_chat.app_config_manager import AdvancedChatAppConfigManager
from core.app.apps.workflow.app_config_manager import WorkflowAppConfigManager
from core.app.file_access import DatabaseFileAccessController
from core.entities import PluginCredentialType
from core.plugin.impl.model_runtime_factory import create_plugin_model_assembly, create_plugin_provider_manager
from core.repositories.human_input_repository import FormCreateParams, HumanInputFormRepositoryImpl
from core.workflow.human_input_adapter import (
    DeliveryChannelConfig,
    adapt_human_input_node_data_for_graph,
    parse_human_input_delivery_methods,
)
from core.workflow.llm_environment_variable import (
    LLMEnvironmentVariable,
    parse_llm_model_selector,
    resolve_llm_model_config,
    should_resolve_llm_model_selector,
    validate_llm_environment_model_references,
)
from core.workflow.node_execution_process_data import recover_agent_input_text_truncations
from core.workflow.node_factory import (
    LATEST_VERSION,
    get_node_type_classes_mapping,
    is_start_node_type,
)
from core.workflow.node_runtime import (
    apply_dify_debug_email_recipient,
)
from core.workflow.nodes.agent_v2.workspace_retirement_layer import retire_standalone_node_execution_workspaces
from core.workflow.nodes.human_input.callback import (
    DifyHITLCallback,
    render_form_content_before_submission,
    resolve_default_values,
)
from core.workflow.nodes.human_input.entities import FormInputConfig, HumanInputNodeData
from core.workflow.nodes.human_input.enums import HumanInputFormKind
from core.workflow.nodes.human_input.pause_reason import HumanInputRequired
from core.workflow.system_variables import (
    SystemVariableKey,
    build_bootstrap_variables,
    build_system_variables,
    default_system_variables,
    system_variable_selector,
)
from core.workflow.variable_pool_initializer import add_node_inputs_to_pool, add_variables_to_pool
from core.workflow.workflow_entry import WorkflowEntry
from domain.workflow.agent_node import is_dify_agent_node_data
from enterprise.telemetry.draft_trace import enqueue_draft_node_execution_trace
from enums import CloudPlan, DeploymentEdition
from events.app_event import app_draft_workflow_was_synced, app_published_workflow_was_updated
from extensions.application_services.agent_retirement import retire_unowned_workflow_agents
from extensions.ext_database import db
from extensions.ext_storage import storage
from factories.file_factory import build_from_mapping, build_from_mappings
from graphon.engine_events import (
    NodeEvent,
    NodeRunFailedEvent,
    NodeRunPauseRequestedEvent,
    NodeRunStartedEvent,
    NodeRunSucceededEvent,
)
from graphon.entities import WorkflowNodeExecution
from graphon.entities.graph_config import NodeConfigDict
from graphon.entities.pause_reason import ExternalWait
from graphon.enums import (
    ErrorStrategy,
    NodeType,
    WorkflowNodeExecutionMetadataKey,
    WorkflowNodeExecutionStatus,
)
from graphon.errors import WorkflowNodeRunFailedError
from graphon.file import File
from graphon.node_events import NodeRunResult
from graphon.nodes import BuiltinNodeTypes
from graphon.nodes.base.node import Node
from graphon.nodes.container_effects import ContainerAwaitRequest
from graphon.nodes.http_request import HTTP_REQUEST_CONFIG_FILTER_KEY, build_http_request_config
from graphon.nodes.llm.entities import ModelConfig
from graphon.nodes.start.entities import StartNodeData
from graphon.runtime import VariablePool
from graphon.variable_loader import load_into_variable_pool
from graphon.variables import SecretSegment, VariableBase
from graphon.variables.input_entities import VariableEntityType
from graphon.variables.variables import Variable
from libs.datetime_utils import naive_utc_now, to_utc_timestamp
from libs.helper import escape_like_pattern
from models import Account
from models.agent import (
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigSnapshot,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentSoulConfig
from models.human_input import HumanInputFormRecipient, RecipientType
from models.model import App, AppMode
from models.tools import WorkflowToolProvider
from models.workflow import (
    Workflow,
    WorkflowKind,
    WorkflowNodeExecutionModel,
    WorkflowNodeExecutionTriggeredFrom,
    WorkflowType,
    resolve_workflow_kind,
)
from repositories.app.availability import (
    DependencyAvailabilityStatus,
    find_disabled_workflow_tool_provider_ids,
    load_roster_agent_availability,
    load_workflow_tool_availability,
)
from repositories.workflow.factory import WorkflowRepositoryFactory
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references
from repositories.workflow.version_repository import (
    delete_workflow,
    find_draft_workflow,
    list_workflow_versions,
    update_workflow,
)
from services.agent_call_publication import PublicationCheckResult, incomplete_publication_check
from services.app.access import AppRunAccessFilter
from services.app.initial_access import start_like_source
from services.app_quota_service import AppQuotaService
from services.errors.app import (
    IsDraftWorkflowError,
    TriggerNodeLimitExceededError,
    WorkflowHashNotEqualError,
    WorkflowNotFoundError,
)
from services.errors.billing import BillingError
from services.errors.evaluation import (
    EvaluationDisabledError,
    EvaluationEntitlementUnavailableError,
    EvaluationPlanRequiredError,
)
from services.errors.workflow_service import DraftWorkflowDeletionError, WorkflowInUseError
from services.external_agents.contracts import EXTERNAL_AGENT_WAIT_TYPE
from services.external_agents.workflow_runtime import is_external_node
from services.feature_service import FeatureService
from services.file_adapters import build_file_service
from services.human_input_service import HumanInputService
from services.system_feature_service import SystemFeatureService
from services.workflow.draft_creation_lock import lock_draft_creation
from services.workflow.environment_variable_patch import merge_environment_variable_patch
from services.workflow.tool_credential_validation import check_tool_credentials
from services.workflow.tool_credentials import (
    ToolCredentialConfig,
    WorkflowToolEndUserAuthError,
    WorkflowTriggerEndUserAuthError,
    first_end_user_tool_node,
)
from services.workflow.tree_depth import validate_workflow_tree_depth
from services.workflow.workflow_converter import WorkflowConverter
from services.workflow_node_variables import get_human_input_form_variable_mapping
from services.workflow_run_agg import WorkflowRunAgg
from services.workflow_version_number_service import allocate_version_number

from .human_input_delivery_test_service import (
    DeliveryTestContext,
    DeliveryTestEmailRecipient,
    DeliveryTestError,
    DeliveryTestUnsupportedError,
    HumanInputDeliveryTestService,
)
from .workflow_draft_variable_service import DraftVariableSaver, DraftVarLoader, WorkflowDraftVariableService
from .workflow_restore import apply_published_workflow_snapshot_to_draft

if TYPE_CHECKING:
    from services.knowledge.retrieval.retrieval import KnowledgeRetriever


@dataclass(frozen=True)
class _DebugHumanInputNode:
    node_id: str
    title: str
    node_data: HumanInputNodeData
    variable_pool: VariablePool

    def render_form_content_before_submission(self) -> str:
        return render_form_content_before_submission(
            self.node_data,
            variable_pool=self.variable_pool,
        )

    def resolve_default_values(self) -> Mapping[str, Any]:
        return resolve_default_values(
            self.node_data,
            variable_pool=self.variable_pool,
        )

    def render_form_content_with_outputs(
        self,
        form_content: str,
        outputs: Mapping[str, Any],
        field_names: Sequence[str],
        form_inputs: Sequence[FormInputConfig] | None = None,
    ) -> str:
        return DifyHITLCallback.render_form_content_with_outputs(
            form_content=form_content,
            outputs=outputs,  # type: ignore[arg-type]
            field_names=field_names,
            form_inputs=form_inputs,
        )

    @property
    def workflow_execution_id(self) -> str:
        return "debug-human-input"

    @property
    def node_title(self) -> str:
        return self.title


HumanInputNode = _DebugHumanInputNode

_file_access_controller = DatabaseFileAccessController()


__all__ = ["DraftWorkflowDeletionError", "WorkflowInUseError", "WorkflowService"]


class WorkflowService:
    """
    Workflow Service
    """

    def __init__(self, session_maker: sessionmaker | None = None):
        """Initialize WorkflowService with repository dependencies."""
        if session_maker is None:
            session_maker = sessionmaker(bind=db.engine, expire_on_commit=False)
        self._node_execution_service_repo = WorkflowRepositoryFactory.create_api_workflow_node_execution_repository(
            session_maker
        )

    def get_node_last_run(self, app_model: App, workflow: Workflow, node_id: str) -> WorkflowNodeExecutionModel | None:
        """
        Get the most recent execution for a specific node.

        Args:
            app_model: The application model
            workflow: The workflow model
            node_id: The node identifier

        Returns:
            The most recent WorkflowNodeExecutionModel for the node, or None if not found
        """
        return self._node_execution_service_repo.get_node_last_execution(
            tenant_id=app_model.tenant_id,
            app_id=app_model.id,
            workflow_id=workflow.id,
            node_id=node_id,
        )

    def is_workflow_exist(self, app_model: App, *, session: Session) -> bool:
        stmt = select(
            exists().where(
                Workflow.tenant_id == app_model.tenant_id,
                Workflow.app_id == app_model.id,
                Workflow.version == Workflow.VERSION_DRAFT,
            )
        )
        return session.execute(stmt).scalar_one()

    @staticmethod
    def get_draft_workflow(app_model: App, *, session: Session) -> Workflow | None:
        """
        Return the app's draft workflow, or None if no draft exists.

        Reuses the caller's active session so workflow reads stay in the same
        transaction as the surrounding request or task. No service construction
        or Flask database binding is needed for this read.
        """
        return find_draft_workflow(session, tenant_id=app_model.tenant_id, app_id=app_model.id)

    def call_agent_checklist(self, *, app_model: App) -> PublicationCheckResult:
        """Read one admitted draft using the same direct-reference check as publication."""
        from sqlalchemy.exc import SQLAlchemyError

        from core.db.session_factory import get_session_maker
        from services.agent.workflow_publish_service import WorkflowAgentPublishService

        try:
            with get_session_maker()() as session:
                draft = self.get_draft_workflow(app_model, session=session)
                if draft is None:
                    raise WorkflowNotFoundError("No workflow draft found.")
                return WorkflowAgentPublishService.check_call_agent_references(session=session, draft_workflow=draft)
        except SQLAlchemyError:
            return incomplete_publication_check()

    def get_draft_workflow_for_update(self, app_model: App, *, session: Session) -> Workflow | None:
        """Lock and refresh the admitted App's draft for the caller's transaction.

        Preconditions: the App belongs to the admitted tenant and pending draft
        changes have not been written before acquiring this lock. Postconditions:
        an existing draft is refreshed from the database and locked until commit
        or rollback, so graph and Agent-binding writers share one serialization
        boundary. A missing draft returns None; no state is written by this read.
        """
        return session.scalar(
            select(Workflow)
            .where(
                Workflow.tenant_id == app_model.tenant_id,
                Workflow.app_id == app_model.id,
                Workflow.version == Workflow.VERSION_DRAFT,
            )
            .limit(1)
            .with_for_update()
            .execution_options(populate_existing=True, autoflush=False)
        )

    @staticmethod
    def get_published_workflow_by_id(
        app_model: App,
        workflow_id: str,
        *,
        session: Session,
        for_update: bool = False,
    ) -> Workflow | None:
        """Fetch a published workflow by ID in the caller's transaction.

        With ``for_update=True``, the source version stays locked until that
        transaction ends. Restore uses the lock while copying Agent bindings so
        a concurrent delete cannot release the same owner.
        """
        stmt = (
            select(Workflow)
            .where(
                Workflow.tenant_id == app_model.tenant_id,
                Workflow.app_id == app_model.id,
                Workflow.id == workflow_id,
            )
            .limit(1)
        )
        if for_update:
            stmt = stmt.with_for_update()
        workflow = session.scalar(stmt)
        if not workflow:
            return None
        if workflow.version == Workflow.VERSION_DRAFT:
            raise IsDraftWorkflowError(
                f"Cannot use draft workflow version. Workflow ID: {workflow_id}. "
                f"Please use a published workflow version or leave workflow_id empty."
            )
        return workflow

    def get_published_workflow(self, app_model: App, *, session: Session) -> Workflow | None:
        """
        Get published workflow

        Reuses the caller's active session so workflow reads stay in the same
        transaction as the surrounding request or task.
        """

        if not app_model.workflow_id:
            return None

        workflow = session.scalar(
            select(Workflow)
            .where(
                Workflow.tenant_id == app_model.tenant_id,
                Workflow.app_id == app_model.id,
                Workflow.id == app_model.workflow_id,
            )
            .limit(1)
        )

        return workflow

    def get_tenant_app_maintainers(
        self, app_ids: Sequence[str], tenant_id: str, *, session: Session
    ) -> dict[str, str | None]:
        """Return requested normal apps and their maintainers within a tenant."""
        if not app_ids:
            return {}

        stmt = select(App.id, App.maintainer).where(
            App.id.in_(app_ids), App.tenant_id == tenant_id, App.status == "normal"
        )
        return {str(app_id): maintainer for app_id, maintainer in session.execute(stmt)}

    def get_all_published_workflow(
        self,
        *,
        session: Session,
        app_model: App,
        page: int,
        limit: int,
        user_id: str | None,
        named_only: bool = False,
        include_draft: bool = True,
    ) -> tuple[Sequence[Workflow], bool]:
        """
        Get published workflow with pagination

        The console lists the draft alongside published versions (``include_draft=True``,
        the default); callers that only want published versions, where the draft would
        break restore or ordering, pass ``include_draft=False``.
        """
        if not app_model.workflow_id:
            return [], False

        return list_workflow_versions(
            session, app_model.tenant_id, app_model.id, page, limit, user_id, named_only, include_draft=include_draft
        )

    def list_published_evaluation_workflows(
        self,
        *,
        session: Session,
        tenant_id: str,
        page: int,
        limit: int,
        user_id: str | None = None,
        named_only: bool = False,
        keyword: str | None = None,
        run_access: AppRunAccessFilter | None = None,
    ) -> tuple[Sequence[Workflow], bool]:
        """List tenant evaluators, filtering run access before offset and has-more calculation.

        ``run_access=None`` preserves unrestricted internal callers. When a
        caller supplies a scope, neither an inaccessible App nor its workflow
        consumes a page slot or appears in the result.
        """
        stmt = (
            select(Workflow)
            .join(
                App,
                and_(
                    Workflow.app_id == App.id,
                    App.tenant_id == tenant_id,
                    App.workflow_id == Workflow.id,
                ),
            )
            .where(
                Workflow.tenant_id == tenant_id,
                Workflow.type == WorkflowType.WORKFLOW,
                Workflow.kind == WorkflowKind.EVALUATION,
                Workflow.version != Workflow.VERSION_DRAFT,
                App.status == "normal",
            )
        )
        if user_id:
            stmt = stmt.where(Workflow.created_by == user_id)
        if named_only:
            stmt = stmt.where(Workflow.marked_name != "")
        if keyword and (normalized_keyword := keyword.strip()):
            escaped_keyword = escape_like_pattern(normalized_keyword)
            pattern = f"%{escaped_keyword}%"
            stmt = stmt.where(
                or_(
                    Workflow.marked_name.ilike(pattern, escape="\\"),
                    App.name.ilike(pattern, escape="\\"),
                )
            )

        if run_access is not None:
            if run_access.allowed_app_ids is None:
                if run_access.denied_app_ids:
                    stmt = stmt.where(
                        or_(App.maintainer == run_access.account_id, App.id.not_in(run_access.denied_app_ids))
                    )
            else:
                allowed_app_ids = run_access.allowed_app_ids - run_access.denied_app_ids
                stmt = stmt.where(or_(App.maintainer == run_access.account_id, App.id.in_(allowed_app_ids)))

        workflows = session.scalars(
            stmt.order_by(Workflow.created_at.desc()).offset((page - 1) * limit).limit(limit + 1)
        ).all()
        has_more = len(workflows) > limit
        return workflows[:limit], has_more

    def sync_draft_workflow(
        self,
        *,
        app_model: App,
        graph: dict[str, Any],
        features: dict[str, Any],
        unique_hash: str | None,
        account: Account,
        environment_variables: Sequence[VariableBase],
        conversation_variables: Sequence[VariableBase],
        session: Session,
        environment_variable_upserts: Sequence[VariableBase] | None = None,
        deleted_environment_variable_ids: Sequence[str] = (),
        preserve_environment_variables: bool = False,
        commit: bool = True,
        sync_agent_bindings: bool = True,
        graph_only: bool = False,
        serialize_creation: bool = False,
    ) -> Workflow:
        """
        Sync draft workflow.

        DSL import disables the intermediate commit and Agent binding sync so
        portable package references can be materialized atomically after the
        draft workflow has received its target-workspace id.

        The Console editor and OpenAPI starter opt in to serialized creation
        and supply a transaction this method can commit. A hashless request
        rechecks the draft under the Redis lease before inserting and committing.
        Other callers retain the existing save behavior. Collaborative saves
        preserve independently persisted fields and merge a per-ID patch.
        External Agent permission RPCs run before either the creation lease or
        the draft row lock; binding synchronization stays in the save transaction.

        :raises WorkflowHashNotEqualError: The draft state differs from the request.
        :raises WorkflowDraftInitializationBusyError: Initialization could not acquire its lease.
        """
        if environment_variable_upserts is None and deleted_environment_variable_ids:
            raise ValueError("Deleted environment variable ids require an environment variable patch.")

        # Permission RPCs must precede both draft locks and the atomic save.
        if sync_agent_bindings:
            from core.rbac import RBACPermission, RBACResourceScope
            from services.enterprise.rbac_service import RBACService
            from services.external_agents.workflow_portability import iter_external_nodes

            for _node_id, data in iter_external_nodes(graph):
                binding = data.get("agent_binding") or {}
                identifier = binding.get("agent_id") if isinstance(binding, Mapping) else None
                if identifier and not RBACService.CheckAccess.check(
                    app_model.tenant_id,
                    account.id,
                    scene=RBACPermission.AGENT_PREVIEW,
                    resource_type=RBACResourceScope.AGENT,
                    resource_id=identifier,
                ):
                    raise ValueError("The selected External Agent is not accessible.")

        initializing = serialize_creation and unique_hash is None
        if initializing:
            if not commit:
                raise ValueError("Serialized draft creation requires the save to commit.")
            if self.is_workflow_exist(app_model, session=session):
                raise WorkflowHashNotEqualError()

        with (
            lock_draft_creation(tenant_id=app_model.tenant_id, app_id=app_model.id, session=session)
            if initializing
            else nullcontext()
        ):
            workflow = self.get_draft_workflow_for_update(app_model=app_model, session=session)
            previous_upload_file_payloads = (
                (workflow.graph, workflow._conversation_variables) if workflow is not None else ()
            )
            if (workflow is not None or serialize_creation) and unique_hash != (
                workflow.unique_hash if workflow is not None else None
            ):
                raise WorkflowHashNotEqualError()

            # Collaboration persists features and variables through dedicated endpoints. A graph save
            # must not overwrite those newer database values with another collaborator's stale cache.
            if not graph_only or not workflow:
                self.validate_features_structure(app_model=app_model, features=features)

            # validate graph structure
            self.validate_graph_structure(graph=graph)

            previous_workflow_tool_bindings = (
                self._workflow_tool_node_bindings(workflow.graph_dict) if workflow is not None else set()
            )
            new_workflow_tool_provider_ids = {
                provider_id
                for node_id, provider_id in self._workflow_tool_node_bindings(graph)
                if (node_id, provider_id) not in previous_workflow_tool_bindings
            }
            if new_workflow_tool_provider_ids and find_disabled_workflow_tool_provider_ids(
                session,
                tenant_id=app_model.tenant_id,
                provider_ids=tuple(new_workflow_tool_provider_ids),
            ):
                raise ValueError("Cannot add a disabled workflow tool.")

            # create draft workflow if not found
            if not workflow:
                initial_environment_variables = (
                    merge_environment_variable_patch(
                        environment_variables,
                        environment_variable_upserts,
                        deleted_environment_variable_ids,
                    )
                    if environment_variable_upserts is not None
                    else list(environment_variables)
                )
                workflow = Workflow(
                    tenant_id=app_model.tenant_id,
                    app_id=app_model.id,
                    type=WorkflowType.from_app_mode(app_model.mode),
                    version=Workflow.VERSION_DRAFT,
                    graph=json.dumps(graph),
                    _features=json.dumps(features),
                    created_by=account.id,
                    _environment_variables=initial_environment_variables,
                    _conversation_variables=conversation_variables,
                )
                session.add(workflow)
            # update draft workflow if found
            else:
                workflow.graph = json.dumps(graph)
                workflow.updated_by = account.id
                workflow.updated_at = naive_utc_now()
                if not graph_only:
                    workflow.features = json.dumps(features)
                    workflow.conversation_variables = conversation_variables
                if environment_variable_upserts is not None:
                    workflow.environment_variables = merge_environment_variable_patch(
                        workflow.environment_variables,
                        environment_variable_upserts,
                        deleted_environment_variable_ids,
                    )
                elif not graph_only and not preserve_environment_variables:
                    workflow.environment_variables = environment_variables

            from services.agent.workflow_publish_service import WorkflowAgentPublishService

            lock_new_workflow_upload_file_references(
                session,
                tenant_id=app_model.tenant_id,
                previous_payloads=previous_upload_file_payloads,
                current_payloads=(workflow.graph, workflow._conversation_variables),
            )
            session.flush()
            retirement_candidates: set[str] = set()
            if sync_agent_bindings:
                retirement_candidates = WorkflowAgentPublishService.sync_agent_bindings_for_draft(
                    session=session,
                    draft_workflow=workflow,
                    account_id=account.id,
                )
                WorkflowAgentPublishService.validate_agent_nodes_for_draft_sync(
                    session=session,
                    draft_workflow=workflow,
                )

            # commit db session changes
            if commit:
                session.commit()

        if commit:
            retire_unowned_workflow_agents(
                tenant_id=app_model.tenant_id,
                agent_ids=retirement_candidates,
                account_id=account.id,
            )
            app_draft_workflow_was_synced.send(app_model, synced_draft_workflow=workflow)

        # return draft workflow
        return workflow

    def patch_draft_workflow_environment_variables(
        self,
        *,
        app_model: App,
        environment_variables: Sequence[VariableBase],
        deleted_environment_variable_ids: Sequence[str],
        account: Account,
        session: Session,
    ) -> None:
        """Atomically merge per-ID environment-variable upserts and deletions into a draft workflow.

        The draft row is locked before reading its current variables so concurrent patches preserve
        variables they do not touch. Existing variables keep their order and new variables are appended.
        The transaction is committed before this method returns.
        """
        workflow = self.get_draft_workflow_for_update(app_model=app_model, session=session)
        if not workflow:
            raise ValueError("No draft workflow found.")

        workflow.environment_variables = merge_environment_variable_patch(
            workflow.environment_variables,
            environment_variables,
            deleted_environment_variable_ids,
        )
        workflow.updated_by = account.id
        workflow.updated_at = naive_utc_now()
        session.commit()

    def update_draft_workflow_features(
        self,
        *,
        app_model: App,
        features: dict,
        account: Account,
        session: Session,
    ):
        """
        Update draft workflow features
        """
        # fetch draft workflow by app_model
        workflow = self.get_draft_workflow(app_model=app_model, session=session)

        if not workflow:
            raise ValueError("No draft workflow found.")

        # validate features structure
        self.validate_features_structure(app_model=app_model, features=features)

        workflow.features = json.dumps(features)
        workflow.updated_by = account.id
        workflow.updated_at = naive_utc_now()

        # commit db session changes
        session.commit()

    def restore_published_workflow_to_draft(
        self,
        *,
        app_model: App,
        workflow_id: str,
        account: Account,
        session: Session,
    ) -> Workflow:
        """Restore a published workflow snapshot into the draft workflow.

        Secret environment variables are copied server-side from the selected
        published workflow so the normal draft sync flow stays stateless.

        Preconditions: the caller has admitted the App, account and source ID.
        Postconditions: the source and destination draft stay locked while their
        graph and Agent bindings are copied atomically; a concurrent Composer
        save cannot interleave. Validation failure commits no draft changes.
        """
        source_workflow = self.get_published_workflow_by_id(
            app_model=app_model,
            workflow_id=workflow_id,
            session=session,
            for_update=True,
        )
        if not source_workflow:
            raise WorkflowNotFoundError("Workflow not found.")

        self.validate_features_structure(app_model=app_model, features=source_workflow.normalized_features_dict)
        self.validate_graph_structure(graph=source_workflow.graph_dict)

        draft_workflow = self.get_draft_workflow_for_update(app_model=app_model, session=session)
        previous_upload_file_payloads = (
            (draft_workflow.graph, draft_workflow._conversation_variables) if draft_workflow is not None else ()
        )
        draft_workflow, is_new_draft = apply_published_workflow_snapshot_to_draft(
            tenant_id=app_model.tenant_id,
            app_id=app_model.id,
            source_workflow=source_workflow,
            draft_workflow=draft_workflow,
            account_id=account.id,
            updated_at_factory=naive_utc_now,
        )

        if is_new_draft:
            session.add(draft_workflow)

        lock_new_workflow_upload_file_references(
            session,
            tenant_id=app_model.tenant_id,
            previous_payloads=previous_upload_file_payloads,
            current_payloads=(draft_workflow.graph, draft_workflow._conversation_variables),
        )

        from services.agent.workflow_publish_service import WorkflowAgentPublishService

        session.flush()
        retirement_candidates = WorkflowAgentPublishService.restore_agent_node_bindings_to_draft(
            session=session,
            source_workflow=source_workflow,
            draft_workflow=draft_workflow,
            account_id=account.id,
        )

        session.commit()
        retire_unowned_workflow_agents(
            tenant_id=app_model.tenant_id,
            agent_ids=retirement_candidates,
            account_id=account.id,
        )
        app_draft_workflow_was_synced.send(app_model, synced_draft_workflow=draft_workflow)

        return draft_workflow

    def publish_workflow(
        self,
        *,
        session: Session,
        app_model: App,
        account: Account,
        marked_name: str = "",
        marked_comment: str = "",
        workflow_kind: WorkflowKind | None = None,
    ) -> Workflow:
        """Publish an existing draft, preserving the active kind unless one is requested.

        The caller supplies the app, account and session. A successful call adds
        a version with the resolved kind. Evaluator publication requires Evaluation
        to be enabled and a paid plan on Cloud.

        Preconditions: the caller has admitted the App and account. Postconditions:
        the refreshed draft is locked until the caller commits or rolls back, so
        the copied graph and Agent node jobs represent the same session-policy
        generation. On Cloud each branch must fit the tenant's current depth limit;
        validation or entitlement failure publishes no version.
        """
        workflow_kind = self._resolve_publish_workflow_kind(
            session=session,
            app_model=app_model,
            requested_kind=workflow_kind,
        )
        if workflow_kind == WorkflowKind.EVALUATION and not dify_config.ENABLE_EVALUATION:
            raise EvaluationDisabledError()

        # Resolve Cloud subscription policy once before locking the draft; validate the graph we actually copy.
        try:
            publish_entitlement = FeatureService.get_workflow_publish_entitlement(app_model.tenant_id)
        except BillingError as exc:
            if workflow_kind == WorkflowKind.EVALUATION:
                raise EvaluationEntitlementUnavailableError() from exc
            raise
        if workflow_kind == WorkflowKind.EVALUATION:
            self._require_evaluation_workflow_access(
                app_model.tenant_id,
                plan=publish_entitlement.plan if publish_entitlement is not None else None,
            )

        from services.agent.workflow_publish_service import WorkflowAgentPublishService

        tool_checks = WorkflowAgentPublishService.prepare_tool_checks(
            session=session, tenant_id=app_model.tenant_id, app_id=app_model.id
        )
        draft_workflow = self.get_draft_workflow_for_update(app_model=app_model, session=session)
        if not draft_workflow:
            raise ValueError("No valid workflow found.")
        if publish_entitlement is not None:
            validate_workflow_tree_depth(draft_workflow.graph_dict, publish_entitlement.workflow_max_tree_depth)

        validate_llm_environment_model_references(
            graph=draft_workflow.graph_dict,
            environment_variables=draft_workflow.environment_variables,
        )

        self._validate_publish_tool_credentials(draft_workflow)

        # Validate credentials before publishing, for credential policy check
        if SystemFeatureService.is_plugin_manager_enabled():
            self._validate_workflow_credentials(draft_workflow, session=session)

        # validate graph structure
        self.validate_graph_structure(graph=draft_workflow.graph_dict)
        from services.knowledge_fs.knowledge_retrieval_v2.validation import (
            validate_control_space_references,
        )

        validate_control_space_references(
            session=session,
            tenant_id=app_model.tenant_id,
            graph=draft_workflow.graph_dict,
        )
        if workflow_kind == WorkflowKind.EVALUATION:
            self._validate_evaluation_workflow_nodes(draft_workflow)

        WorkflowAgentPublishService.validate_agent_nodes_for_publish(
            tool_checks=tool_checks,
            session=session,
            draft_workflow=draft_workflow,
        )

        # Evaluators already passed the Cloud paid-plan check above; only standard
        # workflows enforce the Sandbox trigger limit.
        if (
            publish_entitlement is not None
            and workflow_kind != WorkflowKind.EVALUATION
            and publish_entitlement.plan == CloudPlan.SANDBOX
        ):
            # Check trigger node count limit for SANDBOX plan
            trigger_node_count = sum(
                1
                for _, node_data in draft_workflow.walk_nodes()
                if (node_type_str := node_data.get("type"))
                and isinstance(node_type_str, str)
                and is_trigger_node_type(node_type_str)
            )
            if trigger_node_count > 2:
                raise TriggerNodeLimitExceededError(count=trigger_node_count, limit=2)

        if node_id := first_end_user_tool_node(draft_workflow.graph_dict):
            # Finish external validation before serializing publication with Tool conversion.
            session.scalar(
                select(App.id).where(App.id == app_model.id, App.tenant_id == app_model.tenant_id).with_for_update()
            )
            tool_id = session.scalar(
                select(WorkflowToolProvider.id)
                .where(
                    WorkflowToolProvider.tenant_id == app_model.tenant_id,
                    WorkflowToolProvider.app_id == app_model.id,
                )
                .with_for_update()
            )
            if tool_id is not None:
                raise WorkflowToolEndUserAuthError(node_id)

        # create new workflow
        workflow = Workflow.new(
            tenant_id=app_model.tenant_id,
            app_id=app_model.id,
            type=draft_workflow.type,
            version=Workflow.version_from_datetime(naive_utc_now()),
            version_number=allocate_version_number(session=session, app_id=app_model.id),
            graph=draft_workflow.graph,
            created_by=account.id,
            environment_variables=draft_workflow.environment_variables,
            conversation_variables=draft_workflow.conversation_variables,
            marked_name=marked_name,
            marked_comment=marked_comment,
            rag_pipeline_variables=draft_workflow.rag_pipeline_variables,
            features=draft_workflow.features,
            kind=workflow_kind.value,
        )

        # commit db session changes
        lock_new_workflow_upload_file_references(
            session,
            tenant_id=app_model.tenant_id,
            current_payloads=(workflow.graph, workflow._conversation_variables),
        )
        session.add(workflow)
        WorkflowAgentPublishService.copy_agent_node_bindings_to_published(
            session=session,
            draft_workflow=draft_workflow,
            published_workflow=workflow,
        )

        # trigger app workflow events
        app_published_workflow_was_updated.send(app_model, published_workflow=workflow, session=session)

        # return new workflow
        return workflow

    def _validate_publish_tool_credentials(self, workflow: Workflow) -> None:
        """Reject the first invalid tool authentication configuration before publication."""
        from clients.plugin.auth import PluginCredentialAuthClient
        from services.end_user_connection_adapters import (
            PluginApiKeyCredentialGateway,
            validate_provider_authentication,
        )
        from services.end_user_connections.errors import ConnectionConfigurationError

        graph = workflow.graph_dict
        if issues := check_tool_credentials(graph, complete=True):
            issue = issues[0]
            location = ".".join(str(part) for part in issue.path)
            raise ValueError(f"Node {issue.node_id} ({location}): {issue.message}")

        nodes = [node for node in graph.get("nodes", []) if node.get("type") != "custom-note"]
        has_trigger = any(
            isinstance(node.get("data", {}).get("type"), str) and is_trigger_node_type(node["data"]["type"])
            for node in nodes
        )
        providers = PluginApiKeyCredentialGateway(auth=PluginCredentialAuthClient())
        for node in nodes:
            data = node.get("data", {})
            node_id = node.get("id")
            if data.get("type") != "tool":
                continue
            config = ToolCredentialConfig.model_validate(data)
            if config.credential_source != "end_user":
                continue
            if has_trigger:
                raise WorkflowTriggerEndUserAuthError(str(node_id))
            assert config.end_user_auth is not None
            try:
                provider = providers.provider(workflow.tenant_id, data["provider_id"])
                provider.get_tool(data["tool_name"])
                validate_provider_authentication(provider, config.end_user_auth)
            except (ConnectionConfigurationError, ValueError) as exc:
                raise ValueError(
                    f"Node {node_id}: The provider or tool does not support this authentication configuration."
                ) from exc

    @staticmethod
    def _resolve_publish_workflow_kind(
        *,
        session: Session,
        app_model: App,
        requested_kind: WorkflowKind | None,
    ) -> WorkflowKind:
        """Keep evaluator apps as evaluators across ordinary draft publishes."""
        if requested_kind is not None:
            return requested_kind
        if not app_model.workflow_id:
            return WorkflowKind.STANDARD

        active_kind = session.scalar(
            select(Workflow.kind).where(
                Workflow.tenant_id == app_model.tenant_id,
                Workflow.app_id == app_model.id,
                Workflow.id == app_model.workflow_id,
                Workflow.version != Workflow.VERSION_DRAFT,
            )
        )
        return (
            WorkflowKind.EVALUATION
            if resolve_workflow_kind(active_kind) == WorkflowKind.EVALUATION
            else WorkflowKind.STANDARD
        )

    @staticmethod
    def _require_evaluation_workflow_access(tenant_id: str, *, plan: CloudPlan | None = None) -> None:
        """Check deployment availability and Cloud billing for a trusted tenant.

        A disabled deployment raises an error before billing. When enabled,
        Cloud Sandbox raises a plan error and billing failures raise an unavailable
        error. A caller that already loaded the subscription passes ``plan`` to
        skip a second lookup. The check performs no workflow writes.
        """
        if not dify_config.ENABLE_EVALUATION:
            raise EvaluationDisabledError()
        if dify_config.DEPLOYMENT_EDITION != DeploymentEdition.CLOUD:
            return
        if plan is None:
            try:
                plan = FeatureService.get_workspace_plan(tenant_id)
            except BillingError as exc:
                raise EvaluationEntitlementUnavailableError() from exc
        if plan is None or not plan.is_paid:
            raise EvaluationPlanRequiredError()

    def publish_evaluation_workflow(
        self,
        *,
        session: Session,
        app_model: App,
        account: Account,
        marked_name: str = "",
        marked_comment: str = "",
    ) -> Workflow:
        """Publish through the standard pipeline while marking the version as an evaluator."""
        return self.publish_workflow(
            session=session,
            app_model=app_model,
            account=account,
            marked_name=marked_name,
            marked_comment=marked_comment,
            workflow_kind=WorkflowKind.EVALUATION,
        )

    def publish_evaluation_workflow_for_app(
        self,
        *,
        app_model: App,
        account: Account,
        marked_name: str = "",
        marked_comment: str = "",
    ) -> datetime:
        """Publish and activate an evaluator in one transaction."""
        with sessionmaker(db.engine).begin() as session:
            workflow = self.publish_evaluation_workflow(
                session=session,
                app_model=app_model,
                account=account,
                marked_name=marked_name,
                marked_comment=marked_comment,
            )
            app_in_session = session.get(App, app_model.id)
            if app_in_session is not None:
                app_in_session.workflow_id = workflow.id
                app_in_session.updated_by = account.id
                app_in_session.updated_at = naive_utc_now()
            return workflow.created_at

    def convert_published_workflow_kind(
        self,
        *,
        session: Session,
        app_model: App,
        target_kind: WorkflowKind,
        account: Account,
    ) -> Workflow:
        """Convert a published version between standard and evaluation kinds.

        The caller supplies a valid target kind, app, account and session. Both
        conversion directions require Evaluation to be enabled and a paid plan on
        Cloud. Denied requests leave the published workflow unchanged. Publication
        receivers use the same session, so their failures do not commit a conversion.
        """
        if target_kind not in {WorkflowKind.STANDARD, WorkflowKind.EVALUATION}:
            raise ValueError("target_kind must be either 'standard' or 'evaluation'")
        self._require_evaluation_workflow_access(app_model.tenant_id)
        if not app_model.workflow_id:
            raise WorkflowNotFoundError("Published workflow not found")

        workflow = session.scalar(
            select(Workflow).where(
                Workflow.tenant_id == app_model.tenant_id,
                Workflow.app_id == app_model.id,
                Workflow.id == app_model.workflow_id,
                Workflow.version != Workflow.VERSION_DRAFT,
            )
        )
        if workflow is None:
            raise WorkflowNotFoundError("Published workflow not found")
        if workflow.resolved_kind == target_kind:
            return workflow
        if target_kind == WorkflowKind.EVALUATION:
            self._validate_evaluation_workflow_nodes(workflow)

        workflow.kind = target_kind
        workflow.updated_by = account.id
        workflow.updated_at = naive_utc_now()
        app_published_workflow_was_updated.send(app_model, published_workflow=workflow, session=session)
        return workflow

    def convert_published_workflow_kind_for_app(
        self, *, app_model: App, target_kind: WorkflowKind, account: Account
    ) -> tuple[str, str, str, datetime]:
        """Convert a published workflow kind and return its response fields."""
        with sessionmaker(db.engine).begin() as session:
            workflow = self.convert_published_workflow_kind(
                session=session, app_model=app_model, target_kind=target_kind, account=account
            )
            return (
                workflow.id,
                workflow.type.value,
                workflow.resolved_kind.value,
                workflow.updated_at or workflow.created_at,
            )

    @staticmethod
    def _validate_evaluation_workflow_nodes(workflow: Workflow) -> None:
        """Validate that an evaluator has synchronous workflow inputs and declared outputs."""
        if workflow.type != WorkflowType.WORKFLOW:
            raise ValueError("Evaluation workflows must use the workflow app type.")

        disallowed_nodes: list[tuple[str, str]] = []
        has_declared_output = False
        for node_id, node_data in workflow.walk_nodes():
            node_type = node_data.get("type")
            if not isinstance(node_type, str):
                continue
            if node_type == BuiltinNodeTypes.HUMAN_INPUT or is_trigger_node_type(node_type):
                disallowed_nodes.append((node_id, node_type))
            if node_type == BuiltinNodeTypes.END:
                outputs = node_data.get("outputs")
                if isinstance(outputs, list) and any(
                    isinstance(output, Mapping) and isinstance(output.get("variable"), str) and output["variable"]
                    for output in outputs
                ):
                    has_declared_output = True

        if disallowed_nodes:
            formatted_nodes = ", ".join(f"{node_id}:{node_type}" for node_id, node_type in disallowed_nodes)
            raise ValueError(
                "Evaluation workflow cannot contain trigger or human-input nodes. "
                f"Found disallowed nodes: {formatted_nodes}"
            )
        if not has_declared_output:
            raise ValueError("Evaluation workflows must declare at least one End node output.")

    def _validate_workflow_credentials(self, workflow: Workflow, *, session: Session) -> None:
        """
        Validate all credentials in workflow nodes before publishing.

        :param workflow: The workflow to validate
        :raises ValueError: If any credentials violate policy compliance
        """
        graph_dict = workflow.graph_dict
        nodes = graph_dict.get("nodes", [])
        has_llm_model_reference = any(
            node.get("data", {}).get("type") == "llm"
            and should_resolve_llm_model_selector(node.get("data", {}).get("model_selector"))
            for node in nodes
        )
        environment_variables = (
            {variable.name: variable for variable in workflow.environment_variables} if has_llm_model_reference else {}
        )

        for node in nodes:
            self.validate_node_credentials(workflow.tenant_id, node, environment_variables, session=session)

    def validate_node_credentials(
        self,
        tenant_id: str,
        node: Mapping[str, Any],
        environment_variables: Mapping[str, VariableBase],
        *,
        session: Session,
    ) -> None:
        """Publish's credential check for one node.

        :raises ValueError: naming the node when a credential it needs violates policy or is unusable
        """
        node_data = node.get("data", {})
        node_type = node_data.get("type")
        node_id = node.get("id", "unknown")

        try:
            # Extract and validate credentials based on node type
            if node_type == "tool":
                config = ToolCredentialConfig.model_validate(node_data)
                if config.credential_source != "workspace":
                    return
                credential_id = node_data.get("credential_id")
                provider = node_data.get("provider_id")
                if provider:
                    if credential_id:
                        # Check specific credential
                        from core.helper.credential_utils import check_credential_policy_compliance

                        check_credential_policy_compliance(
                            credential_id=credential_id,
                            provider=provider,
                            credential_type=PluginCredentialType.TOOL,
                        )
                    else:
                        # Check default workspace credential for this provider
                        self._check_default_tool_credential(tenant_id, provider, session=session)

            elif node_type == "agent":
                agent_params = node_data.get("agent_parameters", {})

                model_config = agent_params.get("model", {}).get("value", {})
                if model_config.get("provider") and model_config.get("model"):
                    self._validate_llm_model_config(tenant_id, model_config["provider"], model_config["model"])

                    # Validate load balancing credentials for agent model if load balancing is enabled
                    agent_model_node_data = {"model": model_config}
                    self._validate_load_balancing_credentials(
                        tenant_id, agent_model_node_data, node_id, session=session
                    )

                # Validate agent tools
                tools = agent_params.get("tools", {}).get("value", [])
                for tool in tools:
                    # Agent tools store provider in provider_name field
                    provider = tool.get("provider_name")
                    credential_id = tool.get("credential_id")
                    if provider:
                        if credential_id:
                            from core.helper.credential_utils import check_credential_policy_compliance

                            check_credential_policy_compliance(credential_id, provider, PluginCredentialType.TOOL)
                        else:
                            self._check_default_tool_credential(tenant_id, provider, session=session)

            elif node_type in ["llm", "knowledge_retrieval", "parameter_extractor", "question_classifier"]:
                validation_node_data = node_data
                model_config = node_data.get("model", {})
                if node_type == "llm" and should_resolve_llm_model_selector(node_data.get("model_selector")):
                    selector = parse_llm_model_selector(node_data["model_selector"])
                    variable = environment_variables.get(selector[1])
                    if not isinstance(variable, LLMEnvironmentVariable):
                        raise ValueError(
                            f"LLM environment variable '{selector[1]}' was not found or is not an LLM variable"
                        )
                    resolved_model = resolve_llm_model_config(
                        node_model=ModelConfig.model_validate(model_config),
                        variable_name=selector[1],
                        variable_value=variable.value,
                    )
                    model_config = resolved_model.model_dump(mode="json")
                    validation_node_data = {**node_data, "model": model_config}
                provider = model_config.get("provider")
                model_name = model_config.get("name")

                if provider and model_name:
                    # Validate that the provider+model combination can fetch valid credentials
                    self._validate_llm_model_config(tenant_id, provider, model_name)
                    # Validate load balancing credentials if load balancing is enabled
                    self._validate_load_balancing_credentials(tenant_id, validation_node_data, node_id, session=session)
                else:
                    raise ValueError(f"Node {node_id} ({node_type}): Missing provider or model configuration")

        except Exception as e:
            if isinstance(e, ValueError):
                raise e
            else:
                raise ValueError(f"Node {node_id} ({node_type}): {str(e)}") from e

    def _validate_llm_model_config(self, tenant_id: str, provider: str, model_name: str) -> None:
        """
        Validate that an LLM model configuration can fetch valid credentials and has active status.

        This method attempts to get the model instance and validates that:
        1. The provider exists and is configured
        2. The model exists in the provider
        3. Credentials can be fetched for the model
        4. The credentials pass policy compliance checks
        5. The model status is ACTIVE (not NO_CONFIGURE, DISABLED, etc.)

        :param tenant_id: The tenant ID
        :param provider: The provider name
        :param model_name: The model name
        :raises ValueError: If the model configuration is invalid or credentials fail policy checks
        """
        try:
            from graphon.model_runtime.entities.model_entities import ModelType

            # Model instance resolution and provider status lookup must reuse the
            # same request-scoped runtime so validation does not silently split
            # provider discovery and credential reads across different caches.
            assembly = create_plugin_model_assembly(tenant_id=tenant_id)

            # Get model instance to validate provider+model combination
            assembly.model_manager.get_model_instance(
                tenant_id=tenant_id, provider=provider, model_type=ModelType.LLM, model=model_name
            )

            # The ModelInstance constructor will automatically check credential policy compliance
            # via ProviderConfiguration.get_current_credentials() -> _check_credential_policy_compliance()
            # If it fails, an exception will be raised

            # Additionally, check the model status to ensure it's ACTIVE
            provider_configurations = assembly.provider_manager.get_configurations(tenant_id)
            models = provider_configurations.get_models(provider=provider, model_type=ModelType.LLM)

            target_model = None
            for model in models:
                if model.model == model_name and model.provider.provider == provider:
                    target_model = model
                    break

            if target_model:
                target_model.raise_for_status()
            else:
                raise ValueError(f"Model {model_name} not found for provider {provider}")

        except Exception as e:
            raise ValueError(
                f"Failed to validate LLM model configuration (provider: {provider}, model: {model_name}): {str(e)}"
            ) from e

    def _check_default_tool_credential(self, tenant_id: str, provider: str, *, session: Session) -> None:
        """
        Check credential policy compliance for the default workspace credential of a tool provider.

        This method finds the default credential for the given provider and validates it.
        Uses the same fallback logic as runtime to handle deauthorized credentials.

        :param tenant_id: The tenant ID
        :param provider: The tool provider name
        :raises ValueError: If no default credential exists or if it fails policy compliance
        """
        try:
            from models.tools import BuiltinToolProvider

            # Use the same fallback logic as runtime: get the first available credential
            # ordered by is_default DESC, created_at ASC (same as tool_manager.py)
            default_provider = session.scalar(
                select(BuiltinToolProvider)
                .where(
                    BuiltinToolProvider.tenant_id == tenant_id,
                    BuiltinToolProvider.provider == provider,
                )
                .order_by(BuiltinToolProvider.is_default.desc(), BuiltinToolProvider.created_at.asc())
                .limit(1)
            )

            if not default_provider:
                # plugin does not require credentials, skip
                return

            # Check credential policy compliance using the default credential ID
            from core.helper.credential_utils import check_credential_policy_compliance

            check_credential_policy_compliance(
                credential_id=default_provider.id,
                provider=provider,
                credential_type=PluginCredentialType.TOOL,
                check_existence=False,
            )

        except Exception as e:
            raise ValueError(f"Failed to validate default credential for tool provider {provider}: {str(e)}") from e

    def _validate_load_balancing_credentials(
        self, tenant_id: str, node_data: Mapping[str, Any], node_id: str, *, session: Session
    ) -> None:
        """
        Validate load balancing credentials for a workflow node.

        :param tenant_id: The workspace that owns the workflow
        :param node_data: The node data containing model configuration
        :param node_id: The node ID for error reporting
        :raises ValueError: If load balancing credentials violate policy compliance
        """
        # Extract model configuration
        model_config = node_data.get("model", {})
        provider = model_config.get("provider")
        model_name = model_config.get("name")

        if not provider or not model_name:
            return  # No model config to validate

        # Check if this model has load balancing enabled
        if self._is_load_balancing_enabled(tenant_id, provider, model_name):
            # Get all load balancing configurations for this model
            load_balancing_configs = self._get_load_balancing_configs(tenant_id, provider, model_name, session=session)
            # Validate each load balancing configuration
            try:
                for config in load_balancing_configs:
                    if config.get("credential_id"):
                        from core.helper.credential_utils import check_credential_policy_compliance

                        check_credential_policy_compliance(
                            config["credential_id"], provider, PluginCredentialType.MODEL
                        )
            except Exception as e:
                raise ValueError(f"Invalid load balancing credentials for {provider}/{model_name}: {str(e)}") from e

    def _is_load_balancing_enabled(self, tenant_id: str, provider: str, model_name: str) -> bool:
        """
        Check if load balancing is enabled for a specific model.

        :param tenant_id: The tenant ID
        :param provider: The provider name
        :param model_name: The model name
        :return: True if load balancing is enabled, False otherwise
        """
        try:
            from graphon.model_runtime.entities.model_entities import ModelType

            # Get provider configurations
            provider_manager = create_plugin_provider_manager(tenant_id=tenant_id)
            provider_configurations = provider_manager.get_configurations(tenant_id)
            provider_configuration = provider_configurations.get(provider)

            if not provider_configuration:
                return False

            # Get provider model setting
            provider_model_setting = provider_configuration.get_provider_model_setting(
                model_type=ModelType.LLM,
                model=model_name,
            )
            return provider_model_setting is not None and provider_model_setting.load_balancing_enabled

        except Exception:
            # If we can't determine the status, assume load balancing is not enabled
            return False

    def _get_load_balancing_configs(
        self, tenant_id: str, provider: str, model_name: str, *, session: Session
    ) -> list[dict[str, Any]]:
        """
        Get all load balancing configurations for a model.

        :param tenant_id: The tenant ID
        :param provider: The provider name
        :param model_name: The model name
        :return: List of load balancing configuration dictionaries
        """
        try:
            from services.model_load_balancing_service import ModelLoadBalancingService

            model_load_balancing_service = ModelLoadBalancingService()
            _, configs = model_load_balancing_service.get_load_balancing_configs(
                tenant_id=tenant_id,
                provider=provider,
                model=model_name,
                model_type="llm",  # Load balancing is primarily used for LLM models
                session=session,
                config_from="predefined-model",  # Check both predefined and custom models
            )

            _, custom_configs = model_load_balancing_service.get_load_balancing_configs(
                tenant_id=tenant_id,
                provider=provider,
                model=model_name,
                model_type="llm",
                session=session,
                config_from="custom-model",
            )
            all_configs = cast(list[dict[str, Any]], configs) + cast(list[dict[str, Any]], custom_configs)

            return [config for config in all_configs if config.get("credential_id")]

        except Exception:
            # If we can't get the configurations, return empty list
            # This will prevent validation errors from breaking the workflow
            return []

    @staticmethod
    def get_default_block_configs() -> Sequence[Mapping[str, object]]:
        """
        Get default block configs
        """
        # return default block config
        default_block_configs: list[Mapping[str, object]] = []
        for node_type, node_class_mapping in get_node_type_classes_mapping().items():
            node_class = node_class_mapping[LATEST_VERSION]
            filters = None
            if node_type == BuiltinNodeTypes.HTTP_REQUEST:
                filters = {
                    HTTP_REQUEST_CONFIG_FILTER_KEY: build_http_request_config(
                        max_connect_timeout=dify_config.HTTP_REQUEST_MAX_CONNECT_TIMEOUT,
                        max_read_timeout=dify_config.HTTP_REQUEST_MAX_READ_TIMEOUT,
                        max_write_timeout=dify_config.HTTP_REQUEST_MAX_WRITE_TIMEOUT,
                        max_binary_size=dify_config.HTTP_REQUEST_NODE_MAX_BINARY_SIZE,
                        max_text_size=dify_config.HTTP_REQUEST_NODE_MAX_TEXT_SIZE,
                        ssl_verify=dify_config.HTTP_REQUEST_NODE_SSL_VERIFY,
                        ssrf_default_max_retries=dify_config.SSRF_DEFAULT_MAX_RETRIES,
                    )
                }
            default_config = node_class.get_default_config(filters=filters)
            if default_config:
                default_block_configs.append(default_config)

        return default_block_configs

    @staticmethod
    def get_default_block_config(node_type: str, filters: Mapping[str, object] | None = None) -> Mapping[str, object]:
        """
        Get default config of node.
        :param node_type: node type
        :param filters: filter by node config parameters.
        :return:
        """
        node_type_enum: NodeType = node_type
        node_mapping = get_node_type_classes_mapping()

        # return default block config
        if node_type_enum not in node_mapping:
            return {}

        node_class = node_mapping[node_type_enum][LATEST_VERSION]
        resolved_filters = dict(filters) if filters else {}
        if node_type_enum == BuiltinNodeTypes.HTTP_REQUEST and HTTP_REQUEST_CONFIG_FILTER_KEY not in resolved_filters:
            resolved_filters[HTTP_REQUEST_CONFIG_FILTER_KEY] = build_http_request_config(
                max_connect_timeout=dify_config.HTTP_REQUEST_MAX_CONNECT_TIMEOUT,
                max_read_timeout=dify_config.HTTP_REQUEST_MAX_READ_TIMEOUT,
                max_write_timeout=dify_config.HTTP_REQUEST_MAX_WRITE_TIMEOUT,
                max_binary_size=dify_config.HTTP_REQUEST_NODE_MAX_BINARY_SIZE,
                max_text_size=dify_config.HTTP_REQUEST_NODE_MAX_TEXT_SIZE,
                ssl_verify=dify_config.HTTP_REQUEST_NODE_SSL_VERIFY,
                ssrf_default_max_retries=dify_config.SSRF_DEFAULT_MAX_RETRIES,
            )
        default_config = node_class.get_default_config(filters=resolved_filters or None)
        if not default_config:
            return {}

        return default_config

    def run_draft_workflow_node(
        self,
        app_model: App,
        draft_workflow: Workflow,
        node_id: str,
        user_inputs: Mapping[str, Any],
        account: Account,
        query: str = "",
        files: Sequence[File] | None = None,
        *,
        knowledge_retrieval: "KnowledgeRetriever",
        reject_unread_inputs: bool = False,
    ) -> WorkflowNodeExecutionModel:
        """Run a node of the app's draft workflow with the supplied debug inputs.

        ``reject_unread_inputs`` raises ``ValueError`` for inputs the node does not read, instead of
        dropping them and using the values the last draft run saved.

        Return its recorded execution. Save Secret outputs from the runtime result so
        the draft retains their type and value while execution outputs stay masked.
        """
        from services.workflow_test_execution import require_workflow_test_credentials

        require_workflow_test_credentials(
            app=app_model,
            user=account,
            workflow=draft_workflow,
            node_id=node_id,
        )
        files = files or []
        node_config = draft_workflow.get_node_config_by_id(node_id)
        node_type = Workflow.get_node_type_from_node_config(node_config)
        node_data = node_config["data"]
        is_external_preview = is_external_node(node_data if isinstance(node_data, Mapping) else node_data.model_dump())
        is_agent_preview = is_dify_agent_node_data(node_data) or is_external_preview
        if is_agent_preview and (
            draft_workflow.tenant_id != app_model.tenant_id or draft_workflow.app_id != app_model.id
        ):
            raise ValueError("Workflow does not belong to the application")

        with Session(bind=db.engine, expire_on_commit=False) as session, session.begin():
            draft_var_srv = WorkflowDraftVariableService(session)
            draft_var_srv.prefill_conversation_variable_default_values(draft_workflow, user_id=account.id)

        if is_start_node_type(node_type):
            with Session(bind=db.engine) as session, session.begin():
                draft_var_srv = WorkflowDraftVariableService(session)
                conversation_id = draft_var_srv.get_or_create_conversation(
                    account_id=account.id,
                    app=app_model,
                    workflow=draft_workflow,
                )
                if node_type == BuiltinNodeTypes.START:
                    start_data = StartNodeData.model_validate(node_data, from_attributes=True)
                    user_inputs = _rebuild_file_for_user_inputs_in_start_node(
                        tenant_id=draft_workflow.tenant_id, start_node_data=start_data, user_inputs=user_inputs
                    )
                # init variable pool
                variable_pool = _setup_variable_pool(
                    query=query,
                    files=files or [],
                    user_id=account.id,
                    user_inputs=user_inputs,
                    workflow=draft_workflow,
                    node_id=node_id,
                    # NOTE(QuantumGhost): We rely on `DraftVarLoader` to load conversation variables.
                    conversation_variables=[],
                    node_type=node_type,
                    conversation_id=conversation_id,
                )

        else:
            variable_pool = VariablePool()
            add_variables_to_pool(
                variable_pool,
                build_bootstrap_variables(
                    # Any node reading sys.query gets the caller's query, whatever its input key.
                    system_variables=build_system_variables(query=query or None),
                    environment_variables=draft_workflow.environment_variables,
                ),
            )

        variable_loader = DraftVarLoader(
            engine=db.engine,
            app_id=app_model.id,
            tenant_id=app_model.tenant_id,
            user_id=account.id,
        )

        enclosing_node_type_and_id = draft_workflow.get_enclosing_node_type_and_id(node_config)
        if enclosing_node_type_and_id:
            _, enclosing_node_id = enclosing_node_type_and_id
        else:
            enclosing_node_id = None

        run = WorkflowEntry.single_step_run(
            knowledge_retrieval=knowledge_retrieval,
            execution_driver=WorkflowRunAgg.run,
            workflow=draft_workflow,
            node_id=node_id,
            user_inputs=user_inputs,
            user_id=account.id,
            variable_pool=variable_pool,
            variable_loader=variable_loader,
            reject_unread_inputs=reject_unread_inputs,
        )

        draft_variable_sessions = sessionmaker(bind=db.engine, expire_on_commit=False)
        file_creator = build_file_service(session_factory=draft_variable_sessions)
        repository = WorkflowRepositoryFactory.create_workflow_node_execution_repository(
            session_factory=db.engine,
            tenant_id=app_model.tenant_id,
            user=account,
            app_id=app_model.id,
            triggered_from=WorkflowNodeExecutionTriggeredFrom.SINGLE_STEP,
            files=file_creator,
        )
        node, node_events = run
        if is_agent_preview:
            # Standalone previews have no WorkflowRun. The general debug bootstrap
            # inserts a synthetic run ID; do not use it as this caller's owner.
            variable_pool.remove(system_variable_selector(SystemVariableKey.WORKFLOW_EXECUTION_ID))

        started_event: NodeRunStartedEvent | None = None
        started_execution: WorkflowNodeExecution | None = None

        def persist_node_start() -> Generator[NodeEvent | ContainerAwaitRequest]:
            nonlocal started_event, started_execution
            for event in node_events:
                if isinstance(event, NodeRunStartedEvent) and event.node_id == node_id:
                    started_event = event
                    # Agent workspace allocation requires this caller row before the node body runs.
                    started_execution = WorkflowNodeExecution(
                        id=event.id,
                        node_execution_id=event.id,
                        workflow_id=draft_workflow.id,
                        index=1,
                        predecessor_node_id=event.predecessor_node_id,
                        node_id=event.node_id,
                        node_type=event.node_type,
                        title=event.node_title,
                        process_data=event.node_run_result.process_data or None,
                        metadata=event.node_run_result.metadata,
                        created_at=event.start_at,
                    )
                    repository.save_synchronously(started_execution)
                yield event

        start_at = time.perf_counter()
        try:
            node_execution = self._handle_single_step_result(
                invoke_node_fn=lambda: (node, persist_node_start()),
                start_at=start_at,
                node_id=node_id,
            )
        except BaseException:
            if is_agent_preview and started_execution is not None:
                started_execution.status = WorkflowNodeExecutionStatus.FAILED
                started_execution.error = "Agent preview execution interrupted"
                started_execution.elapsed_time = time.perf_counter() - start_at
                started_execution.finished_at = naive_utc_now()
                try:
                    repository.save_synchronously(started_execution)
                    # Keep the terminal append for LogStore and other async repositories.
                    repository.save(started_execution)
                except Exception as persistence_error:
                    logging.getLogger(__name__).warning(
                        "Agent preview terminal persistence failed (%s)", type(persistence_error).__name__
                    )
            raise
        finally:
            if is_agent_preview and started_event is not None:
                # Single-step previews bypass the Workflow Run retirement layer and
                # cannot pause, so the sandbox is retired as soon as the node ends.
                retire_standalone_node_execution_workspaces(
                    tenant_id=app_model.tenant_id,
                    app_id=app_model.id,
                    node_execution_id=started_event.id,
                )

        node_execution.workflow_id = draft_workflow.id
        if started_event is not None:
            node_execution.id = (
                started_execution.id if is_external_preview and started_execution is not None else started_event.id
            )
            node_execution.node_execution_id = started_event.id
            node_execution.created_at = started_event.start_at
            node_execution.predecessor_node_id = started_event.predecessor_node_id
        repository.save_synchronously(node_execution)
        # LogStore needs its terminal append in addition to the synchronous SQL caller row.
        if not (is_external_preview and node_execution.status == WorkflowNodeExecutionStatus.PAUSED):
            repository.save(node_execution)

        workflow_node_execution = self._node_execution_service_repo.get_execution_by_id(node_execution.id)
        if workflow_node_execution is None:
            raise ValueError(f"WorkflowNodeExecution with id {node_execution.id} not found after saving")

        if is_external_preview and node_execution.status == WorkflowNodeExecutionStatus.PAUSED:
            return workflow_node_execution

        with sessionmaker(db.engine).begin() as session:
            outputs = workflow_node_execution.load_full_outputs(session, storage)

        draft_outputs = dict(outputs or {})
        for name, value in (node_execution.outputs or {}).items():
            if isinstance(value, SecretSegment):
                draft_outputs[name] = value

        with draft_variable_sessions.begin() as session:
            draft_var_saver = DraftVariableSaver(
                session=session,
                tenant_id=app_model.tenant_id,
                app_id=app_model.id,
                node_id=workflow_node_execution.node_id,
                node_type=workflow_node_execution.node_type,
                enclosing_node_id=enclosing_node_id,
                node_execution_id=node_execution.id,
                user=account,
                files=file_creator,
            )
            draft_var_saver.save(process_data=node_execution.process_data, outputs=draft_outputs)

        enqueue_draft_node_execution_trace(
            execution=workflow_node_execution,
            outputs=outputs,
            workflow_execution_id=None,
            user_id=account.id,
        )

        return workflow_node_execution

    def get_human_input_form_preview(
        self,
        *,
        app_model: App,
        account: Account,
        node_id: str,
        inputs: Mapping[str, Any] | None = None,
        session: Session,
    ) -> Mapping[str, Any]:
        """
        Build a human input form preview for a draft workflow.

        Args:
            app_model: Target application model.
            account: Current account.
            node_id: Human input node ID.
            inputs: Values used to fill missing upstream variables referenced in form_content.
        """
        draft_workflow = self.get_draft_workflow(app_model=app_model, session=session)
        if not draft_workflow:
            raise ValueError("Workflow not initialized")

        node_config = draft_workflow.get_node_config_by_id(node_id)
        node_type = Workflow.get_node_type_from_node_config(node_config)
        if node_type != BuiltinNodeTypes.HUMAN_INPUT:
            raise ValueError("Node type must be human-input.")

        # inputs: values used to fill missing upstream variables referenced in form_content.
        variable_pool = self._build_human_input_variable_pool(
            app_model=app_model,
            workflow=draft_workflow,
            node_config=node_config,
            manual_inputs=inputs or {},
            user_id=account.id,
        )
        node = self._build_human_input_node_for_debugging(
            workflow=draft_workflow,
            account=account,
            node_config=node_config,
            variable_pool=variable_pool,
        )

        rendered_content = node.render_form_content_before_submission()
        resolved_default_values = node.resolve_default_values()
        node_data = node.node_data
        human_input_required = HumanInputRequired(
            form_id=node_id,
            form_content=rendered_content,
            inputs=node_data.inputs,
            actions=node_data.user_actions,
            node_id=node_id,
            node_title=node.title,
            resolved_default_values=resolved_default_values,
        )
        return human_input_required.model_dump(mode="json")

    def submit_human_input_form_preview(
        self,
        *,
        app_model: App,
        account: Account,
        node_id: str,
        form_inputs: Mapping[str, Any],
        inputs: Mapping[str, Any] | None = None,
        action: str,
        session: Session,
    ) -> Mapping[str, Any]:
        """
        Submit a human input form preview for a draft workflow.

        Args:
            app_model: Target application model.
            account: Current account.
            node_id: Human input node ID.
            form_inputs: Values the user provides for the form's own fields.
            inputs: Values used to fill missing upstream variables referenced in form_content.
            action: Selected action ID.
        """
        draft_workflow = self.get_draft_workflow(app_model=app_model, session=session)
        if not draft_workflow:
            raise ValueError("Workflow not initialized")

        node_config = draft_workflow.get_node_config_by_id(node_id)
        node_type = Workflow.get_node_type_from_node_config(node_config)
        if node_type != BuiltinNodeTypes.HUMAN_INPUT:
            raise ValueError("Node type must be human-input.")

        # inputs: values used to fill missing upstream variables referenced in form_content.
        # form_inputs: values the user provides for the form's own fields.
        variable_pool = self._build_human_input_variable_pool(
            app_model=app_model,
            workflow=draft_workflow,
            node_config=node_config,
            manual_inputs=inputs or {},
            user_id=account.id,
        )
        node = self._build_human_input_node_for_debugging(
            workflow=draft_workflow,
            account=account,
            node_config=node_config,
            variable_pool=variable_pool,
        )
        node_data = node.node_data

        human_input_service = HumanInputService(session_factory=sessionmaker(db.engine))
        normalized_form_inputs = human_input_service.validate_and_normalize_submission(
            tenant_id=app_model.tenant_id,
            form_definition=node_data,
            selected_action_id=action,
            form_data=form_inputs,
        )

        rendered_content = node.render_form_content_before_submission()
        selected_action = next(
            (user_action for user_action in node_data.user_actions if user_action.id == action),
            None,
        )
        outputs: dict[str, Any] = dict(normalized_form_inputs)
        outputs["__action_id"] = action
        outputs["__action_value"] = selected_action.title if selected_action else ""
        outputs["__rendered_content"] = node.render_form_content_with_outputs(
            rendered_content,
            outputs,
            node_data.outputs_field_names(),
            node_data.inputs,
        )

        enclosing_node_type_and_id = draft_workflow.get_enclosing_node_type_and_id(node_config)
        enclosing_node_id = enclosing_node_type_and_id[1] if enclosing_node_type_and_id else None
        draft_variable_sessions = sessionmaker(bind=db.engine, expire_on_commit=False)
        file_creator = build_file_service(session_factory=draft_variable_sessions)
        with draft_variable_sessions.begin() as session:
            draft_var_saver = DraftVariableSaver(
                session=session,
                tenant_id=app_model.tenant_id,
                app_id=app_model.id,
                node_id=node_id,
                node_type=BuiltinNodeTypes.HUMAN_INPUT,
                node_execution_id=str(uuid.uuid4()),
                user=account,
                files=file_creator,
                enclosing_node_id=enclosing_node_id,
            )
            draft_var_saver.save(outputs=outputs, process_data={})

        return outputs

    def test_human_input_delivery(
        self,
        *,
        app_model: App,
        account: Account,
        node_id: str,
        delivery_method_id: str,
        inputs: Mapping[str, Any] | None = None,
        session: Session,
    ) -> None:
        draft_workflow = self.get_draft_workflow(app_model=app_model, session=session)
        if not draft_workflow:
            raise ValueError("Workflow not initialized")

        node_config = draft_workflow.get_node_config_by_id(node_id)
        node_type = Workflow.get_node_type_from_node_config(node_config)
        if node_type != BuiltinNodeTypes.HUMAN_INPUT:
            raise ValueError("Node type must be human-input.")

        node_data = HumanInputNodeData.model_validate(
            adapt_human_input_node_data_for_graph(node_config["data"]),
            from_attributes=True,
        )
        delivery_method = self._resolve_human_input_delivery_method(
            node_data=node_data,
            delivery_method_id=delivery_method_id,
        )
        if delivery_method is None:
            raise ValueError("Delivery method not found.")
        delivery_method = apply_dify_debug_email_recipient(
            delivery_method,
            enabled=True,
            actor_id=account.id,
        )

        variable_pool = self._build_human_input_variable_pool(
            app_model=app_model,
            workflow=draft_workflow,
            node_config=node_config,
            manual_inputs=inputs or {},
            user_id=account.id,
        )
        node = self._build_human_input_node_for_debugging(
            workflow=draft_workflow,
            account=account,
            node_config=node_config,
            variable_pool=variable_pool,
        )
        rendered_content = node.render_form_content_before_submission()
        resolved_default_values = node.resolve_default_values()
        form_id, recipients = self._create_human_input_delivery_test_form(
            app_model=app_model,
            node_id=node_id,
            node_data=node_data,
            delivery_method=delivery_method,
            rendered_content=rendered_content,
            resolved_default_values=resolved_default_values,
        )
        test_service = HumanInputDeliveryTestService()
        context = DeliveryTestContext(
            tenant_id=app_model.tenant_id,
            app_id=app_model.id,
            node_id=node_id,
            node_title=node_data.title,
            rendered_content=rendered_content,
            template_vars={"form_id": form_id},
            recipients=recipients,
            variable_pool=variable_pool,
        )
        try:
            test_service.send_test(context=context, method=delivery_method)
        except DeliveryTestUnsupportedError as exc:
            raise ValueError("Delivery method does not support test send.") from exc
        except DeliveryTestError as exc:
            raise ValueError(str(exc)) from exc

    @staticmethod
    def _resolve_human_input_delivery_method(
        *,
        node_data: HumanInputNodeData,
        delivery_method_id: str,
    ) -> DeliveryChannelConfig | None:
        for method in parse_human_input_delivery_methods(node_data):
            if str(method.id) == delivery_method_id:
                return method
        return None

    def _create_human_input_delivery_test_form(
        self,
        *,
        app_model: App,
        node_id: str,
        node_data: HumanInputNodeData,
        delivery_method: DeliveryChannelConfig,
        rendered_content: str,
        resolved_default_values: Mapping[str, Any],
    ) -> tuple[str, list[DeliveryTestEmailRecipient]]:
        repo = HumanInputFormRepositoryImpl(tenant_id=app_model.tenant_id, app_id=app_model.id)
        params = FormCreateParams(
            workflow_execution_id=None,
            node_id=node_id,
            form_config=node_data,
            rendered_content=rendered_content,
            delivery_methods=[delivery_method],
            display_in_ui=False,
            resolved_default_values=resolved_default_values,
            form_kind=HumanInputFormKind.DELIVERY_TEST,
        )
        form_entity = repo.create_form(params)
        return form_entity.id, self._load_email_recipients(form_entity.id)

    @staticmethod
    def _load_email_recipients(form_id: str) -> list[DeliveryTestEmailRecipient]:
        logger = logging.getLogger(__name__)

        with Session(bind=db.engine) as session:
            recipients = session.scalars(
                select(HumanInputFormRecipient).where(HumanInputFormRecipient.form_id == form_id)
            ).all()
        recipients_data: list[DeliveryTestEmailRecipient] = []
        for recipient in recipients:
            if recipient.recipient_type not in {RecipientType.EMAIL_MEMBER, RecipientType.EMAIL_EXTERNAL}:
                continue
            if not recipient.access_token:
                continue
            try:
                payload = json.loads(recipient.recipient_payload)
            except (json.JSONDecodeError, ValueError):
                logger.exception("Failed to parse human input recipient payload for delivery test.")
                continue
            email = payload.get("email")
            if email:
                recipients_data.append(DeliveryTestEmailRecipient(email=email, form_token=recipient.access_token))
        return recipients_data

    def _build_human_input_node_for_debugging(
        self,
        *,
        workflow: Workflow,
        account: Account,
        node_config: NodeConfigDict,
        variable_pool: VariablePool,
    ) -> _DebugHumanInputNode:
        _ = workflow, account
        node_data = HumanInputNodeData.model_validate(adapt_human_input_node_data_for_graph(node_config["data"]))
        return HumanInputNode(
            node_id=node_config["id"],
            title=node_data.title,
            node_data=node_data,
            variable_pool=variable_pool,
        )

    def _build_human_input_variable_pool(
        self,
        *,
        app_model: App,
        workflow: Workflow,
        node_config: NodeConfigDict,
        manual_inputs: Mapping[str, Any],
        user_id: str,
    ) -> VariablePool:
        with Session(bind=db.engine, expire_on_commit=False) as session, session.begin():
            draft_var_srv = WorkflowDraftVariableService(session)
            draft_var_srv.prefill_conversation_variable_default_values(workflow, user_id=user_id)

        variable_pool = VariablePool()
        add_variables_to_pool(
            variable_pool,
            build_bootstrap_variables(
                system_variables=default_system_variables(),
                environment_variables=workflow.environment_variables,
            ),
        )

        variable_loader = DraftVarLoader(
            engine=db.engine,
            app_id=app_model.id,
            tenant_id=app_model.tenant_id,
            user_id=user_id,
        )
        human_input_node_data = HumanInputNodeData.model_validate(
            adapt_human_input_node_data_for_graph(node_config["data"])
        )
        variable_mapping = get_human_input_form_variable_mapping(node_config["id"], human_input_node_data)
        normalized_user_inputs: dict[str, Any] = dict(manual_inputs)

        load_into_variable_pool(
            variable_loader=variable_loader,
            variable_pool=variable_pool,
            variable_mapping=variable_mapping,
            user_inputs=normalized_user_inputs,
        )
        WorkflowEntry.mapping_user_inputs_to_variable_pool(
            variable_mapping=variable_mapping,
            user_inputs=normalized_user_inputs,
            variable_pool=variable_pool,
            tenant_id=app_model.tenant_id,
        )

        return variable_pool

    def run_free_workflow_node(
        self,
        node_data: dict[str, Any],
        tenant_id: str,
        user_id: str,
        node_id: str,
        user_inputs: dict[str, Any],
        *,
        knowledge_retrieval: "KnowledgeRetriever",
    ) -> WorkflowNodeExecution:
        """
        Run free workflow node
        """
        # run free workflow node
        start_at = time.perf_counter()

        node_execution = self._handle_single_step_result(
            invoke_node_fn=lambda: WorkflowEntry.run_free_node(
                node_id=node_id,
                node_data=node_data,
                tenant_id=tenant_id,
                user_id=user_id,
                user_inputs=user_inputs,
                knowledge_retrieval=knowledge_retrieval,
            ),
            start_at=start_at,
            node_id=node_id,
        )

        return node_execution

    def _handle_single_step_result(
        self,
        invoke_node_fn: Callable[
            [],
            tuple[Node, Generator[NodeEvent | ContainerAwaitRequest]],
        ],
        start_at: float,
        node_id: str,
    ) -> WorkflowNodeExecution:
        """
        Handle single step execution and return WorkflowNodeExecution.

        Args:
            invoke_node_fn: Function to invoke node execution
            start_at: Execution start time
            node_id: ID of the node being executed

        Returns:
            WorkflowNodeExecution: The execution result
        """
        node, node_run_result, run_succeeded, error = self._execute_node_safely(invoke_node_fn)

        # Create base node execution
        node_execution = WorkflowNodeExecution(
            id=str(uuid.uuid4()),
            workflow_id="",  # Single-step execution has no workflow ID
            index=1,
            node_id=node_id,
            node_type=node.node_type,
            title=node.title,
            elapsed_time=time.perf_counter() - start_at,
            created_at=naive_utc_now(),
            finished_at=naive_utc_now(),
        )
        # Populate execution result data
        self._populate_execution_result(node_execution, node_run_result, run_succeeded, error)

        return node_execution

    def _execute_node_safely(
        self,
        invoke_node_fn: Callable[
            [],
            tuple[Node, Generator[NodeEvent | ContainerAwaitRequest]],
        ],
    ) -> tuple[Node, NodeRunResult | None, bool, str | None]:
        """
        Execute a single node and apply its configured error strategy.

        Precondition: invoke_node_fn returns the node and its execution events.
        Postcondition: a BYOA wait projects its invocation and frame into a paused
        result. Other waits do not count as single-step results.
        """
        try:
            node, node_events = invoke_node_fn()
            outcome = next(
                (
                    event
                    for event in node_events
                    if isinstance(event, (NodeRunSucceededEvent, NodeRunFailedEvent))
                    or (
                        isinstance(event, NodeRunPauseRequestedEvent)
                        and isinstance(event.reason, ExternalWait)
                        and event.reason.wait_type == EXTERNAL_AGENT_WAIT_TYPE
                    )
                ),
                None,
            )
            if isinstance(outcome, NodeRunPauseRequestedEvent) and isinstance(outcome.reason, ExternalWait):
                node_run_result = NodeRunResult(
                    status=WorkflowNodeExecutionStatus.PAUSED,
                    outputs={},
                    process_data={"external_invocation_id": outcome.reason.wait_id},
                    metadata={
                        WorkflowNodeExecutionMetadataKey.AGENT_LOG: {
                            "invocation_id": outcome.reason.wait_id,
                            "external_wait": True,
                            "frame_id": outcome.reason.frame_id,
                        }
                    },
                )
            else:
                node_run_result = outcome.node_run_result if outcome is not None else None

            if not node_run_result:
                raise ValueError("Node execution failed - no result returned")

            # Apply error strategy if node failed
            if node_run_result.status == WorkflowNodeExecutionStatus.FAILED and node.error_strategy:
                node_run_result = self._apply_error_strategy(node, node_run_result)

            run_succeeded = node_run_result.status in (
                WorkflowNodeExecutionStatus.SUCCEEDED,
                WorkflowNodeExecutionStatus.EXCEPTION,
                WorkflowNodeExecutionStatus.PAUSED,
            )
            error = node_run_result.error if not run_succeeded else None
            return node, node_run_result, run_succeeded, error
        except WorkflowNodeRunFailedError as e:
            node = e.node
            run_succeeded = False
            node_run_result = None
            error = e.error
            return node, node_run_result, run_succeeded, error

    def _apply_error_strategy(self, node: Node, node_run_result: NodeRunResult) -> NodeRunResult:
        """Apply configured failure outputs, retaining Agent input diagnostics.

        Preconditions: node_run_result is the failed result of this node.
        Postconditions: explicit External nodes retain their frozen inputs and
        reported-usage metadata. Dify Agent input diagnostics survive a failure
        after request acceptance. No execution is retried.
        """
        # TODO(Novice): Maybe we should apply error strategy to node level?
        error_outputs = {
            "error_message": node_run_result.error,
            "error_type": node_run_result.error_type,
        }

        # Add default values if strategy is DEFAULT_VALUE
        if node.error_strategy is ErrorStrategy.DEFAULT_VALUE:
            error_outputs.update(node.default_value_dict)

        metadata = {WorkflowNodeExecutionMetadataKey.ERROR_STRATEGY: node.error_strategy}
        if is_external_node(node.node_data.model_dump()):
            metadata = {**node_run_result.metadata, **metadata}
        elif self._has_agent_input_text_truncations(node_run_result):
            metadata[WorkflowNodeExecutionMetadataKey.AGENT_LOG] = node_run_result.metadata[
                WorkflowNodeExecutionMetadataKey.AGENT_LOG
            ]
        return NodeRunResult(
            status=WorkflowNodeExecutionStatus.EXCEPTION,
            error=node_run_result.error,
            inputs=node_run_result.inputs,
            metadata=metadata,
            outputs=error_outputs,
        )

    def _populate_execution_result(
        self,
        node_execution: WorkflowNodeExecution,
        node_run_result: NodeRunResult | None,
        run_succeeded: bool,
        error: str | None,
    ) -> None:
        """Save completed preview data, including Agent Input after an accepted request fails.

        A missing result or a failure without input diagnostics keeps the usual
        error-only record. A result with diagnostics retains the Input it describes.
        """
        if node_run_result is not None:
            node_run_result = recover_agent_input_text_truncations(node_run_result)
        if node_run_result and (run_succeeded or self._has_agent_input_text_truncations(node_run_result)):
            node_execution.inputs = (
                WorkflowEntry.handle_special_values(node_run_result.inputs) if node_run_result.inputs else None
            )
            node_execution.process_data = (
                WorkflowEntry.handle_special_values(node_run_result.process_data)
                if node_run_result.process_data
                else None
            )
            node_execution.outputs = node_run_result.outputs
            node_execution.metadata = node_run_result.metadata

            # Set status and error based on result
            node_execution.status = node_run_result.status
            if node_run_result.status == WorkflowNodeExecutionStatus.PAUSED:
                node_execution.finished_at = None
            if node_run_result.status in {WorkflowNodeExecutionStatus.EXCEPTION, WorkflowNodeExecutionStatus.FAILED}:
                node_execution.error = error or node_run_result.error
        else:
            node_execution.status = WorkflowNodeExecutionStatus.FAILED
            node_execution.error = error

    @staticmethod
    def _has_agent_input_text_truncations(node_run_result: NodeRunResult) -> bool:
        """Return whether the node result contains diagnostics for an accepted Agent request."""
        agent_log = node_run_result.metadata.get(WorkflowNodeExecutionMetadataKey.AGENT_LOG)
        return isinstance(agent_log, Mapping) and bool(agent_log.get(WORKFLOW_AGENT_INPUT_TEXT_TRUNCATIONS_KEY))

    def convert_to_workflow(self, app_model: App, account: Account, args: dict[str, Any], *, session: Session) -> App:
        """
        Basic mode of chatbot app(expert mode) to workflow
        Completion App to Workflow App

        :param app_model: App instance
        :param account: Account instance
        :param args: dict
        :return:
        """
        # chatbot convert to workflow mode
        workflow_converter = WorkflowConverter()

        if app_model.mode not in {AppMode.CHAT, AppMode.COMPLETION}:
            raise ValueError(f"Current App mode: {app_model.mode} is not supported convert to workflow.")

        source_app_id = app_model.id
        tenant_id = app_model.tenant_id
        quota = AppQuotaService.resolve_quota(tenant_id)
        # convert to workflow
        new_app: App = workflow_converter.convert_to_workflow(
            app_model=app_model,
            account=account,
            name=args.get("name", "Default Name"),
            icon_type=args.get("icon_type", "emoji"),
            icon=args.get("icon", "🤖"),
            icon_background=args.get("icon_background", "#FFEAD5"),
            session=session,
            quota=quota,
        )
        AppQuotaService.invalidate_billing_cache(tenant_id)

        if SystemFeatureService.is_webapp_auth_enabled():
            # The converter committed and expired the App. Read its identity without
            # opening another database transaction before calling Enterprise.
            identity = inspect(new_app).identity
            assert identity is not None
            start_like_source(source_app_id, str(identity[0]))

        return new_app

    @staticmethod
    def _legacy_agent_workflow_tool_provider_ids(data: Mapping[str, Any]) -> set[str]:
        """Extract Workflow-as-Tool provider IDs embedded in legacy Workflow Agent v1 node parameters."""
        agent_parameters = data.get("agent_parameters")
        if not isinstance(agent_parameters, Mapping):
            return set()
        provider_ids: set[str] = set()
        for param_entry in agent_parameters.values():
            if isinstance(param_entry, Mapping):
                tools_value = param_entry.get("value")
                if isinstance(tools_value, Sequence) and not isinstance(tools_value, (str, bytes)):
                    for tool in tools_value:
                        if isinstance(tool, Mapping):
                            provider_type = tool.get("type") or tool.get("provider_type")
                            provider_id = tool.get("provider_id") or tool.get("provider_name")
                            if provider_type == "workflow" and isinstance(provider_id, str) and provider_id:
                                provider_ids.add(provider_id)
        return provider_ids

    @classmethod
    def _workflow_tool_node_bindings(cls, graph: Mapping[str, Any] | None) -> set[tuple[str, str]]:
        """Extract (node_id, provider_id) pairs for Workflow-as-Tool nodes and legacy Agent v1 tools in a graph."""
        if not isinstance(graph, Mapping):
            return set()
        nodes = graph.get("nodes")
        if not isinstance(nodes, Sequence) or isinstance(nodes, (str, bytes)):
            return set()
        bindings: set[tuple[str, str]] = set()
        for node in nodes:
            if isinstance(node, Mapping):
                node_id = node.get("id")
                data = node.get("data")
                if isinstance(node_id, str) and node_id and isinstance(data, Mapping):
                    node_type = data.get("type")
                    if node_type == BuiltinNodeTypes.TOOL and data.get("provider_type") == "workflow":
                        provider_id = data.get("provider_id")
                        if isinstance(provider_id, str) and provider_id:
                            bindings.add((node_id, provider_id))
                    elif node_type == BuiltinNodeTypes.AGENT:
                        bindings.update(
                            (node_id, provider_id) for provider_id in cls._legacy_agent_workflow_tool_provider_ids(data)
                        )
        return bindings

    @staticmethod
    def _inline_agent_workflow_tool_bindings(
        session: Session,
        *,
        tenant_id: str,
        inline_bindings: Sequence[WorkflowAgentNodeBinding],
    ) -> set[tuple[str, str]]:
        """Batch-load Workflow-as-Tool provider IDs from inline Agent v2 drafts or current snapshots.

        Preconditions: ``session`` is an open SQLAlchemy session and every binding in
        ``inline_bindings`` belongs to ``tenant_id``.
        Postconditions: returns ``(node_id, provider_id)`` pairs without mutating rows or sessions.
        """
        agent_ids = tuple(sorted({binding.agent_id for binding in inline_bindings if binding.agent_id}))
        snapshot_ids = tuple(
            sorted({binding.current_snapshot_id for binding in inline_bindings if binding.current_snapshot_id})
        )
        if not agent_ids and not snapshot_ids:
            return set()

        snapshots_by_id = (
            {
                snapshot.id: snapshot
                for snapshot in session.scalars(
                    select(AgentConfigSnapshot).where(
                        AgentConfigSnapshot.tenant_id == tenant_id,
                        AgentConfigSnapshot.id.in_(snapshot_ids),
                    )
                ).all()
            }
            if snapshot_ids
            else {}
        )
        drafts_by_agent_id = (
            {
                draft.agent_id: draft
                for draft in session.scalars(
                    select(AgentConfigDraft).where(
                        AgentConfigDraft.tenant_id == tenant_id,
                        AgentConfigDraft.agent_id.in_(agent_ids),
                        AgentConfigDraft.draft_type == AgentConfigDraftType.DRAFT,
                        AgentConfigDraft.account_id.is_(None),
                    )
                ).all()
            }
            if agent_ids
            else {}
        )

        bindings: set[tuple[str, str]] = set()
        for binding in inline_bindings:
            draft = drafts_by_agent_id.get(binding.agent_id) if binding.agent_id else None
            snapshot = snapshots_by_id.get(binding.current_snapshot_id) if binding.current_snapshot_id else None
            soul_payload: dict[str, Any] | None = None
            if draft is not None and draft.base_snapshot_id == binding.current_snapshot_id:
                soul_payload = draft.config_snapshot_dict
            elif snapshot is not None:
                soul_payload = snapshot.config_snapshot_dict
            elif draft is not None:
                soul_payload = draft.config_snapshot_dict
            if soul_payload is not None:
                soul = AgentSoulConfig.model_validate(soul_payload)
                for item in soul.tools.dify_tools:
                    provider_id = item.provider_id or item.provider
                    if item.provider_type.value == "workflow" and provider_id:
                        bindings.add((binding.node_id, provider_id))
        return bindings

    @staticmethod
    def _roster_agent_node_bindings(graph: Mapping[str, Any] | None) -> tuple[set[str], dict[str, str]]:
        """Extract all graph node IDs and fallback node_id -> roster agent_id mappings."""
        if not isinstance(graph, Mapping):
            return set(), {}
        nodes = graph.get("nodes")
        if not isinstance(nodes, Sequence) or isinstance(nodes, (str, bytes)):
            return set(), {}
        node_ids: set[str] = set()
        roster_bindings: dict[str, str] = {}
        for node in nodes:
            if not isinstance(node, Mapping):
                continue
            node_id = node.get("id")
            if not isinstance(node_id, str) or not node_id:
                continue
            node_ids.add(node_id)
            data = node.get("data")
            if not isinstance(data, Mapping) or data.get("type") != BuiltinNodeTypes.AGENT:
                continue
            binding = data.get("agent_binding")
            if not isinstance(binding, Mapping):
                continue
            if binding.get("binding_type") != WorkflowAgentBindingType.ROSTER_AGENT.value:
                continue
            agent_id = binding.get("agent_id")
            if isinstance(agent_id, str) and agent_id:
                roster_bindings[node_id] = agent_id
        return node_ids, roster_bindings

    @classmethod
    def get_draft_workflow_dependencies(
        cls,
        *,
        workflow: Workflow,
        session: Session,
    ) -> list[dict[str, str | None]]:
        """Return live availability status for all Workflow-as-Tool and Roster Agent dependencies in a draft."""
        graph = workflow.graph_dict
        workflow_tool_bindings = cls._workflow_tool_node_bindings(graph)
        graph_node_ids, fallback_roster_by_node = cls._roster_agent_node_bindings(graph)

        db_bindings = session.scalars(
            select(WorkflowAgentNodeBinding).where(
                WorkflowAgentNodeBinding.tenant_id == workflow.tenant_id,
                WorkflowAgentNodeBinding.workflow_id == workflow.id,
                WorkflowAgentNodeBinding.workflow_version == Workflow.VERSION_DRAFT,
            )
        ).all()
        db_bound_node_ids: set[str] = set()
        roster_agent_bindings: set[tuple[str, str]] = set()
        inline_agent_bindings: list[WorkflowAgentNodeBinding] = []
        for binding in db_bindings:
            if binding.node_id in graph_node_ids:
                db_bound_node_ids.add(binding.node_id)
                if binding.binding_type == WorkflowAgentBindingType.ROSTER_AGENT and binding.agent_id:
                    roster_agent_bindings.add((binding.node_id, binding.agent_id))
                elif binding.binding_type == WorkflowAgentBindingType.INLINE_AGENT and binding.agent_id:
                    inline_agent_bindings.append(binding)
        for node_id, agent_id in fallback_roster_by_node.items():
            if node_id not in db_bound_node_ids:
                roster_agent_bindings.add((node_id, agent_id))

        if inline_agent_bindings:
            workflow_tool_bindings |= cls._inline_agent_workflow_tool_bindings(
                session,
                tenant_id=workflow.tenant_id,
                inline_bindings=inline_agent_bindings,
            )

        tool_availability = load_workflow_tool_availability(
            session,
            tenant_id=workflow.tenant_id,
            provider_ids=tuple(provider_id for _, provider_id in workflow_tool_bindings),
        )
        agent_availability = load_roster_agent_availability(
            session,
            tenant_id=workflow.tenant_id,
            agent_ids=tuple(agent_id for _, agent_id in roster_agent_bindings),
        )

        items: list[dict[str, str | None]] = []
        for node_id, provider_id in sorted(workflow_tool_bindings):
            record = tool_availability.get(provider_id)
            status: DependencyAvailabilityStatus = (
                record.status if record is not None else DependencyAvailabilityStatus.MISSING
            )
            items.append(
                {
                    "node_id": node_id,
                    "dependency_type": "workflow_tool",
                    "dependency_id": provider_id,
                    "app_id": record.app_id if record is not None else None,
                    "name": record.name if record is not None else None,
                    "status": status,
                }
            )
        for node_id, agent_id in sorted(roster_agent_bindings):
            record = agent_availability.get(agent_id)
            status = record.status if record is not None else DependencyAvailabilityStatus.MISSING
            items.append(
                {
                    "node_id": node_id,
                    "dependency_type": "roster_agent",
                    "dependency_id": agent_id,
                    "app_id": record.app_id if record is not None else None,
                    "name": record.name if record is not None else None,
                    "status": status,
                }
            )
        items.sort(key=lambda item: (item["node_id"] or "", item["dependency_type"] or "", item["dependency_id"] or ""))
        return items

    def validate_graph_structure(self, graph: Mapping[str, Any]):
        """
        Validate workflow graph structure.

        This performs a lightweight validation on the graph, checking for structural
        inconsistencies such as the coexistence of start and trigger nodes.
        """
        node_configs = graph.get("nodes", [])
        node_configs = cast(list[dict[str, Any]], node_configs)

        # is empty graph
        if not node_configs:
            return

        node_types: set[NodeType] = set()
        for node in node_configs:
            node_type = node.get("data", {}).get("type")
            if node_type:
                node_types.add(node_type)

        # start node and trigger node cannot coexist
        if BuiltinNodeTypes.START in node_types:
            if any(is_trigger_node_type(nt) for nt in node_types):
                raise ValueError("Start node and trigger nodes cannot coexist in the same workflow")

        for node in node_configs:
            node_data = node.get("data", {})
            node_type = node_data.get("type")

            if node_type == BuiltinNodeTypes.HUMAN_INPUT:
                self._validate_human_input_node_data(node_data)

        if issues := check_tool_credentials(graph, complete=False):
            issue = issues[0]
            location = ".".join(str(part) for part in issue.path)
            raise ValueError(f"Node {issue.node_id} ({location}): {issue.message}")

    def validate_features_structure(self, app_model: App, features: dict[str, Any]):
        match app_model.mode:
            case AppMode.ADVANCED_CHAT:
                return AdvancedChatAppConfigManager.config_validate(
                    tenant_id=app_model.tenant_id, config=features, only_structure_validate=True
                )
            case AppMode.WORKFLOW:
                return WorkflowAppConfigManager.config_validate(
                    tenant_id=app_model.tenant_id, config=features, only_structure_validate=True
                )
            case _:
                raise ValueError(f"Invalid app mode: {app_model.mode}")

    def _validate_human_input_node_data(self, node_data: dict[str, Any]) -> None:
        """
        Validate HumanInput node data format.

        Args:
            node_data: The node data dictionary

        Raises:
            ValueError: If the node data format is invalid
        """
        from core.workflow.nodes.human_input.entities import HumanInputNodeData

        try:
            HumanInputNodeData.model_validate(adapt_human_input_node_data_for_graph(node_data))
        except Exception as e:
            raise ValueError(f"Invalid HumanInput node data: {str(e)}") from e

    update_workflow = staticmethod(update_workflow)
    delete_workflow = staticmethod(delete_workflow)


def _setup_variable_pool(
    query: str,
    files: Sequence[File],
    user_id: str,
    user_inputs: Mapping[str, Any],
    workflow: Workflow,
    node_id: str,
    node_type: NodeType,
    conversation_id: str,
    conversation_variables: list[VariableBase],
):
    # Only inject system variables for START node type.
    if is_start_node_type(node_type):
        system_variable_values: dict[str, Any] = {
            "user_id": user_id,
            "app_id": workflow.app_id,
            "timestamp": to_utc_timestamp(naive_utc_now()),
            "workflow_id": workflow.id,
            "files": files or [],
            "workflow_execution_id": str(uuid.uuid4()),
        }

        # Only add chatflow-specific variables for non-workflow types.
        if workflow.type != WorkflowType.WORKFLOW:
            system_variable_values.update(
                {
                    "query": query,
                    "conversation_id": conversation_id,
                    "dialogue_count": 1,
                }
            )

        system_variable = build_system_variables(system_variable_values)
    else:
        system_variable = default_system_variables()

    # init variable pool
    variable_pool = VariablePool()
    add_variables_to_pool(
        variable_pool,
        build_bootstrap_variables(
            system_variables=system_variable,
            environment_variables=workflow.environment_variables,
            conversation_variables=cast(list[Variable], conversation_variables),
        ),
    )
    if is_start_node_type(node_type):
        add_node_inputs_to_pool(variable_pool, node_id=node_id, inputs=user_inputs)

    return variable_pool


def _rebuild_file_for_user_inputs_in_start_node(
    tenant_id: str, start_node_data: StartNodeData, user_inputs: Mapping[str, Any]
) -> Mapping[str, Any]:
    inputs_copy = dict(user_inputs)

    for variable in start_node_data.variables:
        if variable.type not in (VariableEntityType.FILE, VariableEntityType.FILE_LIST):
            continue
        if variable.variable not in user_inputs:
            continue
        value = user_inputs[variable.variable]
        file = _rebuild_single_file(tenant_id=tenant_id, value=value, variable_entity_type=variable.type)
        inputs_copy[variable.variable] = file
    return inputs_copy


def _rebuild_single_file(tenant_id: str, value: Any, variable_entity_type: VariableEntityType) -> File | Sequence[File]:
    if variable_entity_type == VariableEntityType.FILE:
        if not isinstance(value, dict):
            raise ValueError(f"expected dict for file object, got {type(value)}")
        return build_from_mapping(mapping=value, tenant_id=tenant_id, access_controller=_file_access_controller)
    elif variable_entity_type == VariableEntityType.FILE_LIST:
        if not isinstance(value, list):
            raise ValueError(f"expected list for file list object, got {type(value)}")
        if len(value) == 0:
            return []
        if not isinstance(value[0], dict):
            raise ValueError(f"expected dict for first element in the file list, got {type(value)}")
        return build_from_mappings(mappings=value, tenant_id=tenant_id, access_controller=_file_access_controller)
    else:
        raise Exception("unreachable")
