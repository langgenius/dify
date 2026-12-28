from weakref import WeakKeyDictionary

from flask import Flask, current_app, has_app_context
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from core.db.session_factory import configure_session_factory

_app_session_makers: WeakKeyDictionary[Flask, sessionmaker[Session]] = WeakKeyDictionary()


def resolve_app_engine(app: Flask) -> Engine:
    """Return the default engine registered on the Flask app by Flask-SQLAlchemy."""
    with app.app_context():
        engine = app.extensions["sqlalchemy"].engines[None]
    if not isinstance(engine, Engine):
        raise RuntimeError("Flask app has no default SQLAlchemy engine")
    return engine


def init_app(app: Flask, *, engine: Engine):
    configure_session_factory(engine)
    _app_session_makers[app] = sessionmaker(bind=engine, expire_on_commit=False)


def get_app_session_maker() -> sessionmaker[Session] | None:
    """Return the session maker registered for the active Flask app by ``init_app``."""
    if not has_app_context():
        return None
    app = current_app._get_current_object()  # type: ignore
    return _app_session_makers.get(app)
