"""Requests the Spaces routes are checked with: list, create, read, edit, delete and tags.

The local control plane is played by the recording engines; each case scripts what they answer.
"""

from __future__ import annotations

from dataclasses import replace

from pydantic import JsonValue

from enums.knowledge_fs import KnowledgeFSControlSpaceState
from services.knowledge_fs import product_dto
from services.knowledge_fs.authorization import AuthorizedKnowledgeFSControlSpace, ProductSpace
from services.knowledge_fs.control_space_commands import (
    KnowledgeFSDeletionIntentResult,
    KnowledgeFSProvisionIntentResult,
)
from services.knowledge_fs.operations import KnowledgeFSProductPermission
from services.knowledge_fs.spaces.intents import DeletionOutcome
from tests.helpers.unit.knowledge_fs_console import REMOTE_ERRORS
from tests.helpers.unit.knowledge_fs_console_engines import SPACE_ID, Answer, control_space
from tests.helpers.unit.knowledge_fs_console_routes import IDEMPOTENCY, RouteCase, standard_cases
from tests.unit_tests.controllers.console.knowledge_fs.route_samples import (
    COMMAND_FAILURES,
    COMMON_FAILURES,
    SPACE_PATH,
    TAG_FAILURES,
    bodies,
    model_answer,
    models_answer,
    replies,
)

_SPACE_RULE = "/knowledge-fs/spaces/<string:control_space_id>"
RESOURCES: tuple[tuple[str, str], ...] = (
    ("KnowledgeFSSpacesApi", "/knowledge-fs/spaces"),
    ("KnowledgeFSSpaceTagsApi", f"{_SPACE_RULE}/tags"),
    ("KnowledgeFSSpaceApi", _SPACE_RULE),
)

SPACES = "/console/api/knowledge-fs/spaces"


def _authorized(**changes: str | int | None) -> Answer:
    return lambda: AuthorizedKnowledgeFSControlSpace(
        control_space=ProductSpace.model_validate(control_space(**changes)),
        permission=KnowledgeFSProductPermission.EDIT,
        permission_keys=(KnowledgeFSProductPermission.READ, KnowledgeFSProductPermission.EDIT),
    )


def _provisioned(*, model_setup_required: bool) -> Answer:
    return lambda: KnowledgeFSProvisionIntentResult(
        control_space_id=SPACE_ID,
        state=KnowledgeFSControlSpaceState.PROVISIONING,
        outbox_id="outbox-1",
        model_setup_required=model_setup_required,
    )


_DELETING: Answer = lambda: KnowledgeFSDeletionIntentResult(  # noqa: E731
    SPACE_ID, "operation-1", "outbox-1", DeletionOutcome.CREATED
)
_DETAIL = replies("KnowledgeFSSpaceDetailResponse")
_ALLOWED: Answer = lambda: True  # noqa: E731
_REFUSED: Answer = lambda: False  # noqa: E731

CASES: dict[str, RouteCase] = {}

# List: paging and filters.
_LIST_QUERY = {"page": "2", "limit": "10", "creator_ids": "a,b", "tag_ids": "t", "query": "q"}
for _index, _sample in enumerate(replies("KnowledgeFSSpaceListResponse")):
    _list_case = RouteCase(
        "GET",
        SPACES,
        query=_LIST_QUERY,
        engine={"product.list_spaces": model_answer(product_dto.KnowledgeFSSpaceListResponse, _sample)},
    )
    if _index == 0:
        CASES.update(standard_cases("list", _list_case, engine_failures={"product.list_spaces": COMMON_FAILURES}))
        CASES.update(
            standard_cases(
                "list/routes", _list_case, engine_failures={"product.require_product_routes": COMMON_FAILURES}
            )
        )
    CASES[f"list/reply{_index}"] = _list_case
for _label, _list_query in {
    "none": None,
    "blank_ids": {"creator_ids": ",, ,", "tag_ids": ""},
    "big_page": {"page": "100000"},
    "limit_max": {"limit": "100"},
    "limit_over": {"limit": "101"},
    "long_query": {"query": "q" * 300},
}.items():
    CASES[f"list/{_label}"] = RouteCase(
        "GET",
        SPACES,
        query=_list_query,
        engine={
            "product.list_spaces": model_answer(
                product_dto.KnowledgeFSSpaceListResponse, replies("KnowledgeFSSpaceListResponse")[0]
            )
        },
    )

# Create: every visibility, with and without the workspace permission, and every body sample.
_CREATE_ENGINE: dict[str, Answer] = {
    "rbac.workspace_permission_allowed": _ALLOWED,
    "commands.create_provision_intent": _provisioned(model_setup_required=True),
}
_CREATE = RouteCase(
    "POST", SPACES, bodies("KnowledgeFSSpaceCreatePayload")[0], headers=IDEMPOTENCY, engine=_CREATE_ENGINE
)
CASES.update(
    standard_cases(
        "create",
        _CREATE,
        bodies=bodies("KnowledgeFSSpaceCreatePayload")[1:],
        engine_failures={
            "commands.create_provision_intent": COMMAND_FAILURES,
            "rbac.workspace_permission_allowed": COMMON_FAILURES,
            "product.require_product_routes": COMMON_FAILURES,
        },
    )
)
for _index, _body in enumerate(bodies("KnowledgeFSSpaceCreatePayload")):
    for _visibility in ("only_me", "all_team_members", "partial_members", "everyone"):
        for _label, _permission in (("allowed", _ALLOWED), ("refused", _REFUSED)):
            CASES[f"create/b{_index}/{_visibility}/{_label}"] = replace(
                _CREATE,
                body={**_body, "visibility": _visibility} if isinstance(_body, dict) else _body,
                engine={
                    "rbac.workspace_permission_allowed": _permission,
                    "commands.create_provision_intent": _provisioned(model_setup_required=False),
                },
            )

# Read.
_GET = RouteCase(
    "GET",
    SPACE_PATH,
    engine={"product.get_space": model_answer(product_dto.KnowledgeFSSpaceDetailResponse, _DETAIL[0])},
)
CASES.update(standard_cases("get", _GET, engine_failures={"product.get_space": COMMON_FAILURES}))
for _index, _sample in enumerate(_DETAIL):
    CASES[f"get/reply{_index}"] = replace(
        _GET, engine={"product.get_space": model_answer(product_dto.KnowledgeFSSpaceDetailResponse, _sample)}
    )

# Edit: metadata through KnowledgeFS, visibility and colour locally, then the space is read again.
_PATCH_ENGINE: dict[str, Answer] = {
    "product.authorize_control_space": _authorized(),
    "product.get_space": model_answer(product_dto.KnowledgeFSSpaceDetailResponse, _DETAIL[0]),
}
_UPDATED: JsonValue = {"id": "ks-1", "revision": 4}
_PATCH = RouteCase(
    "PATCH", SPACE_PATH, bodies("KnowledgeFSSpaceUpdatePayload")[0], replies=(_UPDATED,), engine=_PATCH_ENGINE
)
CASES.update(
    standard_cases(
        "patch",
        _PATCH,
        bodies=bodies("KnowledgeFSSpaceUpdatePayload")[1:],
        engine_failures={
            "product.authorize_control_space": COMMON_FAILURES,
            "product.get_space": COMMON_FAILURES,
            "control_plane.update_visibility": COMMON_FAILURES,
            "control_plane.update_icon_background": COMMON_FAILURES,
            "control_plane.advance_knowledge_space_revision": COMMON_FAILURES,
        },
        reply_count=1,
    )
)
_PATCH_BODIES: dict[str, JsonValue] = {
    "metadata": {"name": "New", "description": "d", "icon": "i"},
    "visibility": {"visibility": "only_me"},
    "colour": {"icon_background": "#112233"},
    "all": {"name": "New", "visibility": "partial_members", "icon_background": "#112233"},
    "empty": {},
    "bad_colour": {"icon_background": "red"},
    "blank_name": {"name": "  "},
}
_PATCH_REPLIES: dict[str, JsonValue] = {
    "ok": _UPDATED,
    "id_mismatch": {"id": "other", "revision": 4},
    "revision_zero": {"id": "ks-1", "revision": 0},
    "revision_bool": {"id": "ks-1", "revision": True},
    "list": [],
    "none": None,
    "extra": {"id": "ks-1", "revision": 4, "name": "x"},
}
for _body_label, _patch_body in _PATCH_BODIES.items():
    for _reply_label, _patch_reply in _PATCH_REPLIES.items():
        CASES[f"patch/{_body_label}/{_reply_label}"] = replace(_PATCH, body=_patch_body, replies=(_patch_reply,))
    CASES[f"patch/{_body_label}/no_knowledge_space"] = replace(
        _PATCH,
        body=_patch_body,
        engine={**_PATCH_ENGINE, "product.authorize_control_space": _authorized(knowledge_space_id=None)},
    )
    for _error_label, _error in REMOTE_ERRORS.items():
        CASES[f"patch/{_body_label}/remote/{_error_label}"] = replace(
            _PATCH, body=_patch_body, remote_error=_error, remote_error_at=0
        )

# Delete.
_DELETE = RouteCase(
    "DELETE",
    SPACE_PATH,
    engine={"product.authorize_control_space": _authorized(), "commands.request_deletion": _DELETING},
)
CASES.update(
    standard_cases(
        "delete",
        _DELETE,
        engine_failures={
            "product.authorize_control_space": COMMON_FAILURES,
            "commands.request_deletion": COMMAND_FAILURES,
        },
    )
)

# Tags.
_TAGS_GET = RouteCase(
    "GET", f"{SPACE_PATH}/tags", engine={"tags.list_tags": models_answer(product_dto.KnowledgeFSSpaceTagResponse)}
)
CASES.update(standard_cases("tags_get", _TAGS_GET, engine_failures={"tags.list_tags": TAG_FAILURES}))
CASES["tags_get/none"] = replace(_TAGS_GET, engine={"tags.list_tags": lambda: []})
_TAGS_PUT = RouteCase(
    "PUT",
    f"{SPACE_PATH}/tags",
    bodies("KnowledgeFSSpaceTagsReplacePayload")[0],
    engine={"tags.replace_tags": models_answer(product_dto.KnowledgeFSSpaceTagResponse)},
)
CASES.update(
    standard_cases(
        "tags_put",
        _TAGS_PUT,
        bodies=bodies("KnowledgeFSSpaceTagsReplacePayload")[1:],
        engine_failures={"tags.replace_tags": TAG_FAILURES},
    )
)
