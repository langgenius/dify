"""Request checks shared by the console KnowledgeFS routes.

Every route answers 404 while Agent Knowledge Base is switched off for the deployment, after the
caller is signed in, and reports a request that does not match its model as the KnowledgeFS
``invalid request`` error the console clients already handle.
"""

from collections.abc import Callable
from functools import wraps
from typing import Concatenate

from flask import request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from controllers.console import console_ns
from controllers.console.knowledge_fs.error import KnowledgeFSDisabledHTTPError, KnowledgeFSInvalidRequestHTTPError
from machinery.context import RequestContext
from services.knowledge_fs.feature_service import get_knowledge_fs_features

_IDEMPOTENCY_HEADER = "Idempotency-Key"

# How a route that takes the idempotency header documents it.
KNOWLEDGE_FS_IDEMPOTENCY_HEADER_PARAMS = {
    _IDEMPOTENCY_HEADER: {
        "description": "Stable key used to make the mutation safe to retry",
        "in": "header",
        "maxLength": 255,
        "minLength": 8,
        "required": True,
        "type": "string",
    }
}


class _IdempotencyHeader(BaseModel):
    idempotency_key: str = Field(min_length=8, max_length=255)

    model_config = ConfigDict(extra="forbid")

    @field_validator("idempotency_key")
    @classmethod
    def validate_header_value(cls, value: str) -> str:
        if value != value.strip() or any(ord(character) < 32 or ord(character) > 126 for character in value):
            raise ValueError("Idempotency-Key must use ASCII without surrounding whitespace or control characters")
        return value


def knowledge_fs_enabled[T, **P, R](
    view: Callable[Concatenate[T, RequestContext, P], R],
) -> Callable[Concatenate[T, RequestContext, P], R]:
    """Answer 404 while Agent Knowledge Base is switched off; goes right under the account admission."""

    @wraps(view)
    def enabled_only(self: T, request_context: RequestContext, /, *args: P.args, **kwargs: P.kwargs) -> R:
        if not get_knowledge_fs_features().enabled:
            raise KnowledgeFSDisabledHTTPError()
        return view(self, request_context, *args, **kwargs)

    return enabled_only


def knowledge_fs_enabled_for_capability[T, **P, R](
    view: Callable[Concatenate[T, P], R],
) -> Callable[Concatenate[T, P], R]:
    """Answer 404 while Agent Knowledge Base is switched off, on routes a capability token admits."""

    @wraps(view)
    def enabled_only(self: T, /, *args: P.args, **kwargs: P.kwargs) -> R:
        if not get_knowledge_fs_features().enabled:
            raise KnowledgeFSDisabledHTTPError()
        return view(self, *args, **kwargs)

    return enabled_only


def knowledge_fs_validate[T, M: BaseModel, **P, R](
    model: type[M],
) -> Callable[
    [Callable[Concatenate[T, M, P], R]],
    Callable[Concatenate[T, P], R],
]:
    """Validate the query string of a GET, or the JSON body otherwise, and inject the model after ``self``."""

    def decorator(view: Callable[Concatenate[T, M, P], R]) -> Callable[Concatenate[T, P], R]:
        @wraps(view)
        def validated(self: T, /, *args: P.args, **kwargs: P.kwargs) -> R:
            raw = request.args.to_dict() if request.method == "GET" else console_ns.payload or {}
            try:
                parsed = model.model_validate(raw)
            except ValidationError as error:
                raise KnowledgeFSInvalidRequestHTTPError() from error
            return view(self, parsed, *args, **kwargs)

        return validated

    return decorator


def knowledge_fs_idempotency_key() -> str:
    """Return the request's ``Idempotency-Key`` header: 8 to 255 printable ASCII characters, untrimmed.

    A missing or malformed header is the KnowledgeFS ``invalid request`` error.
    """
    try:
        return _IdempotencyHeader.model_validate(
            {"idempotency_key": request.headers.get(_IDEMPOTENCY_HEADER)}
        ).idempotency_key
    except ValidationError as error:
        raise KnowledgeFSInvalidRequestHTTPError() from error


def knowledge_fs_query[M: BaseModel](model: type[M]) -> M:
    """Validate the query string against ``model``, for routes whose method is not GET.

    A query string that does not match is the KnowledgeFS ``invalid request`` error.
    """
    try:
        return model.model_validate(request.args.to_dict())
    except ValidationError as error:
        raise KnowledgeFSInvalidRequestHTTPError() from error


def knowledge_fs_body[M: BaseModel](model: type[M]) -> M:
    """Validate the JSON body against ``model``, for routes that check other request parts before it.

    A body that does not match is the KnowledgeFS ``invalid request`` error.
    """
    try:
        return model.model_validate(console_ns.payload or {})
    except ValidationError as error:
        raise KnowledgeFSInvalidRequestHTTPError() from error
