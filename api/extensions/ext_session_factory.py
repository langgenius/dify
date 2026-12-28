from weakref import WeakKeyDictionary

from flask import Flask, current_app, has_app_context
from sqlalchemy.orm import Session, sessionmaker

from core.db.session_factory import configure_session_factory
from extensions.ext_database import db

_app_session_makers: WeakKeyDictionary[Flask, sessionmaker[Session]] = WeakKeyDictionary()


def init_app(app: Flask):
    with app.app_context():
        engine = db.engine
        configure_session_factory(engine)
        _app_session_makers[app] = sessionmaker(bind=engine, expire_on_commit=False)


def get_app_session_maker() -> sessionmaker[Session] | None:
    """Return the session maker bound to the active Flask app's configured engine."""
    if not has_app_context():
        return None
    app = current_app._get_current_object()  # type: ignore
    maker = _app_session_makers.get(app)
    if maker is not None:
        return maker
    try:
        engine = db.engines[None]
    except RuntimeError:
        return None
    return sessionmaker(bind=engine, expire_on_commit=False)
