import base64
import hashlib
import json
import logging
import time
import uuid
from collections.abc import Callable, Mapping
from contextlib import suppress
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlparse
from uuid import uuid4

import yaml  # type: ignore
from Crypto.Cipher import AES
from Crypto.Util.Padding import pad, unpad
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from core.file import remote_fetcher
from core.plugin.entities.plugin import PluginDependency
from core.rag.index_processor.constant.index_type import IndexTechniqueType
from core.workflow.llm_environment_variable import (
    LLMEnvironmentVariable,
    parse_llm_model_selector,
    resolve_llm_model_config,
    should_resolve_llm_model_selector,
)
from core.workflow.nodes.datasource.entities import DatasourceNodeData
from core.workflow.nodes.knowledge_index import KNOWLEDGE_INDEX_NODE_TYPE
from core.workflow.nodes.knowledge_retrieval.entities import KnowledgeRetrievalNodeData
from extensions.ext_redis import RedisClientWrapper, redis_client
from factories import variable_factory
from graphon.enums import BuiltinNodeTypes
from graphon.model_runtime.utils.encoders import jsonable_encoder
from graphon.nodes.llm.entities import LLMNodeData, ModelConfig
from graphon.nodes.parameter_extractor.entities import ParameterExtractorNodeData
from graphon.nodes.question_classifier.entities import QuestionClassifierNodeData
from graphon.nodes.tool.entities import ToolNodeData
from libs.url_utils import github_blob_to_raw_url
from libs.uuid_utils import uuid_value
from models import Account
from models.dataset import Dataset, Pipeline
from models.enums import DatasetRuntimeMode
from models.workflow import Workflow, WorkflowType
from repositories.knowledge.dataset_read_repository import get_or_create_dataset_collection_binding
from repositories.knowledge.dataset_repository import next_pipeline_dataset_name
from repositories.knowledge.pipeline_query_repository import (
    get_pipeline_dataset,
    lock_pipeline_for_write,
)
from repositories.workflow.upload_file_references import lock_new_workflow_upload_file_references
from services.dsl_content import DSL_MAX_SIZE, dsl_content_size
from services.dsl_version import check_version_compatibility
from services.entities.dsl_entities import CheckDependenciesResult, ImportMode, ImportStatus, PendingImportOwner
from services.entities.knowledge_entities.rag_pipeline_entities import (
    CURRENT_DSL_VERSION,
    IconInfo,
    KnowledgeConfiguration,
    RagPipelineImportInfo,
    default_pipeline_dataset_icon,
)
from services.errors.file import UploadFileReferenceNotFoundError
from services.plugin.dependencies_analysis import DependenciesAnalysisService
from services.rag_pipeline.pipeline_template.shared_dsl import ParameterTypes, remove_workflow_credentials

logger = logging.getLogger(__name__)

IMPORT_INFO_REDIS_KEY_PREFIX = "app_import_info:"
CHECK_DEPENDENCIES_REDIS_KEY_PREFIX = "app_check_dependencies:"
IMPORT_INFO_REDIS_EXPIRY = 10 * 60  # 10 minutes


class RagPipelinePendingData(PendingImportOwner):
    import_mode: str
    yaml_content: str
    pipeline_id: str | None
    dataset_id: str | None = None
    dataset_name: str | None = None
    icon_info: IconInfo | None = None


class CheckDependenciesPendingData(BaseModel):
    expires_at: int | None = None
    dependencies: list[PluginDependency]
    pipeline_id: str | None


class RagPipelineDslService:
    """Import, export, and inspect RAG pipeline DSL using the caller-owned session.

    Callers pass a plain ``Session`` (not wrapped in ``.begin()``) and are responsible for calling
    ``session.commit()`` on success or ``session.rollback()`` on failure.  Methods here only flush
    when generated IDs are needed mid-operation; they never commit or rollback.
    """

    def __init__(self, session: Session, *, redis: RedisClientWrapper | None = None):
        self._session = session
        self._redis = redis if redis is not None else redis_client

    def import_rag_pipeline(
        self,
        *,
        account: Account,
        import_mode: str,
        yaml_content: str | None = None,
        yaml_url: str | None = None,
        pipeline_id: str | None = None,
        expected_dataset_id: str | None = None,
        confirmation_id: str | None = None,
        dataset_name: str | None = None,
        icon_info: IconInfo | None = None,
    ) -> RagPipelineImportInfo:
        """Import an app from YAML content or URL."""
        import_id = confirmation_id or str(uuid.uuid4())

        # Validate import mode
        try:
            mode = ImportMode(import_mode)
        except ValueError as caught_error:
            raise ValueError(f"Invalid import_mode: {import_mode}") from caught_error

        # Get YAML content
        content: str = ""
        if mode == ImportMode.YAML_URL:
            if not yaml_url:
                return RagPipelineImportInfo(
                    id=import_id,
                    status=ImportStatus.FAILED,
                    error="yaml_url is required when import_mode is yaml-url",
                )
            try:
                parsed_url = urlparse(yaml_url)
                if parsed_url.path.endswith((".yml", ".yaml")):
                    yaml_url = github_blob_to_raw_url(yaml_url)
                response = remote_fetcher.make_request("GET", yaml_url.strip(), follow_redirects=True, timeout=(10, 10))
                response.raise_for_status()
                raw_content = response.content

                if dsl_content_size(raw_content) > DSL_MAX_SIZE:
                    return RagPipelineImportInfo(
                        id=import_id,
                        status=ImportStatus.FAILED,
                        error="File size exceeds the limit of 10MB",
                    )

                content = raw_content.decode("utf-8")
                if not content:
                    return RagPipelineImportInfo(
                        id=import_id,
                        status=ImportStatus.FAILED,
                        error="Empty content from url",
                    )
            except Exception as e:
                return RagPipelineImportInfo(
                    id=import_id,
                    status=ImportStatus.FAILED,
                    error=f"Error fetching YAML from URL: {str(e)}",
                )
        elif mode == ImportMode.YAML_CONTENT:
            if not yaml_content:
                return RagPipelineImportInfo(
                    id=import_id,
                    status=ImportStatus.FAILED,
                    error="yaml_content is required when import_mode is yaml-content",
                )
            content = yaml_content
            if dsl_content_size(content) > DSL_MAX_SIZE:
                return RagPipelineImportInfo(
                    id=import_id,
                    status=ImportStatus.FAILED,
                    error="File size exceeds the limit of 10MB",
                )

        # Process YAML content
        try:
            # Parse YAML to validate format
            data = yaml.safe_load(content)
            if not isinstance(data, dict):
                return RagPipelineImportInfo(
                    id=import_id,
                    status=ImportStatus.FAILED,
                    error="Invalid YAML format: content must be a mapping",
                )

            # Validate and fix DSL version
            if not data.get("version"):
                data["version"] = "0.1.0"
            if not data.get("kind") or data.get("kind") != "rag_pipeline":
                data["kind"] = "rag_pipeline"

            imported_version = data.get("version", "0.1.0")
            # check if imported_version is a float-like string
            if not isinstance(imported_version, str):
                raise ValueError(f"Invalid version type, expected str, got {type(imported_version)}")
            status = check_version_compatibility(imported_version, CURRENT_DSL_VERSION)

            if status == ImportStatus.FAILED:
                return RagPipelineImportInfo(id=import_id, status=status, error="Invalid DSL version")

            # Extract app data
            pipeline_data = data.get("rag_pipeline")
            if not pipeline_data:
                return RagPipelineImportInfo(
                    id=import_id,
                    status=ImportStatus.FAILED,
                    error="Missing rag_pipeline data in YAML content",
                )

            # If app_id is provided, check if it exists
            pipeline = None
            dataset = None
            if pipeline_id:
                stmt = select(Pipeline).where(
                    Pipeline.id == pipeline_id,
                    Pipeline.tenant_id == account.current_tenant_id,
                )
                pipeline = self._session.scalar(stmt)

                if not pipeline:
                    return RagPipelineImportInfo(
                        id=import_id,
                        status=ImportStatus.FAILED,
                        error="Pipeline not found",
                    )

            # If major version mismatch, store import info in Redis
            if status == ImportStatus.PENDING and confirmation_id is None:
                tenant_id = account.current_tenant_id
                if tenant_id is None:
                    raise ValueError("Current tenant is not set")
                pending_data = RagPipelinePendingData(
                    tenant_id=tenant_id,
                    account_id=account.id,
                    import_mode=import_mode,
                    yaml_content=content,
                    pipeline_id=pipeline_id,
                    dataset_id=expected_dataset_id,
                    dataset_name=dataset_name,
                    icon_info=icon_info,
                )
                self._redis.setex(
                    f"{IMPORT_INFO_REDIS_KEY_PREFIX}{import_id}",
                    IMPORT_INFO_REDIS_EXPIRY,
                    pending_data.model_dump_json(),
                )

                return RagPipelineImportInfo(
                    id=import_id,
                    status=status,
                    pipeline_id=pipeline_id,
                    imported_dsl_version=imported_version,
                )

            # Extract dependencies
            dependencies = data.get("dependencies", [])
            check_dependencies_pending_data = None
            if dependencies:
                check_dependencies_pending_data = [PluginDependency.model_validate(d) for d in dependencies]

            # Reserve a new dataset's name before the workflow takes any file or draft locks.
            new_dataset_name = None
            new_dataset_icon: dict[str, Any] = {}
            icon_upload_id = None
            if pipeline is not None and expected_dataset_id is None:
                dataset = get_pipeline_dataset(pipeline, session=self._session)
                if dataset is not None:
                    expected_dataset_id = dataset.id
            if expected_dataset_id is None:
                tenant_id = account.current_tenant_id
                if tenant_id is None:
                    raise ValueError("Current tenant is not set")
                new_dataset_name = next_pipeline_dataset_name(
                    self._session, tenant_id, dataset_name or pipeline_data.get("name") or "Untitled"
                )

                new_dataset_icon = (
                    icon_info.model_dump()
                    if icon_info is not None
                    else {key: pipeline_data.get(key) for key in ("icon_type", "icon", "icon_background", "icon_url")}
                )
                if new_dataset_icon.get("icon_type") == "image":
                    raw_id = new_dataset_icon.get("icon")
                    if isinstance(raw_id, str) and raw_id:
                        # Portable templates may label an embedded cover with a catalog-specific ID.
                        with suppress(ValueError):
                            icon_upload_id = uuid_value(raw_id)

            # Create or update pipeline
            pipeline, locked_files = self._create_or_update_pipeline(
                pipeline=pipeline,
                data=data,
                account=account,
                expected_dataset_id=expected_dataset_id,
                icon_upload_id=icon_upload_id,
            )
            if pipeline_id:
                dataset = (
                    self._session.get_one(Dataset, expected_dataset_id, populate_existing=True)
                    if expected_dataset_id
                    else get_pipeline_dataset(pipeline, session=self._session)
                )
            nodes = data["workflow"].get("graph", {}).get("nodes", [])
            configurations = [
                KnowledgeConfiguration.model_validate(node["data"])
                for node in nodes
                if node.get("data", {}).get("type") == KNOWLEDGE_INDEX_NODE_TYPE
            ]
            if not configurations:
                raise ValueError("DSL is not valid, please check the Knowledge Index node.")
            dataset_created = dataset is None
            if dataset is not None and pipeline.is_published:
                # Import replaces a draft. Publication validates model changes and queues any required reindex.
                if any(dataset.chunk_structure != config.chunk_structure for config in configurations):
                    raise ValueError("Chunk structure is not compatible with the published pipeline")
            else:
                for knowledge_configuration in configurations:
                    if not dataset:
                        assert new_dataset_name is not None
                        dataset = Dataset(
                            tenant_id=pipeline.tenant_id,
                            name=new_dataset_name,
                            description=pipeline.description,
                            icon_info=self._dataset_icon(
                                new_dataset_icon, icon_upload_id, locked_files, selected=icon_info is not None
                            ),
                            indexing_technique=IndexTechniqueType(knowledge_configuration.indexing_technique),
                            created_by=account.id,
                            maintainer=account.id,
                            retrieval_model=knowledge_configuration.retrieval_model.model_dump(),
                            runtime_mode=DatasetRuntimeMode.RAG_PIPELINE,
                            chunk_structure=knowledge_configuration.chunk_structure,
                        )
                    if knowledge_configuration.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
                        binding = get_or_create_dataset_collection_binding(
                            self._session,
                            provider_name=knowledge_configuration.embedding_model_provider,
                            model_name=knowledge_configuration.embedding_model,
                        )
                        dataset.collection_binding_id = binding.id
                        dataset.embedding_model = knowledge_configuration.embedding_model
                        dataset.embedding_model_provider = knowledge_configuration.embedding_model_provider
                    elif knowledge_configuration.indexing_technique == IndexTechniqueType.ECONOMY:
                        dataset.keyword_number = knowledge_configuration.keyword_number
                    # Update summary_index_setting if provided
                    if knowledge_configuration.summary_index_setting is not None:
                        dataset.summary_index_setting = knowledge_configuration.summary_index_setting
                    dataset.pipeline_id = pipeline.id
                    self._session.add(dataset)
                    self._session.flush()
            assert dataset is not None
            pipeline.dsl_dependency_check = (
                CheckDependenciesPendingData(
                    pipeline_id=pipeline.id,
                    dependencies=check_dependencies_pending_data,
                    expires_at=int(time.time()) + IMPORT_INFO_REDIS_EXPIRY,
                ).model_dump(mode="json")
                if check_dependencies_pending_data
                else {}
            )

            return RagPipelineImportInfo(
                id=import_id,
                status=ImportStatus.COMPLETED if confirmation_id else status,
                pipeline_id=pipeline.id,
                dataset_id=dataset.id,
                dataset_created=dataset_created,
                private_template=icon_info is not None,
                imported_dsl_version=imported_version,
            )

        except yaml.YAMLError as e:
            return RagPipelineImportInfo(
                id=import_id,
                status=ImportStatus.FAILED,
                error=f"Invalid YAML format: {str(e)}",
            )

        except SQLAlchemyError:
            logger.exception("Failed to persist pipeline import")
            return RagPipelineImportInfo(
                id=import_id, status=ImportStatus.FAILED, error="Failed to persist pipeline import"
            )
        except Exception as e:
            logger.exception("Failed to import app")
            return RagPipelineImportInfo(
                id=import_id,
                status=ImportStatus.FAILED,
                error=str(e),
            )

    @staticmethod
    def _dataset_icon(
        icon: dict[str, Any], upload_id: str | None, locked: set[str], *, selected: bool
    ) -> dict[str, Any]:
        if icon.get("icon_type") != "image":
            return icon
        if upload_id and upload_id in locked:
            return {**icon, "icon": upload_id}
        url = icon.get("icon_url")
        if isinstance(url, str) and url.startswith("data:image/"):
            return {**icon, "icon": ""}
        if selected:
            raise UploadFileReferenceNotFoundError([str(icon.get("icon") or "")])
        # DSL files can outlive the source installation's upload.
        return default_pipeline_dataset_icon().model_dump()

    def confirm_import(
        self, *, import_id: str, account: Account, authorize_target: Callable[[str | None, bool], str | None]
    ) -> RagPipelineImportInfo:
        """
        Confirm an import that requires confirmation
        """
        redis_key = f"{IMPORT_INFO_REDIS_KEY_PREFIX}{import_id}"
        pending_data = self._redis.get(redis_key)

        if not pending_data:
            return RagPipelineImportInfo(
                id=import_id,
                status=ImportStatus.FAILED,
                error="Import information expired or does not exist",
            )

        try:
            if not isinstance(pending_data, str | bytes):
                return RagPipelineImportInfo(
                    id=import_id,
                    status=ImportStatus.FAILED,
                    error="Invalid import information",
                )
            pending_data = RagPipelinePendingData.model_validate_json(pending_data)
            if not pending_data.is_accessible_by(
                tenant_id=account.current_tenant_id,
                account_id=account.id,
            ):
                return RagPipelineImportInfo(
                    id=import_id,
                    status=ImportStatus.FAILED,
                    error="Import information expired or does not exist",
                )
        except ValueError:
            return RagPipelineImportInfo(id=import_id, status=ImportStatus.FAILED, error="Invalid import information")

        expected_dataset_id = authorize_target(
            pending_data.pipeline_id, pending_data.pipeline_id is None and pending_data.icon_info is not None
        )
        if pending_data.dataset_id is not None and pending_data.dataset_id != expected_dataset_id:
            return RagPipelineImportInfo(id=import_id, status=ImportStatus.FAILED, error="Pipeline dataset changed")
        return self.import_rag_pipeline(
            account=account,
            import_mode=ImportMode.YAML_CONTENT,
            yaml_content=pending_data.yaml_content,
            pipeline_id=pending_data.pipeline_id,
            expected_dataset_id=expected_dataset_id,
            confirmation_id=import_id,
            dataset_name=pending_data.dataset_name,
            icon_info=pending_data.icon_info,
        )

    @staticmethod
    def check_dependencies(
        *,
        pipeline: Pipeline,
        redis: RedisClientWrapper | None = None,
    ) -> CheckDependenciesResult:
        """Check dependencies"""
        if pipeline.dsl_dependency_check is None:
            # A previous release may still have an unexpired confirmation hint in Redis.
            key = f"{CHECK_DEPENDENCIES_REDIS_KEY_PREFIX}{pipeline.id}"
            cached = (redis if redis is not None else redis_client).get(key)
            if not cached:
                return CheckDependenciesResult()
            dependencies = CheckDependenciesPendingData.model_validate_json(cached)
        elif pipeline.dsl_dependency_check:
            dependencies = CheckDependenciesPendingData.model_validate(pipeline.dsl_dependency_check)
        else:
            return CheckDependenciesResult()
        if dependencies.expires_at is not None and dependencies.expires_at <= time.time():
            return CheckDependenciesResult()

        # Get leaked dependencies
        leaked_dependencies = DependenciesAnalysisService.get_leaked_dependencies(
            tenant_id=pipeline.tenant_id, dependencies=dependencies.dependencies
        )
        return CheckDependenciesResult(
            leaked_dependencies=leaked_dependencies,
        )

    def _create_or_update_pipeline(
        self,
        *,
        pipeline: Pipeline | None,
        data: dict[str, Any],
        account: Account,
        expected_dataset_id: str | None = None,
        icon_upload_id: str | None = None,
    ) -> tuple[Pipeline, set[str]]:
        """Create a new app or update an existing one."""
        if not account.current_tenant_id:
            raise ValueError("Tenant id is required")
        pipeline_data = data.get("rag_pipeline", {})
        # Initialize pipeline based on mode
        workflow_data = data.get("workflow")
        if not workflow_data or not isinstance(workflow_data, dict):
            raise ValueError("Missing workflow data for rag pipeline")

        environment_variables_list = workflow_data.get("environment_variables", [])
        environment_variables = [
            variable_factory.build_environment_variable_from_mapping(obj) for obj in environment_variables_list
        ]
        conversation_variables_list = workflow_data.get("conversation_variables", [])
        conversation_variables = [
            variable_factory.build_conversation_variable_from_mapping(obj) for obj in conversation_variables_list
        ]
        rag_pipeline_variables_list = workflow_data.get("rag_pipeline_variables", [])

        graph = workflow_data.get("graph", {})
        if not isinstance(graph, dict):
            raise ValueError("Workflow graph must be a mapping")
        # The source canvas position should not determine the imported pipeline's initial view.
        graph = graph.copy()
        graph.pop("viewport", None)
        for node in graph.get("nodes", []):
            if node.get("data", {}).get("type", "") == BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL:
                dataset_ids = node["data"].get("dataset_ids", [])
                node["data"]["dataset_ids"] = [
                    decrypted_id
                    for dataset_id in dataset_ids
                    if (
                        decrypted_id := self.decrypt_dataset_id(
                            encrypted_data=dataset_id,
                            tenant_id=account.current_tenant_id,
                        )
                    )
                ]

        if pipeline:
            pipeline = lock_pipeline_for_write(self._session, pipeline.tenant_id, pipeline.id, expected_dataset_id)
            # Update existing pipeline
            pipeline.name = pipeline_data.get("name", pipeline.name)
            pipeline.description = pipeline_data.get("description", pipeline.description)
            pipeline.updated_by = account.id

        else:
            if account.current_tenant_id is None:
                raise ValueError("Current tenant is not set")

            # Create new app
            pipeline = Pipeline(
                tenant_id=account.current_tenant_id,
                name=pipeline_data.get("name", ""),
                description=pipeline_data.get("description", ""),
                created_by=account.id,
                updated_by=account.id,
            )
            pipeline.id = str(uuid4())

            self._session.add(pipeline)
            self._session.flush()
        workflow = self._session.scalar(
            select(Workflow)
            .where(
                Workflow.tenant_id == pipeline.tenant_id,
                Workflow.app_id == pipeline.id,
                Workflow.version == "draft",
            )
            .limit(1)
            .with_for_update()
        )
        previous_upload_file_payloads = (
            (workflow.graph, workflow._conversation_variables) if workflow is not None else ()
        )

        # create draft workflow if not found
        if not workflow:
            workflow = Workflow(
                tenant_id=pipeline.tenant_id,
                app_id=pipeline.id,
                _features="{}",
                type=WorkflowType.RAG_PIPELINE,
                version="draft",
                graph=json.dumps(graph),
                created_by=account.id,
                _environment_variables=environment_variables,
                _conversation_variables=conversation_variables,
                _rag_pipeline_variables=rag_pipeline_variables_list,
            )
            self._session.add(workflow)
            self._session.flush()
            if not pipeline.is_published:
                pipeline.workflow_id = workflow.id
        else:
            workflow.graph = json.dumps(graph)
            workflow.updated_by = account.id
            workflow.updated_at = datetime.now(UTC).replace(tzinfo=None)
            workflow.environment_variables = environment_variables
            workflow.conversation_variables = conversation_variables
            workflow.rag_pipeline_variables = rag_pipeline_variables_list
        locked_files = lock_new_workflow_upload_file_references(
            self._session,
            tenant_id=pipeline.tenant_id,
            previous_payloads=previous_upload_file_payloads,
            current_payloads=(workflow.graph, workflow._conversation_variables),
            optional_upload_file_ids=(icon_upload_id,) if icon_upload_id else (),
        )
        # Keep transaction ownership with the caller while materializing IDs and constraint checks before returning.
        self._session.flush()

        return pipeline, locked_files

    @classmethod
    def export_workflow(
        cls,
        dataset: Dataset,
        workflow: Workflow,
        *,
        description: str,
        include_secret: bool,
        resolve: ParameterTypes | None = None,
    ) -> str:
        icon_info = dataset.icon_info
        export_data: dict[str, Any] = {
            "version": CURRENT_DSL_VERSION,
            "kind": "rag_pipeline",
            "rag_pipeline": {
                "name": dataset.name,
                "icon": icon_info.get("icon", "📙") if icon_info else "📙",
                "icon_type": icon_info.get("icon_type", "emoji") if icon_info else "emoji",
                "icon_background": icon_info.get("icon_background", "#FFEAD5") if icon_info else "#FFEAD5",
                "icon_url": icon_info.get("icon_url") if icon_info else None,
                "description": description,
            },
        }

        workflow_dict = workflow.to_dict(include_secret=include_secret)
        for node in workflow_dict.get("graph", {}).get("nodes", []):
            node_data = node.get("data", {})
            if not node_data:
                continue
            data_type = node_data.get("type", "")
            if data_type == BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL:
                dataset_ids = node_data.get("dataset_ids", [])
                node["data"]["dataset_ids"] = [
                    cls.encrypt_dataset_id(dataset_id=dataset_id, tenant_id=dataset.tenant_id)
                    for dataset_id in dataset_ids
                ]
        if not include_secret:
            remove_workflow_credentials(workflow_dict, resolve)

        export_data["workflow"] = workflow_dict
        dependencies = cls._extract_dependencies_from_workflow(workflow)
        export_data["dependencies"] = [
            jsonable_encoder(d.model_dump())
            for d in DependenciesAnalysisService.generate_dependencies(
                tenant_id=dataset.tenant_id, dependencies=dependencies
            )
        ]
        return yaml.safe_dump(export_data, allow_unicode=True)

    @classmethod
    def _extract_dependencies_from_workflow(cls, workflow: Workflow) -> list[str]:
        """
        Extract dependencies from workflow
        :param workflow: Workflow instance
        :return: dependencies list format like ["langgenius/google"]
        """
        graph = workflow.graph_dict
        referenced_llm_nodes = [
            node.get("data", {})
            for node in graph.get("nodes", [])
            if node.get("data", {}).get("type") == BuiltinNodeTypes.LLM
            and should_resolve_llm_model_selector(node.get("data", {}).get("model_selector"))
        ]
        environment_variables = (
            {variable.name: variable for variable in workflow.environment_variables} if referenced_llm_nodes else {}
        )
        for node_data in referenced_llm_nodes:
            try:
                selector = parse_llm_model_selector(node_data["model_selector"])
                variable = environment_variables.get(selector[1])
                if not isinstance(variable, LLMEnvironmentVariable):
                    raise ValueError(
                        f"LLM environment variable '{selector[1]}' was not found or is not an LLM variable"
                    )
                node_data["model"] = resolve_llm_model_config(
                    node_model=ModelConfig.model_validate(node_data.get("model", {})),
                    variable_name=selector[1],
                    variable_value=variable.value,
                ).model_dump(mode="json")
            except ValueError as exc:
                logger.warning(
                    "Skipping unresolved LLM environment model while extracting dependencies for selector %r: %s",
                    node_data.get("model_selector"),
                    exc,
                )
        dependencies = cls._extract_dependencies_from_workflow_graph(graph)
        return dependencies

    @staticmethod
    def _extract_dependencies_from_workflow_graph(graph: Mapping) -> list[str]:
        """
        Extract dependencies from workflow graph
        :param graph: Workflow graph
        :return: dependencies list format like ["langgenius/google"]
        """
        dependencies = []
        for node in graph.get("nodes", []):
            try:
                node_data = node.get("data", {})
                typ = node_data.get("type")
                if typ != BuiltinNodeTypes.DATASOURCE:
                    dependencies.extend(DependenciesAnalysisService.extract_external_node_dependencies(node_data))
                match typ:
                    case BuiltinNodeTypes.TOOL:
                        tool_entity = ToolNodeData.model_validate(node["data"])
                        dependencies.append(
                            node_data.get("plugin_id")
                            or DependenciesAnalysisService.analyze_tool_provider_reference(tool_entity.provider_id),
                        )
                    case BuiltinNodeTypes.DATASOURCE:
                        datasource_entity = DatasourceNodeData.model_validate(node["data"])
                        if datasource_entity.provider_type != "local_file":
                            dependencies.append(datasource_entity.plugin_id)
                    case BuiltinNodeTypes.LLM:
                        llm_entity = LLMNodeData.model_validate(node["data"])
                        dependencies.append(
                            DependenciesAnalysisService.analyze_model_provider_dependency(llm_entity.model.provider),
                        )
                    case BuiltinNodeTypes.QUESTION_CLASSIFIER:
                        question_classifier_entity = QuestionClassifierNodeData.model_validate(node["data"])
                        dependencies.append(
                            DependenciesAnalysisService.analyze_model_provider_dependency(
                                question_classifier_entity.model.provider
                            ),
                        )
                    case BuiltinNodeTypes.PARAMETER_EXTRACTOR:
                        parameter_extractor_entity = ParameterExtractorNodeData.model_validate(node["data"])
                        dependencies.append(
                            DependenciesAnalysisService.analyze_model_provider_dependency(
                                parameter_extractor_entity.model.provider
                            ),
                        )
                    case _ if typ == KNOWLEDGE_INDEX_NODE_TYPE:
                        knowledge_index_entity = KnowledgeConfiguration.model_validate(node["data"])
                        if knowledge_index_entity.indexing_technique == IndexTechniqueType.HIGH_QUALITY:
                            if knowledge_index_entity.embedding_model_provider:
                                dependencies.append(
                                    DependenciesAnalysisService.analyze_model_provider_dependency(
                                        knowledge_index_entity.embedding_model_provider
                                    ),
                                )
                        if knowledge_index_entity.retrieval_model.reranking_mode == "reranking_model":
                            if knowledge_index_entity.retrieval_model.reranking_enable:
                                if (
                                    knowledge_index_entity.retrieval_model.reranking_model
                                    and knowledge_index_entity.retrieval_model.reranking_mode == "reranking_model"
                                ):
                                    if knowledge_index_entity.retrieval_model.reranking_model.reranking_provider_name:
                                        dependencies.append(
                                            DependenciesAnalysisService.analyze_model_provider_dependency(
                                                knowledge_index_entity.retrieval_model.reranking_model.reranking_provider_name
                                            ),
                                        )
                    case BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL:
                        knowledge_retrieval_entity = KnowledgeRetrievalNodeData.model_validate(node["data"])
                        if knowledge_retrieval_entity.retrieval_mode == "multiple":
                            if knowledge_retrieval_entity.multiple_retrieval_config:
                                if (
                                    knowledge_retrieval_entity.multiple_retrieval_config.reranking_mode
                                    == "reranking_model"
                                ):
                                    if knowledge_retrieval_entity.multiple_retrieval_config.reranking_model:
                                        dependencies.append(
                                            DependenciesAnalysisService.analyze_model_provider_dependency(
                                                knowledge_retrieval_entity.multiple_retrieval_config.reranking_model.provider
                                            ),
                                        )
                                elif (
                                    knowledge_retrieval_entity.multiple_retrieval_config.reranking_mode
                                    == "weighted_score"
                                ):
                                    if knowledge_retrieval_entity.multiple_retrieval_config.weights:
                                        vector_setting = (
                                            knowledge_retrieval_entity.multiple_retrieval_config.weights.vector_setting
                                        )
                                        dependencies.append(
                                            DependenciesAnalysisService.analyze_model_provider_dependency(
                                                vector_setting.embedding_provider_name
                                            ),
                                        )
                        elif knowledge_retrieval_entity.retrieval_mode == "single":
                            model_config = knowledge_retrieval_entity.single_retrieval_config
                            if model_config:
                                dependencies.append(
                                    DependenciesAnalysisService.analyze_model_provider_dependency(
                                        model_config.model.provider
                                    ),
                                )
                    case _:
                        # TODO: Handle default case or unknown node types
                        pass
            except Exception as e:
                logger.exception("Error extracting node dependency", exc_info=e)

        return dependencies

    @staticmethod
    def _generate_aes_key(tenant_id: str) -> bytes:
        """Generate AES key based on tenant_id"""
        return hashlib.sha256(tenant_id.encode()).digest()

    @classmethod
    def encrypt_dataset_id(cls, dataset_id: str, tenant_id: str) -> str:
        """Encrypt dataset_id using AES-CBC mode"""
        key = cls._generate_aes_key(tenant_id)
        iv = key[:16]
        cipher = AES.new(key, AES.MODE_CBC, iv)
        ct_bytes = cipher.encrypt(pad(dataset_id.encode(), AES.block_size))
        return base64.b64encode(ct_bytes).decode()

    def decrypt_dataset_id(self, encrypted_data: str, tenant_id: str) -> str | None:
        """AES decryption"""
        try:
            key = self._generate_aes_key(tenant_id)
            iv = key[:16]
            cipher = AES.new(key, AES.MODE_CBC, iv)
            pt = unpad(cipher.decrypt(base64.b64decode(encrypted_data)), AES.block_size)
            return pt.decode()
        except Exception:
            return None
