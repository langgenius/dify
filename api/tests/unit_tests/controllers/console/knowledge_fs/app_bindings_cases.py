"""Requests the App bindings routes are checked with: list, bind and unbind."""

from __future__ import annotations

from services.knowledge_fs import product_dto
from tests.helpers.unit.knowledge_fs_console_routes import RouteCase, standard_cases
from tests.unit_tests.controllers.console.knowledge_fs.route_samples import (
    BINDING_FAILURES,
    SPACE_PATH,
    bodies,
    model_answer,
    replies,
)

_SPACE_RULE = "/knowledge-fs/spaces/<string:control_space_id>"
RESOURCES: tuple[tuple[str, str], ...] = (
    ("KnowledgeFSSpaceAppBindingsApi", f"{_SPACE_RULE}/app-bindings"),
    ("KnowledgeFSSpaceAppBindingApi", f"{_SPACE_RULE}/app-bindings/<string:caller_kind>/<string:app_id>"),
)

BINDINGS = f"{SPACE_PATH}/app-bindings"

CASES: dict[str, RouteCase] = {}
_LIST = RouteCase(
    "GET",
    BINDINGS,
    engine={
        "bindings.list": model_answer(
            product_dto.KnowledgeFSAppBindingListResponse, replies("KnowledgeFSAppBindingListResponse")[0]
        )
    },
)
CASES.update(standard_cases("list", _LIST, engine_failures={"bindings.list": BINDING_FAILURES}))
for _index, _sample in enumerate(replies("KnowledgeFSAppBindingListResponse")):
    CASES[f"list/reply{_index}"] = RouteCase(
        "GET", BINDINGS, engine={"bindings.list": model_answer(product_dto.KnowledgeFSAppBindingListResponse, _sample)}
    )

_BOUND = model_answer(product_dto.KnowledgeFSAppBindingResponse, replies("KnowledgeFSAppBindingResponse")[0])
_PUT = RouteCase("PUT", BINDINGS, bodies("KnowledgeFSAppBindingPayload")[0], engine={"bindings.upsert": _BOUND})
CASES.update(
    standard_cases(
        "put",
        _PUT,
        bodies=bodies("KnowledgeFSAppBindingPayload")[1:],
        engine_failures={"bindings.upsert": BINDING_FAILURES},
    )
)
for _index, _sample in enumerate(replies("KnowledgeFSAppBindingResponse")):
    CASES[f"put/reply{_index}"] = RouteCase(
        "PUT",
        BINDINGS,
        bodies("KnowledgeFSAppBindingPayload")[0],
        engine={"bindings.upsert": model_answer(product_dto.KnowledgeFSAppBindingResponse, _sample)},
    )
for _caller_kind in ("agent", "workflow", "chat", "AGENT", ""):
    CASES[f"put/kind/{_caller_kind or 'blank'}"] = RouteCase(
        "PUT", BINDINGS, {"app_id": "app-1", "caller_kind": _caller_kind}, engine={"bindings.upsert": _BOUND}
    )

for _caller_kind in ("agent", "workflow", "chat", "AGENT"):
    _delete = RouteCase("DELETE", f"{BINDINGS}/{_caller_kind}/app-1")
    CASES.update(
        standard_cases(f"delete/{_caller_kind}", _delete, engine_failures={"bindings.revoke": BINDING_FAILURES})
    )
CASES["delete/long_app"] = RouteCase("DELETE", f"{BINDINGS}/agent/{'a' * 300}")
