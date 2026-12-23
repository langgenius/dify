"""Rules of the knowledge pipeline DSL document, tested on plain values."""

import copy

import pytest

from domain.rag_pipeline.dsl import (
    CURRENT_PIPELINE_DSL_VERSION,
    PipelineDsl,
    PipelineIcon,
    build_export_document,
    require_chunk_structure_kept,
)
from domain.rag_pipeline.errors import (
    ChunkStructureConflictError,
    InvalidPipelineDslError,
    PipelineDslSyntaxError,
    PipelineDslWorkflowError,
)


def _document(**overrides: object) -> dict[str, object]:
    return {
        "version": "0.1.0",
        "kind": "rag_pipeline",
        "rag_pipeline": {"name": "FAQ", "description": "about", "icon": "🤖", "icon_type": "emoji"},
        "workflow": {"graph": {"nodes": [{"id": "index", "data": {"type": "knowledge-index"}}], "edges": []}},
        **overrides,
    }


class TestEnvelope:
    @pytest.mark.parametrize("version", ["", 0, False, []])
    def test_an_empty_version_is_the_current_version(self, version: object) -> None:
        assert PipelineDsl.parse(_document(version=version)).version == CURRENT_PIPELINE_DSL_VERSION

    def test_a_missing_version_is_the_current_version(self) -> None:
        document = _document()
        del document["version"]

        assert PipelineDsl.parse(document).version == CURRENT_PIPELINE_DSL_VERSION

    @pytest.mark.parametrize(
        ("document", "message"),
        [
            pytest.param(["a"], "Invalid YAML format: content must be a mapping", id="not-a-mapping"),
            pytest.param(None, "Invalid YAML format: content must be a mapping", id="empty"),
            pytest.param(
                _document(version=0.1), "Invalid version type, expected str, got <class 'float'>", id="float-version"
            ),
            pytest.param(_document(rag_pipeline=None), "Missing rag_pipeline data in YAML content", id="no-pipeline"),
            pytest.param(_document(rag_pipeline={}), "Missing rag_pipeline data in YAML content", id="empty-pipeline"),
        ],
    )
    def test_an_invalid_envelope_is_refused(self, document: object, message: str) -> None:
        with pytest.raises(InvalidPipelineDslError) as error:
            PipelineDsl.parse(document)

        assert str(error.value) == message

    def test_the_parts_are_not_validated_with_the_envelope(self) -> None:
        dsl = PipelineDsl.parse(_document(rag_pipeline="text", workflow="text", dependencies="text"))

        assert dsl.dependencies == "text"
        with pytest.raises(InvalidPipelineDslError):
            dsl.metadata()
        with pytest.raises(PipelineDslWorkflowError):
            dsl.require_workflow()


class TestMetadata:
    def test_absent_fields_are_none(self) -> None:
        metadata = PipelineDsl.parse(_document(rag_pipeline={"icon": "🤖"})).metadata()

        assert metadata.name is None
        assert metadata.description is None
        assert metadata.icon == PipelineIcon(icon="🤖")

    def test_a_name_or_description_that_is_neither_text_nor_a_number_is_refused(self) -> None:
        with pytest.raises(InvalidPipelineDslError) as error:
            PipelineDsl.parse(_document(rag_pipeline={"name": ["FAQ"]})).metadata()

        assert str(error.value) == "Invalid rag_pipeline.name in YAML content: must be text"

    def test_a_numeric_name_or_description_is_read_as_text(self) -> None:
        metadata = PipelineDsl.parse(_document(rag_pipeline={"name": 2024, "description": 1.5})).metadata()

        assert (metadata.name, metadata.description) == ("2024", "1.5")

    def test_icon_fields_are_kept_as_written(self) -> None:
        pipeline = {"icon": 7, "icon_type": ["emoji"], "icon_background": {"a": 1}, "icon_url": True}

        icon = PipelineDsl.parse(_document(rag_pipeline=pipeline)).metadata().icon

        assert icon == PipelineIcon(icon=7, icon_type=["emoji"], icon_background={"a": 1}, icon_url=True)

    @pytest.mark.parametrize(
        ("pipeline", "message"),
        [
            pytest.param({"name": None}, "Invalid rag_pipeline.name in YAML content: must be text", id="null-name"),
            pytest.param(
                {"name": "FAQ", "description": None},
                "Invalid rag_pipeline.description in YAML content: must be text",
                id="null-description",
            ),
        ],
    )
    def test_a_name_or_description_the_pipeline_cannot_hold_is_refused(
        self, pipeline: dict[str, object], message: str
    ) -> None:
        with pytest.raises(InvalidPipelineDslError) as error:
            PipelineDsl.parse(_document(rag_pipeline=pipeline)).metadata()

        assert str(error.value) == message

    def test_the_name_length_is_left_to_where_it_is_stored(self) -> None:
        assert PipelineDsl.parse(_document(rag_pipeline={"name": "n" * 300})).metadata().name == "n" * 300

    def test_the_stored_icon_keeps_absent_fields_as_null(self) -> None:
        assert PipelineIcon(icon="🤖", icon_type="emoji").stored() == {
            "icon_type": "emoji",
            "icon": "🤖",
            "icon_background": None,
            "icon_url": None,
        }


class TestWorkflow:
    @pytest.mark.parametrize(
        ("workflow", "message"),
        [
            pytest.param(None, "Missing workflow data for rag pipeline", id="missing"),
            pytest.param({}, "Missing workflow data for rag pipeline", id="empty"),
            pytest.param("text", "Missing workflow data for rag pipeline", id="not-a-mapping"),
            pytest.param({"graph": []}, "Workflow graph must be a mapping", id="graph-not-a-mapping"),
            pytest.param({"graph": {"nodes": {"a": 1}}}, "Invalid workflow.graph.nodes: must be a list", id="nodes"),
            pytest.param(
                {"graph": {"nodes": ["x"]}}, "Invalid workflow.graph.nodes: every item must be a mapping", id="node"
            ),
            pytest.param(
                {"graph": {"nodes": [{"data": "x"}]}},
                "Invalid workflow.graph.nodes: node data must be a mapping",
                id="node-data",
            ),
            pytest.param(
                {"graph": {"nodes": [{"data": {"type": "knowledge-retrieval", "dataset_ids": None}}]}},
                "Invalid workflow.graph.nodes: dataset_ids of a knowledge retrieval node must be a list",
                id="null-dataset-references",
            ),
            pytest.param(
                {"graph": {}, "environment_variables": "x"},
                "Invalid workflow.environment_variables: must be a list",
                id="environment-variables",
            ),
            pytest.param(
                {"graph": {}, "conversation_variables": ["x"]},
                "Invalid workflow.conversation_variables: every item must be a mapping",
                id="conversation-variable",
            ),
        ],
    )
    def test_a_malformed_workflow_is_refused(self, workflow: object, message: str) -> None:
        with pytest.raises(PipelineDslWorkflowError) as error:
            PipelineDsl.parse(_document(workflow=workflow)).require_workflow()

        assert str(error.value) == message

    @pytest.mark.parametrize("empty", [{}, ""])
    def test_empty_lists_written_as_an_empty_mapping_or_text_have_no_items(self, empty: object) -> None:
        workflow = PipelineDsl.parse(
            _document(
                workflow={
                    "graph": {"nodes": empty},
                    "environment_variables": empty,
                    "conversation_variables": empty,
                    "rag_pipeline_variables": empty,
                }
            )
        ).require_workflow()

        assert workflow.nodes == ()
        assert workflow.environment_variables == workflow.conversation_variables == ()
        assert workflow.rag_pipeline_variables == ()

    def test_the_viewport_is_dropped_without_changing_the_document(self) -> None:
        graph: dict[str, object] = {"nodes": [], "edges": [], "viewport": {"x": 1, "y": 2, "zoom": 3}}

        workflow = PipelineDsl.parse(_document(workflow={"graph": graph})).require_workflow().without_viewport()

        assert workflow.graph == {"nodes": [], "edges": []}
        assert graph["viewport"] == {"x": 1, "y": 2, "zoom": 3}

    def test_dataset_references_are_restored_and_unusable_ones_dropped(self) -> None:
        nodes = [
            {"id": "retrieval", "data": {"type": "knowledge-retrieval", "dataset_ids": ["ref-1", "junk", 7, "ref-2"]}},
            {"id": "other", "data": {"type": "llm", "dataset_ids": ["ref-1"]}},
        ]
        given = copy.deepcopy(nodes)
        workflow = PipelineDsl.parse(_document(workflow={"graph": {"nodes": nodes}})).require_workflow()

        known: dict[object, str] = {"ref-1": "dataset-1", "ref-2": "dataset-2"}

        restored = workflow.with_dataset_references(known.get)

        assert restored.nodes[0]["data"]["dataset_ids"] == ["dataset-1", "dataset-2"]
        assert restored.nodes[1] == nodes[1]
        assert nodes == given

    def test_a_graph_without_nodes_gains_none(self) -> None:
        workflow = PipelineDsl.parse(_document(workflow={"graph": {"edges": []}})).require_workflow()

        assert workflow.with_dataset_references(lambda _reference: None).graph == {"edges": []}

    def test_knowledge_index_nodes_are_returned_in_graph_order(self) -> None:
        nodes = [
            {"data": {"type": "knowledge-index", "chunk_structure": "first"}},
            {"data": {"type": "llm"}},
            {"data": {"type": "knowledge-index", "chunk_structure": "second"}},
        ]
        workflow = PipelineDsl.parse(_document(workflow={"graph": {"nodes": nodes}})).require_workflow()

        assert [data["chunk_structure"] for data in workflow.knowledge_index_nodes()] == ["first", "second"]

    def test_a_workflow_without_a_knowledge_index_node_is_refused(self) -> None:
        workflow = PipelineDsl.parse(_document(workflow={"graph": {"nodes": [{"data": {"type": "llm"}}]}}))

        with pytest.raises(PipelineDslWorkflowError) as error:
            workflow.require_workflow().knowledge_index_nodes()

        assert str(error.value) == "DSL is not valid, please check the Knowledge Index node."


class TestFromYaml:
    def test_text_is_read_as_a_document(self) -> None:
        assert PipelineDsl.from_yaml("version: 0.2.0\nrag_pipeline: {name: FAQ}\n").version == "0.2.0"

    def test_text_that_is_not_yaml_is_refused_as_a_syntax_error(self) -> None:
        with pytest.raises(PipelineDslSyntaxError, match="^Invalid YAML format: "):
            PipelineDsl.from_yaml("a: [unclosed")

    @pytest.mark.parametrize(
        "content",
        [
            pytest.param("x: 2024-13-45\n", id="date-that-does-not-exist"),
            pytest.param(f"x: {'9' * 5000}\n", id="integer-too-long"),
            pytest.param("x: " + "[" * 5000 + "]" * 5000 + "\n", id="nesting-too-deep"),
        ],
    )
    def test_values_the_loader_cannot_build_are_refused(self, content: str) -> None:
        with pytest.raises(InvalidPipelineDslError):
            PipelineDsl.from_yaml(content)


class TestImportRules:
    def test_a_published_pipeline_keeps_its_chunk_structure(self) -> None:
        with pytest.raises(ChunkStructureConflictError) as error:
            require_chunk_structure_kept(published=True, current="text_model", incoming="hierarchical_model")

        assert str(error.value) == "Chunk structure is not compatible with the published pipeline"

    @pytest.mark.parametrize(
        ("published", "current", "incoming"),
        [(True, "text_model", "text_model"), (False, "text_model", "hierarchical_model")],
    )
    def test_other_chunk_structures_are_accepted(self, published: bool, current: str, incoming: str) -> None:
        require_chunk_structure_kept(published=published, current=current, incoming=incoming)


class TestExportDocument:
    @staticmethod
    def _workflow() -> dict[str, object]:
        return {
            "graph": {
                "edges": [],
                "nodes": [
                    {"id": "empty"},
                    {"id": "retrieval", "data": {"type": "knowledge-retrieval", "dataset_ids": ["dataset-1"]}},
                    {"id": "tool", "data": {"type": "tool", "credential_id": "tool-secret", "provider_id": "p"}},
                    {
                        "id": "agent",
                        "data": {
                            "type": "agent",
                            "agent_parameters": {"tools": {"value": [{"credential_id": "agent-secret", "name": "t"}]}},
                        },
                    },
                ],
            },
            "features": {},
        }

    @staticmethod
    def _workflow_with_nodes(*nodes: object) -> dict[str, object]:
        return {"graph": {"edges": [], "nodes": list(nodes)}, "features": {}}

    def _export(self, *, include_secret: bool, icon: dict[str, object] | None = None) -> dict[str, object]:
        return build_export_document(
            name="FAQ",
            description="about",
            icon=icon,
            workflow=self._workflow(),
            dependencies=[{"type": "marketplace"}],
            include_secret=include_secret,
            export_reference=lambda dataset_id: f"exported:{dataset_id}",
        )

    def test_the_envelope_carries_the_current_version_and_the_default_icon(self) -> None:
        document = self._export(include_secret=False)

        assert document["version"] == CURRENT_PIPELINE_DSL_VERSION
        assert document["kind"] == "rag_pipeline"
        assert document["rag_pipeline"] == {
            "name": "FAQ",
            "icon": "📙",
            "icon_type": "emoji",
            "icon_background": "#FFEAD5",
            "icon_url": None,
            "description": "about",
        }
        assert document["dependencies"] == [{"type": "marketplace"}]

    def test_a_stored_icon_replaces_the_defaults_field_by_field(self) -> None:
        document = self._export(include_secret=False, icon={"icon": "🤖", "icon_url": "https://example.com/i.png"})

        assert document["rag_pipeline"] == {
            "name": "FAQ",
            "icon": "🤖",
            "icon_type": "emoji",
            "icon_background": "#FFEAD5",
            "icon_url": "https://example.com/i.png",
            "description": "about",
        }

    def test_credentials_are_removed_and_dataset_ids_exported(self) -> None:
        assert self._export(include_secret=False)["workflow"] == self._workflow_with_nodes(
            {"id": "empty"},
            {"id": "retrieval", "data": {"type": "knowledge-retrieval", "dataset_ids": ["exported:dataset-1"]}},
            {"id": "tool", "data": {"type": "tool", "provider_id": "p"}},
            {"id": "agent", "data": {"type": "agent", "agent_parameters": {"tools": {"value": [{"name": "t"}]}}}},
        )

    def test_credentials_are_kept_when_secrets_are_included(self) -> None:
        assert self._export(include_secret=True)["workflow"] == self._workflow_with_nodes(
            {"id": "empty"},
            {"id": "retrieval", "data": {"type": "knowledge-retrieval", "dataset_ids": ["exported:dataset-1"]}},
            {"id": "tool", "data": {"type": "tool", "credential_id": "tool-secret", "provider_id": "p"}},
            {
                "id": "agent",
                "data": {
                    "type": "agent",
                    "agent_parameters": {"tools": {"value": [{"credential_id": "agent-secret", "name": "t"}]}},
                },
            },
        )

    def test_variables_are_exported_as_given(self) -> None:
        variables = [{"name": "token", "value_type": "secret", "value": "s3cret"}]

        document = build_export_document(
            name="FAQ",
            description="",
            icon=None,
            workflow={**self._workflow(), "environment_variables": variables},
            dependencies=[],
            include_secret=False,
            export_reference=str.upper,
        )

        assert document["workflow"]["environment_variables"] == variables

    def test_a_graph_without_nodes_is_exported_as_it_is(self) -> None:
        document = build_export_document(
            name="FAQ",
            description="",
            icon=None,
            workflow={"graph": {"edges": []}, "features": {}},
            dependencies=[],
            include_secret=False,
            export_reference=str.upper,
        )

        assert document["workflow"] == {"graph": {"edges": []}, "features": {}}

    def test_the_input_workflow_is_not_changed(self) -> None:
        workflow = self._workflow()

        build_export_document(
            name="FAQ",
            description="",
            icon=None,
            workflow=workflow,
            dependencies=[],
            include_secret=False,
            export_reference=str.upper,
        )

        assert workflow == self._workflow()
