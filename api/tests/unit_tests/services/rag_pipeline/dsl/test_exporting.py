"""Export use cases over in-memory ports."""

import dataclasses

import pytest
import yaml

from services.rag_pipeline.dsl.contracts import PipelineExportSource, WorkflowDependencySource
from services.rag_pipeline.dsl.errors import PipelineExportError, PipelineNotFoundError
from services.rag_pipeline.dsl.exporting import PipelineDslExportService
from tests.helpers.unit.services.pipeline_dsl_fakes import (
    WORKSPACE_ID,
    InMemoryPipelines,
    RecordingDependencies,
    request_context,
)

PIPELINE_ID = "55555555-5555-5555-5555-555555555555"
DATASET_ID = "22222222-2222-2222-2222-222222222222"

# Pins the exported bytes for the source below, without secrets: key order, quoting, defaults and references.
EXPORTED_DOCUMENT = """\
dependencies:
- current_identifier: null
  type: marketplace
  value:
    marketplace_plugin_unique_identifier: langgenius/openai:0.0.1@abc
    version: null
kind: rag_pipeline
rag_pipeline:
  description: about
  icon: 🤖
  icon_background: '#FFEAD5'
  icon_type: emoji
  icon_url: null
  name: FAQ 1
version: 0.1.0
workflow:
  conversation_variables: []
  environment_variables: []
  features: {}
  graph:
    edges: []
    nodes:
    - data:
        dataset_ids:
        - SBcsvtvAKthTeDGMGHNA4hW8NdUuvwkWLTKZsyUc1oS2tIDHEcBWqpWLQvzip0xo
        type: knowledge-retrieval
      id: retrieval
    - data:
        provider_id: langgenius/google/google
        type: tool
      id: tool
  rag_pipeline_variables: []
"""


def _source() -> PipelineExportSource:
    graph: dict[str, object] = {
        "edges": [],
        "nodes": [
            {"id": "retrieval", "data": {"type": "knowledge-retrieval", "dataset_ids": [DATASET_ID]}},
            {
                "id": "tool",
                "data": {"type": "tool", "credential_id": "cred-1", "provider_id": "langgenius/google/google"},
            },
        ],
    }
    return PipelineExportSource(
        name="FAQ 1",
        description="about",
        icon={"icon": "🤖", "icon_type": "emoji"},
        workflow={
            "graph": graph,
            "features": {},
            "environment_variables": [],
            "conversation_variables": [],
            "rag_pipeline_variables": [],
        },
        dependency_source=WorkflowDependencySource(graph=graph, llm_environment_models={}),
    )


@pytest.fixture
def pipelines() -> InMemoryPipelines:
    return InMemoryPipelines(
        existing={(WORKSPACE_ID, PIPELINE_ID)}, export_sources={(WORKSPACE_ID, PIPELINE_ID): _source()}
    )


@pytest.fixture
def dependencies() -> RecordingDependencies:
    return RecordingDependencies(
        exported=[
            {
                "type": "marketplace",
                "value": {"marketplace_plugin_unique_identifier": "langgenius/openai:0.0.1@abc", "version": None},
                "current_identifier": None,
            }
        ]
    )


@pytest.fixture
def service(pipelines: InMemoryPipelines, dependencies: RecordingDependencies) -> PipelineDslExportService:
    return PipelineDslExportService(pipelines=pipelines, dependencies=dependencies)


def test_the_exported_document_is_unchanged_by_the_rewrite(service: PipelineDslExportService) -> None:
    assert service.export(request_context(), PIPELINE_ID, include_secret=False) == EXPORTED_DOCUMENT


def test_secrets_are_kept_only_on_request(service: PipelineDslExportService, pipelines: InMemoryPipelines) -> None:
    stored = _source()
    secret = {"name": "token", "value_type": "secret", "value": "s3cret"}
    pipelines.export_sources[(WORKSPACE_ID, PIPELINE_ID)] = dataclasses.replace(
        stored, workflow={**stored.workflow, "environment_variables": [secret]}
    )

    kept = yaml.safe_load(service.export(request_context(), PIPELINE_ID, include_secret=True))["workflow"]
    shared = yaml.safe_load(service.export(request_context(), PIPELINE_ID, include_secret=False))["workflow"]

    assert kept["environment_variables"] == [secret]
    assert kept["graph"]["nodes"][1]["data"]["credential_id"] == "cred-1"
    assert shared["environment_variables"] == [{**secret, "value": ""}]
    assert "credential_id" not in shared["graph"]["nodes"][1]["data"]


def test_a_pipeline_of_another_workspace_is_not_found(service: PipelineDslExportService) -> None:
    with pytest.raises(PipelineNotFoundError):
        service.export(request_context(workspace_id="another-workspace"), PIPELINE_ID, include_secret=False)


def test_a_plugin_that_cannot_be_declared_refuses_the_export(
    service: PipelineDslExportService, dependencies: RecordingDependencies
) -> None:
    dependencies.export_error = PipelineExportError("You used a remote plugin")

    with pytest.raises(PipelineExportError, match="You used a remote plugin"):
        service.export(request_context(), PIPELINE_ID, include_secret=False)


def test_check_dependencies_returns_what_the_workspace_is_missing(
    service: PipelineDslExportService, dependencies: RecordingDependencies
) -> None:
    dependencies.missing_by_pipeline[(WORKSPACE_ID, PIPELINE_ID)] = [{"type": "marketplace"}]

    assert service.check_dependencies(request_context(), PIPELINE_ID) == [{"type": "marketplace"}]


def test_check_dependencies_reports_nothing_missing_without_a_record(service: PipelineDslExportService) -> None:
    assert service.check_dependencies(request_context(), PIPELINE_ID) == ()


def test_check_dependencies_refuses_a_pipeline_of_another_workspace(service: PipelineDslExportService) -> None:
    with pytest.raises(PipelineNotFoundError):
        service.check_dependencies(request_context(workspace_id="another-workspace"), PIPELINE_ID)
