"""Admission shared by the console KnowledgeFS routes.

Every route answers 404 while Agent Knowledge Base is switched off for the deployment, after the
caller is signed in, and reports a request that does not match its model as the KnowledgeFS
``invalid request`` error the console clients already handle.
"""

from collections.abc import Callable, Sequence
from functools import wraps
from typing import Concatenate

from flask import Response, request
from pydantic import BaseModel, ValidationError

from controllers.common.rbac import RBACCheck
from controllers.console import console_ns
from controllers.console.flask_admission import console_account_admission
from controllers.console.knowledge_fs.error import KnowledgeFSDisabledHTTPError, KnowledgeFSInvalidRequestHTTPError
from machinery.context import RequestContext
from services.knowledge_fs.feature_service import get_knowledge_fs_features

_KNOWLEDGE_BILLING_RATE_LIMIT = "knowledge"


def knowledge_fs_admission[T, **P, R](
    *,
    billing_rate_limit: bool = False,
    rbac_checks: Sequence[RBACCheck] | None = None,
) -> Callable[
    [Callable[Concatenate[T, RequestContext, P], R]],
    Callable[Concatenate[T, P], R | Response],
]:
    """Admit a signed-in workspace member to a KnowledgeFS route and inject the ``RequestContext``."""
    admission = console_account_admission(
        billing_rate_limit=_KNOWLEDGE_BILLING_RATE_LIMIT if billing_rate_limit else None,
        rbac_checks=rbac_checks,
    )

    def decorator(
        view: Callable[Concatenate[T, RequestContext, P], R],
    ) -> Callable[Concatenate[T, P], R | Response]:
        @wraps(view)
        def enabled_only(self: T, request_context: RequestContext, /, *args: P.args, **kwargs: P.kwargs) -> R:
            if not get_knowledge_fs_features().enabled:
                raise KnowledgeFSDisabledHTTPError()
            return view(self, request_context, *args, **kwargs)

        return admission(enabled_only)

    return decorator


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
