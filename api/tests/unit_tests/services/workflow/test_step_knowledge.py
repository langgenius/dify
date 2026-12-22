"""Guards for what Dify knows about each workflow step type.

An edited step keeps every setting it leaves out, so most changes to a step type need no work here. These tests stop
the ones that do: a setting that may be a secret, a new kind of container, start, branch, tool or tool input. Each
failure names the files to look at.

Limit: a setting the engine does not declare, such as ``model_selector`` or ``plugin_id`` on a tool step, cannot be
found this way. It is still kept.
"""

import inspect
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import pytest
from pydantic import BaseModel

from core.tools.entities.tool_entities import ToolParameter, ToolProviderType
from core.workflow.node_factory import LATEST_VERSION, get_node_type_classes_mapping, resolve_workflow_node_class
from graphon.entities.base_node_data import BaseNodeData
from graphon.enums import BuiltinNodeTypes, NodeExecutionType
from graphon.nodes.http_request.entities import HttpRequestNodeAuthorization, HttpRequestNodeAuthorizationConfig
from services.app.package_folder_accounts import ACCOUNT_LINE_KEY
from services.tools.workflow_tool_lookup import ToolInputPlace, ToolSource
from services.workflow.containers import CONTAINERS
from services.workflow.node_defaults import node_data_type
from services.workflow.reachability import ENTRY_NODE_TYPES
from services.workflow.tool_credentials import EndUserAuthConfig, ToolCredentialConfig
from services.workflow_variable_reference_validator import branch_handles


@dataclass(frozen=True)
class _StepType:
    name: str
    version: str
    settings: type[BaseModel]
    kind: NodeExecutionType


# Agents share one place in the registry, so the one registered last hides the other.
_AGENT_KINDS: Final = ("dify_agent", "external_a2a")


def _registered() -> list[_StepType]:
    """The step types of the product; other test files in the same process register fake ones."""
    classes = [
        (node_type, version, node_class)
        for node_type, versions in get_node_type_classes_mapping().items()
        for version, node_class in versions.items()
        if "tests" not in Path(inspect.getfile(node_class)).parts
    ]
    agent = BuiltinNodeTypes.AGENT
    agents = [
        (
            agent,
            "2",
            resolve_workflow_node_class(node_type=agent, node_version="2", node_data={"agent_node_kind": kind}),
        )
        for kind in _AGENT_KINDS
    ]
    return [
        _StepType(node_type, version, node_data_type(node_type, node_class), node_class.execution_type)
        for node_type, version, node_class in [*classes, *agents]
    ]


# Every setting the engine or Dify declares for a step, beside the ones all steps share, by type and settings model.
_REVIEWED: Final[Mapping[tuple[str, str], str]] = {
    ("agent", "AgentNodeData"): (
        "agent_parameters agent_strategy_label agent_strategy_name agent_strategy_provider_name memory "
        "tool_node_version"
    ),
    ("agent", "DifyAgentNodeData"): (
        "agent_node_kind agent_output_routes agent_session_generation agent_task continue_agent_session"
    ),
    ("agent", "ExternalAgentNodeData"): (
        "agent_binding agent_declared_outputs agent_node_kind agent_task external_wait"
    ),
    ("answer", "AnswerNodeData"): "answer",
    ("assigner", "VariableAssignerData"): "assigned_variable_selector input_variable_selector write_mode",
    ("assigner", "VariableAssignerNodeData"): "items",
    ("code", "CodeNodeData"): "code code_language dependencies outputs variables",
    ("datasource", "DatasourceNodeData"): (
        "datasource_configurations datasource_name datasource_parameters plugin_id plugin_unique_identifier "
        "provider_name provider_type"
    ),
    ("document-extractor", "DocumentExtractorNodeData"): "variable_selector",
    ("end", "EndNodeData"): "outputs",
    ("http-request", "HttpRequestNodeData"): "authorization body headers method params ssl_verify timeout url",
    ("human-input", "_HumanInputV2NodeSpec"): (
        "debug_mode form_content inputs message_template recipients_spec timeout timeout_unit user_actions"
    ),
    ("human-input", "HumanInputNodeSpec"): "delivery_methods form_content inputs timeout timeout_unit user_actions",
    ("if-else", "IfElseNodeData"): "cases conditions logical_operator",
    ("iteration", "IterationNodeData"): (
        "error_handle_mode flatten_output is_parallel iterator_selector output_selector parallel_nums start_node_id"
    ),
    ("iteration-start", "IterationStartNodeData"): "",
    ("knowledge-index", "KnowledgeIndexNodeData"): (
        "chunk_structure index_chunk_variable_selector indexing_technique summary_index_setting"
    ),
    ("knowledge-retrieval", "KnowledgeRetrievalNodeData"): (
        "dataset_ids metadata_filtering_conditions metadata_filtering_mode metadata_model_config "
        "multiple_retrieval_config query_attachment_selector query_variable_selector retrieval_mode "
        "single_retrieval_config vision"
    ),
    ("knowledge-retrieval-v2", "KnowledgeRetrievalV2NodeData"): (
        "control_space_ids metadata_filtering_conditions metadata_filtering_mode metadata_filters "
        "metadata_model_config mode query_attachment_selector query_variable_selector reranking_model "
        "score_threshold top_n"
    ),
    ("list-operator", "ListOperatorNodeData"): "extract_by filter_by limit order_by variable",
    ("llm", "LLMNodeData"): (
        "context memory model prompt_config prompt_template reasoning_format structured_output "
        "structured_output_switch_on vision"
    ),
    ("loop", "LoopNodeData"): "break_conditions logical_operator loop_count loop_variables start_node_id",
    ("loop-end", "LoopEndNodeData"): "",
    ("loop-start", "LoopStartNodeData"): "",
    ("parameter-extractor", "ParameterExtractorNodeData"): (
        "instruction memory model parameters query reasoning_mode vision"
    ),
    ("question-classifier", "QuestionClassifierNodeData"): (
        "classes instruction memory model query_variable_selector vision"
    ),
    ("start", "StartNodeData"): "variables",
    ("template-transform", "TemplateTransformNodeData"): "template variables",
    ("tool", "ToolNodeSpec"): (
        "credential_id credential_source end_user_auth plugin_unique_identifier provider_id provider_name "
        "provider_type reuse_node_id test_credential_id tool_configurations tool_label tool_name "
        "tool_node_version tool_parameters"
    ),
    ("trigger-plugin", "TriggerEventNodeData"): (
        "event_name event_parameters plugin_id plugin_unique_identifier provider_id subscription_id"
    ),
    ("trigger-schedule", "TriggerScheduleNodeData"): "cron_expression frequency mode timezone visual_config",
    ("trigger-webhook", "WebhookData"): (
        "body content_type headers method params response_body status_code timeout webhook_id"
    ),
    ("variable-aggregator", "VariableAggregatorNodeData"): "advanced_settings output_type variables",
}
# The versions looked at of each step type that has more than the first.
_REVIEWED_VERSIONS: Final = {"agent": "1 2", "assigner": "1 2", "human-input": "1 2"}
_REVIEWED_SHARED: Final = "default_value desc error_strategy retry_config title type version"
# The models that hold a key or an account; what an app folder hides or keeps back is decided for each name.
_REVIEWED_CREDENTIALS: Final[Mapping[type[BaseModel], str]] = {
    HttpRequestNodeAuthorization: "config type",
    HttpRequestNodeAuthorizationConfig: "api_key header type",
    ToolCredentialConfig: "credential_id credential_source end_user_auth reuse_node_id test_credential_id",
    EndUserAuthConfig: "allowed_credential_types oauth_client_type purpose",
}
_NOT_AN_ENTRY: Final = {
    BuiltinNodeTypes.DATASOURCE: "starts a knowledge pipeline, which is not edited as an app folder",
}
_NOT_OFFERED: Final = {
    ToolProviderType.PLUGIN: "a plugin's tools are listed as builtin",
    ToolProviderType.APP: "no app step calls one",
    ToolProviderType.DATASET_RETRIEVAL: "only the old Agent app calls one",
}
_INPUT_FORM_NOT_WRITTEN: Final = {ToolParameter.ToolParameterForm.SCHEMA: "set when the tool is made, not in a step"}


def _new_settings(step_types: Iterable[_StepType]) -> list[str]:
    return [
        f"{step.name}@{step.version} gained {name!r}. Is it a secret or a workspace id? Then hide it in "
        "services/workflow/step_accounts.py and services/workflow/kept_values.py. Does it name a plugin? Then see "
        "services/plugin/dependencies_analysis.py and services/app/package_folder_plugins.py. Does a new step need "
        "it? Then add it to services/workflow/node_defaults.py. Does it add an output? Then see "
        "services/workflow/step_outputs.py. Last, add the name to _REVIEWED"
        for step in step_types
        for name in sorted(set(step.settings.model_fields) - _reviewed_names(step))
    ]


def _new_versions(step_types: Iterable[_StepType]) -> list[str]:
    known = {name: _REVIEWED_VERSIONS.get(name, "1").split() for name, _ in _REVIEWED}
    return [
        f"{step.name}@{step.version} is new. Does it give or read something else? See "
        "services/workflow/step_outputs.py and services/workflow/step_reads.py. Last, "
        "add it to _REVIEWED or _REVIEWED_VERSIONS"
        for step in step_types
        if step.version != LATEST_VERSION and step.version not in known.get(step.name, ())
    ]


def _reviewed_names(step: _StepType) -> set[str]:
    return {*_REVIEWED.get((step.name, step.settings.__name__), "").split(), *_REVIEWED_SHARED.split()}


def _of_kind(step_types: Iterable[_StepType], kind: NodeExecutionType) -> set[str]:
    return {step.name for step in step_types if step.kind is kind}


def _unplaced(found: Iterable[str], placed: Iterable[str], advice: str) -> list[str]:
    return [f"{name!r}: {advice}" for name in sorted({*found} - {*placed})]


def _new_kinds(step_types: Sequence[_StepType]) -> list[str]:
    branches = _of_kind(step_types, NodeExecutionType.BRANCH)
    return [
        *_unplaced(
            _of_kind(step_types, NodeExecutionType.CONTAINER),
            CONTAINERS,
            "add its row to services/workflow/containers.py",
        ),
        *_unplaced(
            _of_kind(step_types, NodeExecutionType.ROOT),
            {*ENTRY_NODE_TYPES, *_NOT_AN_ENTRY},
            "does a run start here? Then add it to TRIGGER_NODE_TYPES in constants/trigger.py",
        ),
        *_unplaced(
            branches,
            {name for name in branches if branch_handles({"type": name}) is not None},
            "add its handles to services/workflow_variable_reference_validator.py",
        ),
    ]


def test_every_setting_of_every_step_type_was_looked_at() -> None:
    assert _new_settings(_registered()) == []


def test_no_step_type_has_a_setting_with_the_name_of_the_folders_account_line() -> None:
    assert [step.name for step in _registered() if ACCOUNT_LINE_KEY in step.settings.model_fields] == []


def test_every_version_of_every_step_type_was_looked_at() -> None:
    assert _new_versions(_registered()) == []


def test_the_reviewed_list_names_nothing_that_is_gone() -> None:
    declared = {(step.name, step.settings.__name__): set(step.settings.model_fields) for step in _registered()}

    assert set(BaseNodeData.model_fields) == set(_REVIEWED_SHARED.split())
    assert {key: names for key, names in _REVIEWED.items() if not {*names.split()} <= declared.get(key, set())} == {}


@pytest.mark.parametrize("model", _REVIEWED_CREDENTIALS)
def test_every_field_of_a_model_that_holds_a_credential_was_looked_at(model: type[BaseModel]) -> None:
    assert set(model.model_fields) == set(_REVIEWED_CREDENTIALS[model].split())


def test_every_kind_of_step_with_a_role_in_the_graph_has_its_row() -> None:
    assert _new_kinds(_registered()) == []


def test_every_tool_source_and_input_form_is_offered_or_left_out_on_purpose() -> None:
    assert set(ToolProviderType) == {*(ToolProviderType(source) for source in ToolSource), *_NOT_OFFERED}
    assert set(ToolParameter.ToolParameterForm) == {
        *(place.form for place in ToolInputPlace),
        *_INPUT_FORM_NOT_WRITTEN,
    }


class _FutureSettings(BaseNodeData):
    api_token: str = ""


def test_a_new_step_type_fails_these_guards_and_says_where_to_look() -> None:
    future = [
        _StepType("future-container", "1", _FutureSettings, NodeExecutionType.CONTAINER),
        _StepType("future-start", "1", _FutureSettings, NodeExecutionType.ROOT),
        _StepType("future-branch", "1", _FutureSettings, NodeExecutionType.BRANCH),
        _StepType("llm", "9", _FutureSettings, NodeExecutionType.EXECUTABLE),
    ]

    settings, kinds = _new_settings(future), _new_kinds(future)

    assert [problem.split(".")[0] for problem in settings] == [
        "future-container@1 gained 'api_token'",
        "future-start@1 gained 'api_token'",
        "future-branch@1 gained 'api_token'",
        "llm@9 gained 'api_token'",
    ]
    assert "services/workflow/step_accounts.py" in settings[0]
    assert [problem.split(".")[0] for problem in _new_versions(future)] == [
        "future-container@1 is new",
        "future-start@1 is new",
        "future-branch@1 is new",
        "llm@9 is new",
    ]
    assert kinds == [
        "'future-container': add its row to services/workflow/containers.py",
        "'future-start': does a run start here? Then add it to TRIGGER_NODE_TYPES in constants/trigger.py",
        "'future-branch': add its handles to services/workflow_variable_reference_validator.py",
    ]
