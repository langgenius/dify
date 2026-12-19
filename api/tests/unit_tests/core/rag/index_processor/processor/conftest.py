from contextlib import AbstractContextManager, nullcontext

import pytest


class _FakeFlaskApp:
    def app_context(self) -> AbstractContextManager[None]:
        return nullcontext()


@pytest.fixture
def fake_flask_app() -> _FakeFlaskApp:
    return _FakeFlaskApp()
