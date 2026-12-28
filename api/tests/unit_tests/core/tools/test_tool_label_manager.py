from __future__ import annotations

from collections.abc import Sequence
from typing import Any, override

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from core.tools.builtin_tool.provider import BuiltinToolProviderController
from core.tools.custom_tool.provider import ApiToolProviderController
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolLabelEnum, ToolProviderEntity, ToolProviderIdentity, ToolProviderType
from core.tools.tool_label_manager import ToolLabelManager
from core.tools.workflow_as_tool.provider import WorkflowToolProviderController
from models.tools import ToolLabelBinding


# Create a mock class for testing abstract/base classes
class _ConcreteBuiltinToolProviderController(BuiltinToolProviderController):
    @override
    def _validate_credentials(self, user_id: str, credentials: dict[str, Any]) -> None:
        return None


def _provider_entity(name: str, *, tags: Sequence[ToolLabelEnum] = ()) -> ToolProviderEntity:
    return ToolProviderEntity(
        identity=ToolProviderIdentity(
            author="Dify",
            name=name,
            label=I18nObject(en_US=name),
            description=I18nObject(en_US=f"{name} description"),
            icon="icon.svg",
            tags=list(tags),
        ),
    )


def _api_controller(provider_id: str = "api-1") -> ApiToolProviderController:
    return ApiToolProviderController(
        entity=_provider_entity(provider_id),
        provider_id=provider_id,
        tenant_id="tenant-1",
        session_maker=sessionmaker(),
    )


def _workflow_controller(provider_id: str = "wf-1") -> WorkflowToolProviderController:
    return WorkflowToolProviderController(
        entity=_provider_entity(provider_id),
        provider_id=provider_id,
    )


def _builtin_controller(
    *,
    tags: Sequence[ToolLabelEnum],
) -> _ConcreteBuiltinToolProviderController:
    return _ConcreteBuiltinToolProviderController(
        entity=_provider_entity("builtin-1", tags=tags),
    )


# Test pure logic: filtering and deduplication
def test_tool_label_manager_filter_tool_labels() -> None:
    filtered = ToolLabelManager.filter_tool_labels(["search", "search", "invalid", "news"])
    assert set(filtered) == {"search", "news"}
    assert len(filtered) == 2


@pytest.mark.parametrize("sqlite_session", [(ToolLabelBinding,)], indirect=True)
def test_tool_label_manager_update_tool_labels_db(sqlite_session: Session) -> None:
    """
    Test the database update logic for tool labels.
    Focus: Verify that labels are filtered, de-duplicated, and safely handled within a database session.
    """
    # 1. Setup expected data from the controller
    controller = _api_controller("api-1")
    expected_id = controller.provider_id
    expected_type = controller.provider_type

    sqlite_session.add(ToolLabelBinding(tool_id=expected_id, tool_type=expected_type, label_name="news"))
    sqlite_session.commit()

    # Duplicate and unknown labels are filtered before the existing binding is replaced.
    ToolLabelManager.update_tool_labels(controller, ["search", "search", "invalid"], session=sqlite_session)
    sqlite_session.commit()

    bindings = list(sqlite_session.scalars(select(ToolLabelBinding)).all())
    assert len(bindings) == 1
    assert bindings[0].label_name == "search"
    assert bindings[0].tool_id == expected_id
    assert bindings[0].tool_type == expected_type


# Test error handling
def test_tool_label_manager_update_tool_labels_unsupported(sqlite_session: Session) -> None:
    with pytest.raises(ValueError, match="Unsupported tool type"):
        ToolLabelManager.update_tool_labels(object(), ["search"], sqlite_session)  # type: ignore[arg-type]


# Test retrieval logic
@pytest.mark.parametrize("sqlite_session", [(ToolLabelBinding,)], indirect=True)
def test_tool_label_manager_get_tool_labels_for_builtin_and_db(sqlite_session: Session) -> None:
    builtin = _builtin_controller(tags=[ToolLabelEnum.SEARCH, ToolLabelEnum.NEWS])
    assert ToolLabelManager.get_tool_labels(builtin) == ["search", "news"]

    api = _api_controller("api-1")
    sqlite_session.add_all(
        [
            ToolLabelBinding(tool_id=api.provider_id, tool_type=api.provider_type, label_name="search"),
            ToolLabelBinding(tool_id=api.provider_id, tool_type=api.provider_type, label_name="news"),
        ]
    )
    sqlite_session.commit()

    labels = ToolLabelManager.get_tool_labels(api, session=sqlite_session)
    assert set(labels) == {"search", "news"}


def test_tool_label_manager_get_tool_labels_requires_session_for_persistent_controller() -> None:
    api = _api_controller("api-1")

    with pytest.raises(ValueError, match="session is required"):
        ToolLabelManager.get_tool_labels(api)


def test_tool_label_manager_get_tool_labels_unsupported(sqlite_session: Session) -> None:
    """
    Negative Test: Ensure get_tool_labels raises ValueError for unsupported controller types.
    This protects the internal API contract against accidental regressions during refactoring.
    """
    # Passing a generic object() which doesn't match Api, Workflow, or Builtin controllers.
    with pytest.raises(ValueError, match="Unsupported tool type"):
        ToolLabelManager.get_tool_labels(object(), session=sqlite_session)  # type: ignore[arg-type]


# Test batch processing and mapping
@pytest.mark.parametrize("sqlite_session", [(ToolLabelBinding,)], indirect=True)
def test_tool_label_manager_get_tools_labels_batch(sqlite_session: Session) -> None:
    assert ToolLabelManager.get_tools_labels([], session=sqlite_session) == {}

    api = _api_controller("api-1")
    wf = _workflow_controller("wf-1")

    sqlite_session.add_all(
        [
            ToolLabelBinding(tool_id=api.provider_id, tool_type=api.provider_type, label_name="search"),
            ToolLabelBinding(tool_id=api.provider_id, tool_type=api.provider_type, label_name="news"),
            ToolLabelBinding(tool_id=wf.provider_id, tool_type=wf.provider_type, label_name="utilities"),
        ]
    )
    sqlite_session.commit()

    labels = ToolLabelManager.get_tools_labels([api, wf], session=sqlite_session)

    assert labels.keys() == {"api-1", "wf-1"}
    assert set(labels["api-1"]) == {"search", "news"}
    assert labels["wf-1"] == ["utilities"]


def test_tool_label_manager_get_tools_labels_unsupported(sqlite_session: Session) -> None:
    """
    Negative Test: Ensure get_tools_labels raises ValueError if the list contains
    unsupported controller types, even alongside valid ones.
    """
    api = _api_controller("api-1")

    # Passing a list with one valid controller and one invalid object()
    with pytest.raises(ValueError, match="Unsupported tool type"):
        ToolLabelManager.get_tools_labels([api, object()], session=sqlite_session)  # type: ignore[list-item]


@pytest.mark.parametrize("sqlite_session", [(ToolLabelBinding,)], indirect=True)
def test_tool_label_manager_get_providers_tool_labels_scopes_by_provider_type(sqlite_session: Session) -> None:
    sqlite_session.add_all(
        [
            ToolLabelBinding(tool_id="api-1", tool_type=ToolProviderType.API, label_name="search"),
            ToolLabelBinding(tool_id="api-1", tool_type=ToolProviderType.API, label_name="news"),
            ToolLabelBinding(tool_id="api-1", tool_type=ToolProviderType.WORKFLOW, label_name="utilities"),
            ToolLabelBinding(tool_id="wf-1", tool_type=ToolProviderType.WORKFLOW, label_name="utilities"),
        ]
    )
    sqlite_session.commit()

    single = ToolLabelManager.get_provider_tool_labels("api-1", ToolProviderType.API, session=sqlite_session)
    assert set(single) == {"search", "news"}

    batch = ToolLabelManager.get_providers_tool_labels(["api-1", "api-2"], ToolProviderType.API, session=sqlite_session)
    assert batch.keys() == {"api-1", "api-2"}
    assert set(batch["api-1"]) == {"search", "news"}
    assert batch["api-2"] == []
    assert ToolLabelManager.get_providers_tool_labels(["wf-1"], ToolProviderType.WORKFLOW, session=sqlite_session)[
        "wf-1"
    ] == ["utilities"]
    assert ToolLabelManager.get_providers_tool_labels([], ToolProviderType.API, session=sqlite_session) == {}


@pytest.mark.parametrize("sqlite_session", [(ToolLabelBinding,)], indirect=True)
def test_tool_label_manager_get_provider_tool_labels_rejects_non_persistent_types(sqlite_session: Session) -> None:
    with pytest.raises(ValueError, match="Unsupported tool type"):
        ToolLabelManager.get_provider_tool_labels("builtin-1", ToolProviderType.BUILT_IN, session=sqlite_session)
    with pytest.raises(ValueError, match="Unsupported tool type"):
        ToolLabelManager.get_providers_tool_labels(["builtin-1"], ToolProviderType.BUILT_IN, session=sqlite_session)
