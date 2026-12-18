"""Trial execution admission for handlers using a detached app reference."""

from collections.abc import Callable, Generator
from contextlib import contextmanager
from functools import wraps
from typing import Concatenate

from controllers.console.app.error import AppNotFoundError, AppUnavailableError
from controllers.console.explore.error import TrialAppFeatureDisabledError, TrialAppLimitExceeded, TrialAppNotAllowed
from extensions.ext_application_services import application_services
from libs.external_api import document_errors
from machinery.context import RequestContext
from services.app_definition_query_service import AppDefinitionUnavailableError, AppExecutionUnavailableError
from services.trial_app_access_service import (
    TrialAppRef,
    TrialAppUnavailableError,
    TrialAppUsageLimitExceededError,
)


def trial_feature_enable[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    """Gate trial execution before resolving app membership or account usage."""

    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs) -> R:
        if not application_services().recommended_app_queries.is_trial_enabled():
            raise TrialAppFeatureDisabledError()
        return view(*args, **kwargs)

    return document_errors(decorated, TrialAppFeatureDisabledError)


@contextmanager
def trial_access_errors() -> Generator[None]:
    """Keep unavailable resources private and expose trial allowance failures from reads or reservations."""
    try:
        yield
    except AppExecutionUnavailableError as error:
        raise AppNotFoundError() from error
    except AppDefinitionUnavailableError as error:
        raise AppUnavailableError() from error
    except TrialAppUnavailableError as error:
        raise TrialAppNotAllowed() from error
    except TrialAppUsageLimitExceededError as error:
        raise TrialAppLimitExceeded() from error


def get_trial_app[T, **P, R](
    view: Callable[Concatenate[T, RequestContext, TrialAppRef, P], R],
    *,
    check_usage: bool = True,
) -> Callable[Concatenate[T, RequestContext, P], R]:
    """Admit the trial app, optionally skipping generation quota for task cancellation."""

    @wraps(view)
    def decorated(self: T, request_context: RequestContext, /, *args: P.args, **kwargs: P.kwargs) -> R:
        app_id = kwargs.pop("app_id", None)
        if app_id is None:
            raise RuntimeError("The trial app admission route must provide app_id")
        with trial_access_errors():
            trial_app = application_services().trial_apps.access.get_access(
                app_id=str(app_id), account_id=request_context.account_id, check_usage=check_usage
            )
            return view(self, request_context, trial_app, *args, **kwargs)

    documented = (TrialAppNotAllowed, TrialAppLimitExceeded) if check_usage else (TrialAppNotAllowed,)
    return trial_feature_enable(document_errors(decorated, AppNotFoundError, *documented))


def get_trial_app_for_stop[T, **P, R](
    view: Callable[Concatenate[T, RequestContext, TrialAppRef, P], R],
) -> Callable[Concatenate[T, RequestContext, P], R]:
    """Keep trial access checks without requiring remaining generation quota."""
    return get_trial_app(view, check_usage=False)
