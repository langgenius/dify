"""Locate the model selections a persisted workflow graph depends on.

The workflow canvas serializes node configuration as untyped JSON, so the only
reliable place to enumerate model usage is a reader that knows every node
schema that may carry a model selection. This module owns that interpretation
for the model-usage inventory; keeping it pure lets the API layer reuse it
without importing the execution runtime, and lets tests pin the accepted
shapes.

Invariants preserved by :func:`extract_model_references`:

- Every reference names a non-empty provider and model. A node whose model
  selection is missing, malformed, or resolved dynamically without a declared
  default contributes no reference instead of a guessed one.
- A reference is reported once per ``(node, kind)`` pair. The same model may
  legitimately appear twice on one node (for example a knowledge-retrieval
  node's metadata model and reranking model); those are distinct references
  because fixing one does not fix the other.
- Provider identifiers are canonical plugin identifiers. Legacy graphs may
  store a bare provider name (``openai``), which is rewritten to the
  equivalent ``langgenius/openai/openai`` form so one model never splits into
  two inventory rows.
- Extraction is pure: it reads its arguments only, and never mutates the graph
  or environment-variable mappings supplied by the caller.

App types without a workflow graph (chat, completion, and the legacy Agent app)
store their model in ``app_model_configs.model`` instead of a node.
:func:`extract_app_model_reference` reads that payload with the same validation
rules, so those apps report one LLM reference to the app's model setting rather
than disappearing from the inventory.
"""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

#: Node types whose ``data.model`` field holds an LLM selection. The question
#: classifier and parameter extractor share the LLM node's schema.
LLM_NODE_TYPES = frozenset({"llm", "question-classifier", "parameter-extractor"})

#: Node identity reported for a model an app-level configuration selects. Such
#: an app has no canvas node to edit; the operator changes the app's model
#: setting, so the inventory names that surface instead of inventing a node.
APP_MODEL_NODE_ID = "app-model"

#: Node type whose ``data.agent_parameters`` may declare a model-selector
#: parameter. The new Dify Agent node (``agent`` with ``version == "2"``)
#: binds a roster Agent instead and carries no model, so it is not listed.
AGENT_NODE_TYPE = "agent"

#: Node types whose retrieval configuration may embed distinct models. The v2
#: node keeps its reranking and metadata selections at the top level of ``data``
#: instead of nesting them under a retrieval configuration.
KNOWLEDGE_RETRIEVAL_NODE_TYPE = "knowledge-retrieval"
KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE = "knowledge-retrieval-v2"
KNOWLEDGE_RETRIEVAL_NODE_TYPES = frozenset({KNOWLEDGE_RETRIEVAL_NODE_TYPE, KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE})

#: ``environment_variables`` entries tagged with this value type hold a model
#: selection rather than a plain object.
LLM_ENVIRONMENT_VARIABLE_VALUE_TYPE = "llm"

#: Retrieval mode in which the stored reranking model is the one that runs.
_RERANKING_MODEL_MODE = "reranking_model"

#: Bare provider names from pre-plugin graphs: ``[a-z0-9_-]+``.
_LEGACY_PROVIDER_NAME = re.compile(r"[a-z0-9_-]+")


class ModelReferenceType(StrEnum):
    """The model runtime a reference belongs to."""

    LLM = "llm"
    RERANK = "rerank"


class ModelReferenceKind(StrEnum):
    """Why the workflow needs the referenced model.

    The kind tells an operator which editor field to open when replacing a
    discontinued model. Node types alone are not enough: one knowledge-retrieval
    node can hold a query model, a metadata model, and a reranking model.
    """

    LLM = "llm"
    AGENT = "agent"
    METADATA = "metadata"
    RERANK = "rerank"


@dataclass(frozen=True, slots=True)
class ModelReference:
    """One model selection stored in one workflow node.

    ``node_id`` and ``node_type`` identify the editor node that must be changed.
    ``node_title`` is the human label captured with the graph and may be empty
    for graphs written before titles were required. ``dynamic`` is true when the
    node reads its model from a workflow environment variable, which means the
    runtime value can differ from the default recorded here.
    """

    provider: str
    model: str
    mode: str | None
    model_type: ModelReferenceType
    kind: ModelReferenceKind
    node_id: str
    node_title: str
    node_type: str
    dynamic: bool


@dataclass(frozen=True, slots=True)
class _ModelSelection:
    """A validated provider/model pair with an optional LLM mode."""

    provider: str
    model: str
    mode: str | None


def canonical_provider_id(provider: str) -> str:
    """Return the plugin-style identifier for a provider stored in a graph.

    Pre-plugin graphs may store ``openai`` where current graphs store
    ``langgenius/openai/openai``. Rewriting the bare form keeps both spellings
    of one provider from becoming separate inventory rows.

    Precondition: ``provider`` is the raw value read from a graph or workflow
    environment variable.
    Postcondition: a non-empty string is returned. Values that already contain
    ``/`` and values that cannot be a plugin provider name are returned
    stripped and otherwise unchanged, so an unexpected provider is still
    reported instead of dropped.
    """

    stripped = provider.strip()
    if "/" in stripped:
        return stripped
    if _LEGACY_PROVIDER_NAME.fullmatch(stripped):
        return f"langgenius/{stripped}/{stripped}"
    return stripped


def extract_model_references(
    graph: Mapping[str, Any],
    environment_variables: Mapping[str, Any],
) -> tuple[ModelReference, ...]:
    """Collect every model selection a workflow graph depends on.

    ``graph`` is the decoded ``workflows.graph`` payload; ``environment_variables``
    is the decoded ``workflows.environment_variables`` mapping keyed by variable
    name. Entries whose ``value_type`` is not ``"llm"`` are ignored, as are
    entries whose value cannot be read as a model selection.

    Precondition: both arguments are decoded JSON objects. No validation beyond
    shape checks is required of callers, because persisted graphs are trusted
    database state that may still carry legacy shapes.
    Postcondition: the returned references preserve node order, are immutable,
    and satisfy the module invariants. The function raises nothing for malformed
    nodes; it skips the parts it cannot interpret.
    """

    declared_models = _declared_environment_models(environment_variables)
    return tuple(reference for node in _nodes(graph) for reference in _node_model_references(node, declared_models))


def extract_app_model_reference(model_config: Mapping[str, Any]) -> ModelReference | None:
    """Return the model an app-level configuration selects, if it names one.

    ``model_config`` is the decoded ``app_model_configs.model`` payload of a
    chat, completion, or legacy Agent app. Those app types have no workflow
    graph, so their model selection lives on the app configuration and takes
    effect as soon as it is saved.

    Precondition: ``model_config`` is a decoded JSON object; an empty mapping is
    accepted and represents an app that never chose a model.
    Postcondition: a single LLM reference whose node identity is
    :data:`APP_MODEL_NODE_ID` is returned, or ``None`` when the payload does not
    name both a provider and a model. The function raises nothing for malformed
    payloads.
    """

    selection = _model_selection(model_config)
    if selection is None:
        return None
    return ModelReference(
        provider=selection.provider,
        model=selection.model,
        mode=selection.mode,
        model_type=ModelReferenceType.LLM,
        kind=ModelReferenceKind.LLM,
        node_id=APP_MODEL_NODE_ID,
        node_title="",
        node_type=APP_MODEL_NODE_ID,
        dynamic=False,
    )


def _nodes(graph: Mapping[str, Any]) -> Iterator[Mapping[str, Any]]:
    """Yield the node mappings of a graph, ignoring anything else.

    Iteration and loop child nodes share the root ``nodes`` array in this
    schema, so one pass covers nested editors as well.
    """

    nodes = graph.get("nodes")
    if not isinstance(nodes, Sequence) or isinstance(nodes, str | bytes):
        return
    for node in nodes:
        if isinstance(node, Mapping):
            yield node


def _declared_environment_models(environment_variables: Mapping[str, Any]) -> dict[str, _ModelSelection]:
    """Index the model selections declared by workflow environment variables."""

    return {
        name: selection
        for name, variable in environment_variables.items()
        if isinstance(name, str)
        and isinstance(variable, Mapping)
        and variable.get("value_type") == LLM_ENVIRONMENT_VARIABLE_VALUE_TYPE
        and (selection := _model_selection(variable.get("value"))) is not None
    }


def _node_model_references(
    node: Mapping[str, Any],
    declared_models: Mapping[str, _ModelSelection],
) -> tuple[ModelReference, ...]:
    """Return the model references declared by one node mapping."""

    node_id = _text(node.get("id"))
    data = node.get("data")
    if node_id is None or not isinstance(data, Mapping):
        return ()
    node_type = _text(data.get("type")) or ""
    node_title = _text(data.get("title")) or ""

    if node_type in LLM_NODE_TYPES:
        return _llm_node_references(data, declared_models, node_id, node_title, node_type)
    if node_type == AGENT_NODE_TYPE:
        return _agent_node_references(data, node_id, node_title, node_type)
    if node_type in KNOWLEDGE_RETRIEVAL_NODE_TYPES:
        return _knowledge_retrieval_node_references(data, node_id, node_title, node_type)
    return ()


def _llm_node_references(
    data: Mapping[str, Any],
    declared_models: Mapping[str, _ModelSelection],
    node_id: str,
    node_title: str,
    node_type: str,
) -> tuple[ModelReference, ...]:
    """Return the model of an LLM-shaped node.

    The node may delegate its model to an environment variable through
    ``model_selector``. When that variable declares a model, the declared
    selection is reported and flagged dynamic, because the runtime value can be
    overridden per environment. When the variable is missing or unreadable, the
    node's own ``model`` field is reported instead: it is what the editor shows,
    and dropping it would hide a broken node from the inventory.
    """

    selector = _environment_selector(data.get("model_selector"))
    selection = declared_models.get(selector) if selector is not None else None
    selection = selection or _model_selection(data.get("model"))
    reference = _reference(
        selection,
        model_type=ModelReferenceType.LLM,
        kind=ModelReferenceKind.LLM,
        node_id=node_id,
        node_title=node_title,
        node_type=node_type,
        dynamic=selector is not None,
    )
    return (reference,) if reference is not None else ()


def _agent_node_references(
    data: Mapping[str, Any],
    node_id: str,
    node_title: str,
    node_type: str,
) -> tuple[ModelReference, ...]:
    """Return model-selector values stored in an Agent node's strategy parameters.

    Strategy parameters are declared by the installed plugin, so the node
    payload cannot say which parameter is the model. A parameter value carrying
    ``provider`` and ``model`` keys is the model-selector shape; other value
    shapes are left alone.
    """

    parameters = data.get("agent_parameters")
    if not isinstance(parameters, Mapping):
        return ()
    return tuple(
        reference
        for parameter in parameters.values()
        if isinstance(parameter, Mapping)
        for reference in _agent_parameter_references(parameter.get("value"), node_id, node_title, node_type)
    )


def _agent_parameter_references(
    value: object,
    node_id: str,
    node_title: str,
    node_type: str,
) -> tuple[ModelReference, ...]:
    """Return the model reference declared by one Agent parameter value."""

    agent_selection = _agent_model_selection(value)
    reference = _reference(
        agent_selection,
        model_type=ModelReferenceType.LLM,
        kind=ModelReferenceKind.AGENT,
        node_id=node_id,
        node_title=node_title,
        node_type=node_type,
        dynamic=False,
    )
    return (reference,) if reference is not None else ()


def _knowledge_retrieval_node_references(
    data: Mapping[str, Any],
    node_id: str,
    node_title: str,
    node_type: str,
) -> tuple[ModelReference, ...]:
    """Return the query, metadata-filter, and reranking models of one node.

    Exactly the fields present produce references: a single-retrieval node has
    no reranking model, and metadata filtering may be disabled. The v2 node
    stores its reranking and metadata selections directly on ``data``; the v1
    node nests the query and reranking selections in their retrieval
    configurations.
    """

    metadata_reference = (
        _direct_model_reference(
            data.get("metadata_model_config"),
            ModelReferenceKind.METADATA,
            ModelReferenceType.LLM,
            node_id,
            node_title,
            node_type,
        )
        if _metadata_filtering_enabled(data)
        else ()
    )
    if node_type == KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE:
        reranking_reference = _direct_model_reference(
            data.get("reranking_model"),
            ModelReferenceKind.RERANK,
            ModelReferenceType.RERANK,
            node_id,
            node_title,
            node_type,
        )
        return metadata_reference + reranking_reference
    return (
        _single_retrieval_references(data, node_id, node_title, node_type)
        + metadata_reference
        + _reranking_references(data, node_id, node_title, node_type)
    )


def _metadata_filtering_enabled(data: Mapping[str, Any]) -> bool:
    """Return whether the node asks a model to generate metadata filter conditions.

    The editor keeps ``metadata_model_config`` when metadata filtering is
    switched off, so the stored configuration alone does not prove that the
    model runs. Only ``automatic`` filtering calls the model; ``manual`` and
    ``disabled`` do not.
    """

    return data.get("metadata_filtering_mode") == "automatic"


def _single_retrieval_references(
    data: Mapping[str, Any],
    node_id: str,
    node_title: str,
    node_type: str,
) -> tuple[ModelReference, ...]:
    """Return the single-retrieval model, which only a single-mode node runs.

    A node switched to multiple retrieval keeps the old single-retrieval
    configuration in its payload; reporting that stale selection would tell an
    operator to replace a model the node no longer calls.
    """

    if data.get("retrieval_mode") == "multiple":
        return ()
    return _nested_model_reference(
        data.get("single_retrieval_config"),
        ModelReferenceKind.LLM,
        ModelReferenceType.LLM,
        node_id,
        node_title,
        node_type,
    )


def _direct_model_reference(
    selection: object,
    kind: ModelReferenceKind,
    model_type: ModelReferenceType,
    node_id: str,
    node_title: str,
    node_type: str,
) -> tuple[ModelReference, ...]:
    """Return a reference for a model selection stored directly on the node data."""

    reference = _reference(
        _model_selection(selection),
        model_type=model_type,
        kind=kind,
        node_id=node_id,
        node_title=node_title,
        node_type=node_type,
        dynamic=False,
    )
    return (reference,) if reference is not None else ()


def _nested_model_reference(
    config: object,
    kind: ModelReferenceKind,
    model_type: ModelReferenceType,
    node_id: str,
    node_title: str,
    node_type: str,
) -> tuple[ModelReference, ...]:
    """Return the model nested under a knowledge-retrieval ``config.model`` field."""

    selection = _model_selection(config.get("model")) if isinstance(config, Mapping) else None
    reference = _reference(
        selection,
        model_type=model_type,
        kind=kind,
        node_id=node_id,
        node_title=node_title,
        node_type=node_type,
        dynamic=False,
    )
    return (reference,) if reference is not None else ()


def _reranking_references(
    data: Mapping[str, Any],
    node_id: str,
    node_title: str,
    node_type: str,
) -> tuple[ModelReference, ...]:
    """Return the reranking model of a knowledge-retrieval node, when configured."""

    multiple = data.get("multiple_retrieval_config")
    if not isinstance(multiple, Mapping):
        return ()
    if multiple.get("reranking_mode", _RERANKING_MODEL_MODE) != _RERANKING_MODEL_MODE:
        return ()
    if multiple.get("reranking_enable", True) is False:
        return ()
    selection = _model_selection(multiple.get("reranking_model"))
    reference = _reference(
        selection,
        model_type=ModelReferenceType.RERANK,
        kind=ModelReferenceKind.RERANK,
        node_id=node_id,
        node_title=node_title,
        node_type=node_type,
        dynamic=False,
    )
    return (reference,) if reference is not None else ()


def _reference(
    selection: _ModelSelection | None,
    *,
    model_type: ModelReferenceType,
    kind: ModelReferenceKind,
    node_id: str,
    node_title: str,
    node_type: str,
    dynamic: bool,
) -> ModelReference | None:
    """Build a reference from a validated selection, or ``None`` when absent."""

    if selection is None:
        return None
    return ModelReference(
        provider=selection.provider,
        model=selection.model,
        mode=selection.mode,
        model_type=model_type,
        kind=kind,
        node_id=node_id,
        node_title=node_title,
        node_type=node_type,
        dynamic=dynamic,
    )


def _model_selection(value: object) -> _ModelSelection | None:
    """Read a ``{provider, name|model, mode?}`` mapping as a validated selection.

    Node-level selections name the model with ``name``; Agent parameter values
    and reranking selections name it with ``model``. Both spellings are accepted
    because both appear in persisted graphs.
    """

    if not isinstance(value, Mapping):
        return None
    provider = _text(value.get("provider"))
    model = _text(value.get("name")) or _text(value.get("model"))
    mode = _text(value.get("mode"))
    if provider is None or model is None:
        return None
    return _ModelSelection(provider=canonical_provider_id(provider), model=model, mode=mode)


def _agent_model_selection(value: object) -> _ModelSelection | None:
    """Read an Agent model-selector value, rejecting other parameter shapes.

    Agent parameter values are heterogeneous. A value is treated as a model
    selector only when it carries the Agent model payload's ``model_type`` tag
    (``llm``) or omits the tag entirely while still naming ``provider`` and
    ``model``.
    """

    if not isinstance(value, Mapping):
        return None
    model_type = value.get("model_type")
    if model_type is not None and model_type != ModelReferenceType.LLM:
        return None
    selection = _model_selection(value)
    return selection if selection is not None and "model" in value else None


def _environment_selector(value: object) -> str | None:
    """Return the variable name of an ``["env", "<name>"]`` selector.

    Selectors for other namespaces (for example a legacy snippet's
    ``["start", "MODEL"]``) are not environment-variable references and are
    ignored.
    """

    if (
        isinstance(value, Sequence)
        and not isinstance(value, str | bytes)
        and len(value) == 2
        and value[0] == "env"
        and isinstance(value[1], str)
        and value[1]
    ):
        return value[1]
    return None


def _text(value: object) -> str | None:
    """Return a non-empty stripped string, or ``None`` for any other value."""

    if isinstance(value, str) and value.strip():
        return value.strip()
    return None
