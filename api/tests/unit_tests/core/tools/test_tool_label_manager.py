from __future__ import annotations

from collections.abc import Sequence
from typing import Any, override

import pytest
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from core.tools.builtin_tool.provider import BuiltinToolProviderController
from core.tools.custom_tool.provider import ApiToolProviderController
from core.tools.entities.common_entities import I18nObject
from core.tools.entities.tool_entities import ToolLabelEnum, ToolProviderEntity, ToolProviderIdentity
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


@pytest.mark.usefixtures("unbound_session_factory")
def test_tool_label_manager_update_tool_labels_db(sqlite_session: Session) -> None:
    """
    Test the database update logic for tool labels using a caller-owned session.
    Focus: Verify that labels are filtered, de-duplicated, and safely handled within a database session.
    """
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


@pytest.mark.usefixtures("unbound_session_factory")
def test_tool_label_manager_update_tool_labels_with_injected_session_maker(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    controller = _workflow_controller("wf-1")
    with sqlite_session_factory.begin() as seed_session:
        seed_session.add(
            ToolLabelBinding(
                tool_id=controller.provider_id,
                tool_type=controller.provider_type,
                label_name="news",
            )
        )

    ToolLabelManager.update_tool_labels(
        controller,
        ["search", "search", "invalid"],
        session_maker=sqlite_session_factory,
    )

    with sqlite_session_factory() as verify_session:
        bindings = list(verify_session.scalars(select(ToolLabelBinding)).all())
    assert len(bindings) == 1
    assert bindings[0].label_name == "search"
    assert bindings[0].tool_id == controller.provider_id
    assert bindings[0].tool_type == controller.provider_type


def test_tool_label_manager_update_tool_labels_uses_global_session_factory(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    controller = _api_controller("api-global")

    ToolLabelManager.update_tool_labels(controller, ["utilities", "invalid"])

    with sqlite_session_factory() as verify_session:
        bindings = list(verify_session.scalars(select(ToolLabelBinding)).all())
    assert len(bindings) == 1
    assert bindings[0].label_name == "utilities"
    assert bindings[0].tool_id == controller.provider_id
    assert bindings[0].tool_type == controller.provider_type


def test_tool_label_manager_update_tool_labels_rejects_both_session_and_session_maker(
    sqlite_session: Session,
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    controller = _api_controller("api-1")

    with pytest.raises(ValueError, match="Pass either session or session_maker, not both"):
        ToolLabelManager.update_tool_labels(
            controller,
            ["search"],
            session=sqlite_session,
            session_maker=sqlite_session_factory,
        )


# Test error handling
def test_tool_label_manager_update_tool_labels_unsupported() -> None:
    with pytest.raises(ValueError, match="Unsupported tool type"):
        ToolLabelManager.update_tool_labels(object(), ["search"])  # type: ignore[arg-type]


# Test retrieval logic
@pytest.mark.usefixtures("unbound_session_factory")
def test_tool_label_manager_get_tool_labels_for_builtin_and_db(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    builtin = _builtin_controller(tags=[ToolLabelEnum.SEARCH, ToolLabelEnum.NEWS])
    assert ToolLabelManager.get_tool_labels(builtin) == ["search", "news"]

    api = _api_controller("api-1")
    with sqlite_session_factory.begin() as seed_session:
        seed_session.add_all(
            [
                ToolLabelBinding(tool_id=api.provider_id, tool_type=api.provider_type, label_name="search"),
                ToolLabelBinding(tool_id=api.provider_id, tool_type=api.provider_type, label_name="news"),
            ]
        )

    labels = ToolLabelManager.get_tool_labels(api, session_maker=sqlite_session_factory)
    assert set(labels) == {"search", "news"}


def test_tool_label_manager_get_tool_labels_uses_global_session_factory(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    wf = _workflow_controller("wf-global")
    with sqlite_session_factory.begin() as seed_session:
        seed_session.add(ToolLabelBinding(tool_id=wf.provider_id, tool_type=wf.provider_type, label_name="utilities"))

    assert ToolLabelManager.get_tool_labels(wf) == ["utilities"]


def test_tool_label_manager_get_tool_labels_unsupported() -> None:
    """
    Negative Test: Ensure get_tool_labels raises ValueError for unsupported controller types.
    This protects the internal API contract against accidental regressions during refactoring.
    """
    # Passing a generic object() which doesn't match Api, Workflow, or Builtin controllers.
    with pytest.raises(ValueError, match="Unsupported tool type"):
        ToolLabelManager.get_tool_labels(object())  # type: ignore[arg-type]


# Test batch processing and mapping
@pytest.mark.usefixtures("unbound_session_factory")
def test_tool_label_manager_get_tools_labels_batch(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    assert ToolLabelManager.get_tools_labels([]) == {}

    api = _api_controller("api-1")
    wf = _workflow_controller("wf-1")

    with sqlite_session_factory.begin() as seed_session:
        seed_session.add_all(
            [
                ToolLabelBinding(tool_id=api.provider_id, tool_type=api.provider_type, label_name="search"),
                ToolLabelBinding(tool_id=api.provider_id, tool_type=api.provider_type, label_name="news"),
                ToolLabelBinding(tool_id=wf.provider_id, tool_type=wf.provider_type, label_name="utilities"),
            ]
        )

    labels = ToolLabelManager.get_tools_labels([api, wf], session_maker=sqlite_session_factory)

    assert labels.keys() == {"api-1", "wf-1"}
    assert set(labels["api-1"]) == {"search", "news"}
    assert labels["wf-1"] == ["utilities"]


def test_tool_label_manager_get_tools_labels_uses_global_session_factory(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    api = _api_controller("api-batch-global")
    with sqlite_session_factory.begin() as seed_session:
        seed_session.add(ToolLabelBinding(tool_id=api.provider_id, tool_type=api.provider_type, label_name="search"))

    assert ToolLabelManager.get_tools_labels([api]) == {"api-batch-global": ["search"]}


@pytest.mark.usefixtures("unbound_session_factory")
def test_tool_label_manager_get_tools_labels_supports_default_expire_on_commit(
    sqlite_engine: Engine,
) -> None:
    api = _api_controller("api-expire")
    default_session_maker = sessionmaker(bind=sqlite_engine)
    with default_session_maker.begin() as seed_session:
        seed_session.add(ToolLabelBinding(tool_id=api.provider_id, tool_type=api.provider_type, label_name="news"))

    assert ToolLabelManager.get_tools_labels([api], session_maker=default_session_maker) == {"api-expire": ["news"]}


def test_tool_label_manager_get_tools_labels_unsupported() -> None:
    """
    Negative Test: Ensure get_tools_labels raises ValueError if the list contains
    unsupported controller types, even alongside valid ones.
    """
    api = _api_controller("api-1")

    # Passing a list with one valid controller and one invalid object()
    with pytest.raises(ValueError, match="Unsupported tool type"):
        ToolLabelManager.get_tools_labels([api, object()])  # type: ignore[list-item]
