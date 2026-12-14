"""Requests the Space members routes are checked with: permissions, members and external access."""

from __future__ import annotations

from pydantic import BaseModel, JsonValue

from services.knowledge_fs import product_dto
from tests.helpers.unit.knowledge_fs_console_routes import RouteCase, standard_cases
from tests.unit_tests.controllers.console.knowledge_fs.route_samples import (
    COMMON_FAILURES,
    SPACE_PATH,
    bodies,
    model_answer,
    replies,
)

_SPACE_RULE = "/knowledge-fs/spaces/<string:control_space_id>"
RESOURCES: tuple[tuple[str, str], ...] = (
    ("KnowledgeFSSpacePermissionsApi", f"{_SPACE_RULE}/permissions"),
    ("KnowledgeFSSpaceMembersApi", f"{_SPACE_RULE}/members"),
    ("KnowledgeFSSpaceExternalAccessApi", f"{_SPACE_RULE}/external-access"),
)

# name, method, path, request body model, engine method, engine reply model
_ROUTES: tuple[tuple[str, str, str, str | None, str, type[BaseModel]], ...] = (
    (
        "permissions",
        "GET",
        f"{SPACE_PATH}/permissions",
        None,
        "control_plane.list_permissions",
        product_dto.KnowledgeFSPermissionListResponse,
    ),
    (
        "members",
        "PUT",
        f"{SPACE_PATH}/members",
        "KnowledgeFSMembersReplacePayload",
        "control_plane.replace_members",
        product_dto.KnowledgeFSPermissionListResponse,
    ),
    (
        "external_get",
        "GET",
        f"{SPACE_PATH}/external-access",
        None,
        "control_plane.get_external_access",
        product_dto.KnowledgeFSExternalAccessResponse,
    ),
    (
        "external_put",
        "PUT",
        f"{SPACE_PATH}/external-access",
        "KnowledgeFSExternalAccessPayload",
        "control_plane.update_external_access",
        product_dto.KnowledgeFSExternalAccessResponse,
    ),
)

CASES: dict[str, RouteCase] = {}
for _name, _method, _path, _body_model, _engine, _reply_model in _ROUTES:
    _bodies = bodies(_body_model) if _body_model else [None]
    _samples = replies(_reply_model.__name__)
    _base = RouteCase(_method, _path, _bodies[0], engine={_engine: model_answer(_reply_model, _samples[0])})
    # These routes change only Dify's control plane: they never reach the capability issuer or KnowledgeFS.
    CASES.update(
        standard_cases(
            _name,
            _base,
            bodies=_bodies[1:],
            engine_failures={_engine: COMMON_FAILURES},
            calls_knowledge_fs=False,
        )
    )
    for _index, _sample in enumerate(_samples):
        CASES[f"{_name}/reply{_index}"] = RouteCase(
            _method, _path, _bodies[0], engine={_engine: model_answer(_reply_model, _sample)}
        )

_MEMBERS_REPLY = model_answer(
    product_dto.KnowledgeFSPermissionListResponse, replies("KnowledgeFSPermissionListResponse")[0]
)
_MEMBER_BODIES: dict[str, JsonValue] = {
    "empty": {"members": []},
    "no_members": {},
    "bad_role": {"members": [{"account_id": "a", "role": "king"}]},
    "blank_account": {"members": [{"account_id": "", "role": "owner"}]},
    "duplicate": {"members": [{"account_id": "a", "role": "owner"}, {"account_id": "a", "role": "owner"}]},
}
for _label, _members in _MEMBER_BODIES.items():
    CASES[f"members/{_label}"] = RouteCase(
        "PUT", f"{SPACE_PATH}/members", _members, engine={"control_plane.replace_members": _MEMBERS_REPLY}
    )
_ACCESS_REPLY = model_answer(
    product_dto.KnowledgeFSExternalAccessResponse, replies("KnowledgeFSExternalAccessResponse")[0]
)
_ACCESS_BODIES: dict[str, JsonValue] = {
    "empty": {},
    "one": {"mcp_enabled": False},
    "text": {"mcp_enabled": "yes"},
    "extra": {"mcp_enabled": True, "surprise": 1},
}
for _label, _access in _ACCESS_BODIES.items():
    CASES[f"external_put/{_label}"] = RouteCase(
        "PUT", f"{SPACE_PATH}/external-access", _access, engine={"control_plane.update_external_access": _ACCESS_REPLY}
    )
