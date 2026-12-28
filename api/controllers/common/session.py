"""Controller session decorators.

`with_session` is an HTTP controller helper: it opens one SQLAlchemy session
for a Resource handler and injects it as the first argument after `self`.
Write handlers commit on success and roll back on failure. They use a regular
Session context so existing services may commit an intermediate unit and keep
using the same Session through SQLAlchemy's autobegin behavior. Pure read
handlers may opt out with `write=False`.
"""

from collections.abc import Callable
from functools import wraps
from typing import Concatenate, overload

from flask import has_app_context
from sqlalchemy.orm import Session

from core.db.session_factory import session_factory, sessionmaker_for


def _create_request_session(*, app_bound: bool) -> Session:
    """Create the HTTP request session, optionally on the active Flask app's database bind."""
    if app_bound and has_app_context():
        from extensions.ext_database import db

        try:
            request_session = db.session()
            maker = sessionmaker_for(request_session)
        except RuntimeError:
            pass
        else:
            maker.configure(expire_on_commit=False)
            return maker()
    return session_factory.create_session()


@overload
def with_session[T, **P, R](
    view: Callable[Concatenate[T, Session, P], R],
    *,
    write: bool = True,
    app_bound: bool = False,
) -> Callable[Concatenate[T, P], R]: ...


@overload
def with_session[T, **P, R](
    view: None = None,
    *,
    write: bool = True,
    app_bound: bool = False,
) -> Callable[[Callable[Concatenate[T, Session, P], R]], Callable[Concatenate[T, P], R]]: ...


def with_session[T, **P, R](
    view: Callable[Concatenate[T, Session, P], R] | None = None,
    *,
    write: bool = True,
    app_bound: bool = False,
) -> (
    Callable[Concatenate[T, P], R] | Callable[[Callable[Concatenate[T, Session, P], R]], Callable[Concatenate[T, P], R]]
):
    """Inject a request-scoped session and finalize write handlers.

    ``app_bound`` selects the active Flask app's registered database bind instead of
    the configured process-wide session factory.
    """

    def decorator(view: Callable[Concatenate[T, Session, P], R]) -> Callable[Concatenate[T, P], R]:
        @wraps(view)
        def wrapper(self: T, *args: P.args, **kwargs: P.kwargs) -> R:
            if write:
                with _create_request_session(app_bound=app_bound) as session:
                    try:
                        result = view(self, session, *args, **kwargs)
                        session.commit()
                        return result
                    except Exception:
                        session.rollback()  # guard-ignore: no-new-controller-sqlalchemy -- decorator owns rollback
                        raise

            with _create_request_session(app_bound=app_bound) as session:
                return view(self, session, *args, **kwargs)

        return wrapper

    if view is None:
        return decorator
    return decorator(view)
