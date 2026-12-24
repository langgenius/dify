"""``UploadPart``: a file part as a Pydantic type, so request models stay the single
source of truth for files too. Validates to a werkzeug ``FileStorage`` at runtime and
renders as ``{"type": "string", "format": "binary"}`` in JSON Schema (the OpenAPI file
convention the CLI's bind derivation keys on).

``file_fields`` reads that convention back off a model: the body fields a multipart
request may carry file parts for. The catalog's ``bind`` and the request parser agree
by construction because both ask this one question. A field that needs its own limits, or
takes a whole folder, says so with ``UploadLimits``. ``describe_multipart_bodies`` asks
it of the exported OpenAPI document, so the contract advertises the multipart form
``_multipart.py`` accepts.
"""

from __future__ import annotations

import mimetypes
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Final

from pydantic import BaseModel, GetCoreSchemaHandler, GetJsonSchemaHandler
from pydantic.json_schema import JsonSchemaValue
from pydantic_core import core_schema
from werkzeug.datastructures import FileStorage

_UNKNOWN_MEDIA_TYPE: Final = "application/octet-stream"


def media_type(filename: str, sent: str | None = None) -> str:
    """The type a client sent for a file, or the one its name says when the client sent none or only "some bytes"."""
    if sent and sent != _UNKNOWN_MEDIA_TYPE:
        return sent
    guessed, compression = mimetypes.guess_file_type(filename)
    # The type is that of the file inside: photo.png.gz is no image.
    return guessed if guessed and not compression else _UNKNOWN_MEDIA_TYPE


class _UploadPartType:
    @classmethod
    def __get_pydantic_core_schema__(cls, source: Any, handler: GetCoreSchemaHandler) -> core_schema.CoreSchema:
        return core_schema.is_instance_schema(FileStorage)

    @classmethod
    def __get_pydantic_json_schema__(
        cls, schema: core_schema.CoreSchema, handler: GetJsonSchemaHandler
    ) -> JsonSchemaValue:
        return {"type": "string", "format": "binary"}


UploadPart = Annotated[FileStorage, _UploadPartType()]
UploadParts = dict[str, UploadPart | list[UploadPart]]


@dataclass(frozen=True, slots=True, kw_only=True)
class UploadLimits:
    """What one file field takes in a request, read again at every request. Put it in the field's ``Annotated``.

    ``folder`` says that a mapping of file parts is one folder, its keys the paths; without it they are names.
    """

    max_files: Callable[[], int]
    max_bytes: Callable[[], int]
    folder: bool = False


def is_binary_leaf(node: Mapping[str, Any]) -> bool:
    """Postcondition: True for the schema of one file part, ``{"type": "string", "format": "binary"}``."""
    if node.get("type") != "string":
        return False
    return node.get("format") == "binary"


def has_binary_leaf(node: Any) -> bool:
    if isinstance(node, list):
        return any(has_binary_leaf(item) for item in node)
    if not isinstance(node, Mapping):
        return False
    if is_binary_leaf(node):
        return True
    return any(has_binary_leaf(value) for value in node.values())


def file_fields(model: type[BaseModel]) -> frozenset[str]:
    schema = model.model_json_schema()
    return frozenset(name for name, prop in schema.get("properties", {}).items() if has_binary_leaf(prop))


def is_part_mapping(node: Mapping[str, Any]) -> bool:
    """Postcondition: True for the schema of a mapping of file parts, which one folder may fill."""
    if node.get("type") != "object":
        return False
    return has_binary_leaf(node.get("additionalProperties"))


def folder_fields(model: type[BaseModel]) -> frozenset[str]:
    """Postcondition: the body fields that are a mapping of file parts, or may be one, so a folder may fill them."""
    schema = model.model_json_schema()
    return frozenset(
        name
        for name, prop in schema.get("properties", {}).items()
        if any(is_part_mapping(option) for option in (prop, *prop.get(_ANY_OF, ())))
    )


def upload_limits(model: type[BaseModel] | None) -> UploadLimits | None:
    """Postcondition: the limits the model's file field declares, None when it declares none. Raises ``TypeError``
    unless that field is the model's only file field, and a mapping of file parts when it takes a folder."""
    if model is None:
        return None
    declared = {
        name: limits
        for name, field in model.model_fields.items()
        for limits in field.metadata
        if isinstance(limits, UploadLimits)
    }
    if not declared:
        return None
    if declared.keys() != file_fields(model):
        raise TypeError(f"{model.__name__}: a file field with limits must be the only file field")
    [(name, limits)] = declared.items()
    if limits.folder and name not in folder_fields(model):
        raise TypeError(f"{model.__name__}.{name}: a folder needs a mapping of file parts")
    return limits


_ANY_OF: Final = "anyOf"
_JSON_MEDIA: Final = "application/json"
_MULTIPART_MEDIA: Final = "multipart/form-data"


def _schemas_of(document: Mapping[str, Any]) -> Mapping[str, Any]:
    return document.get("definitions") or document.get("components", {}).get("schemas", {})


def describe_multipart_bodies(document: dict[str, Any]) -> dict[str, Any]:
    """Add ``multipart/form-data`` to every request body whose schema carries file fields.

    Flask-RESTX documents a Pydantic body as JSON only. On this surface a body with
    ``UploadPart`` fields is also accepted as multipart: file fields as file parts, every
    other field as JSON text under its own part name. A body of nothing but files is
    multipart only, since JSON cannot carry it at all.
    """
    schemas = _schemas_of(document)
    for item in document.get("paths", {}).values():
        for operation in item.values():
            if not isinstance(operation, Mapping):
                continue
            content: dict[str, Any] = operation.get("requestBody", {}).get("content", {})
            json_media = content.get(_JSON_MEDIA)
            if not json_media:
                continue
            schema = schemas.get(json_media.get("schema", {}).get("$ref", "").rsplit("/", 1)[-1], {})
            properties = schema.get("properties", {})
            files = {name for name, prop in properties.items() if has_binary_leaf(prop)}
            if not files:
                continue
            multipart: dict[str, Any] = {"schema": dict(json_media["schema"])}
            encoding = {name: {"contentType": _JSON_MEDIA} for name in properties if name not in files}
            if encoding:
                multipart["encoding"] = encoding
            else:
                del content[_JSON_MEDIA]
            content[_MULTIPART_MEDIA] = multipart
    return document


__all__ = [
    "UploadLimits",
    "UploadPart",
    "UploadParts",
    "describe_multipart_bodies",
    "file_fields",
    "folder_fields",
    "has_binary_leaf",
    "is_binary_leaf",
    "is_part_mapping",
    "upload_limits",
]
