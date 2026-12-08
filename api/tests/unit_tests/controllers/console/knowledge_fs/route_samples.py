"""Sample request bodies and KnowledgeFS replies shared by the console route case tables.

``fixtures/knowledge_fs_wire_samples.json`` holds, per wire model, a full camelCase sample, a full
snake_case sample and a minimal sample. Engine failures name each error a local engine can raise.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path

from pydantic import BaseModel, JsonValue, ValidationError

from services.knowledge_fs import product_dto
from services.knowledge_fs.app_binding_management import KnowledgeFSAppBindingManagementError
from services.knowledge_fs.control_plane_service import KnowledgeFSControlPlaneInvariantError
from services.knowledge_fs.control_space_commands import KnowledgeFSControlSpaceIntentConflictError
from services.knowledge_fs.control_space_lifecycle import (
    KnowledgeFSControlSpaceNotFoundError,
    KnowledgeFSControlSpaceVersionConflictError,
)
from services.knowledge_fs.errors import KnowledgeFSOperationUnavailableError
from services.knowledge_fs.product_authorization import KnowledgeFSProductNotFoundError
from services.knowledge_fs.product_dto import KnowledgeFSAppBindingPayload
from services.knowledge_fs.space_tag_service import KnowledgeFSSpaceTagValidationError

_SAMPLES: dict[str, dict[str, list[JsonValue]]] = json.loads(
    (Path(__file__).parent / "fixtures" / "knowledge_fs_wire_samples.json").read_text()
)
SPACE = "11111111-1111-1111-1111-111111111111"
SPACE_PATH = f"/console/api/knowledge-fs/spaces/{SPACE}"


def bodies(model: str) -> list[JsonValue]:
    return _SAMPLES["bodies"][model]


def replies(model: str) -> list[JsonValue]:
    return _SAMPLES["replies"][model]


def _validation_error() -> Exception:
    try:
        KnowledgeFSAppBindingPayload.model_validate({})
    except ValidationError as error:
        return error
    return RuntimeError("an empty binding payload validated")


COMMON_FAILURES: dict[str, Callable[[], object]] = {
    "not_found": lambda: KnowledgeFSProductNotFoundError("missing"),
    "permission": lambda: PermissionError("no"),
    "invariant": lambda: KnowledgeFSControlPlaneInvariantError("bad"),
    "unavailable": lambda: KnowledgeFSOperationUnavailableError("down"),
    "validation": _validation_error,
}
COMMAND_FAILURES: dict[str, Callable[[], object]] = {
    **COMMON_FAILURES,
    "conflict": lambda: KnowledgeFSControlSpaceIntentConflictError("reused"),
    "lifecycle_missing": lambda: KnowledgeFSControlSpaceNotFoundError("gone"),
    "lifecycle_version": lambda: KnowledgeFSControlSpaceVersionConflictError("moved"),
}
TAG_FAILURES: dict[str, Callable[[], object]] = {
    **COMMON_FAILURES,
    "tags": lambda: KnowledgeFSSpaceTagValidationError("tag 'x' is unknown"),
}
BINDING_FAILURES: dict[str, Callable[[], object]] = {
    **COMMON_FAILURES,
    "binding": lambda: KnowledgeFSAppBindingManagementError("binding refused"),
}


_WRONG_TYPE: dict[type, JsonValue] = {str: 7, int: "x", float: "x", bool: "yes", list: "x", dict: ["x"]}


def reply_mutations(reply: JsonValue) -> dict[str, JsonValue]:
    """Damaged copies of a sample reply: each top-level field dropped, nulled and of the wrong type,
    plus replies that are not an object at all."""
    mutated: dict[str, JsonValue] = {"null": None, "list": [], "text": "x", "empty": {}}
    if isinstance(reply, dict):
        for key, value in reply.items():
            mutated[f"{key}:drop"] = {k: v for k, v in reply.items() if k != key}
            mutated[f"{key}:null"] = {**reply, key: None}
            mutated[f"{key}:wrong"] = {**reply, key: _WRONG_TYPE.get(type(value), {"a": 1})}
    return mutated


def model_answer(model: str, sample: JsonValue) -> Callable[[], object]:
    """An engine answer: ``sample`` parsed as the named product model, fresh on every call."""
    model_class: type[BaseModel] = getattr(product_dto, model)
    return lambda: model_class.model_validate(sample)


def models_answer(model: str) -> Callable[[], object]:
    """An engine answer: every recorded sample of the named product model, as a list."""
    model_class: type[BaseModel] = getattr(product_dto, model)
    return lambda: [model_class.model_validate(sample) for sample in replies(model)]
