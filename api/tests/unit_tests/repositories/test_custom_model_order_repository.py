import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker

from graphon.model_runtime.entities.model_entities import ModelType
from models.provider import ProviderModel
from repositories.custom_model_order_repository import SQLAlchemyCustomModelOrderRepository
from services.model_provider.custom_model_order_service import CustomModelOrder, CustomModelOrderMismatchError

WORKSPACE_ID = "11111111-1111-4111-8111-111111111111"
OTHER_WORKSPACE_ID = "22222222-2222-4222-8222-222222222222"
PROVIDER = "langgenius/openai_api_compatible/openai_api_compatible"
LEGACY_PROVIDER = "openai_api_compatible"


def _add(
    session_factory: sessionmaker[Session],
    *,
    model_name: str,
    workspace_id: str = WORKSPACE_ID,
    provider_name: str = PROVIDER,
    model_type: ModelType = ModelType.LLM,
    is_valid: bool = True,
) -> None:
    with session_factory() as session:
        session.add(
            ProviderModel(
                tenant_id=workspace_id,
                provider_name=provider_name,
                model_name=model_name,
                model_type=model_type,
                is_valid=is_valid,
            )
        )
        session.commit()


def _positions(session_factory: sessionmaker[Session]) -> dict[tuple[str, str, str, str], int | None]:
    with session_factory() as session:
        rows = session.scalars(select(ProviderModel)).all()
        return {(row.tenant_id, row.provider_name, row.model_type.value, row.model_name): row.position for row in rows}


def _order(*names: str, model_type: ModelType = ModelType.LLM) -> CustomModelOrder:
    return CustomModelOrder(provider=PROVIDER, model_type=model_type, model_names=names)


def test_replace_order_ranks_only_the_scoped_group(sqlite_session_factory: sessionmaker[Session]) -> None:
    for name in ("alpha", "beta"):
        _add(sqlite_session_factory, model_name=name)
    _add(sqlite_session_factory, model_name="gamma", provider_name=LEGACY_PROVIDER)
    _add(sqlite_session_factory, model_name="embedder", model_type=ModelType.TEXT_EMBEDDING)
    _add(sqlite_session_factory, model_name="alpha", workspace_id=OTHER_WORKSPACE_ID)
    _add(sqlite_session_factory, model_name="broken", is_valid=False)
    repository = SQLAlchemyCustomModelOrderRepository(session_factory=sqlite_session_factory)

    repository.replace_order(workspace_id=WORKSPACE_ID, order=_order("gamma", "beta", "alpha"))

    assert _positions(sqlite_session_factory) == {
        (WORKSPACE_ID, PROVIDER, "llm", "alpha"): 2,
        (WORKSPACE_ID, PROVIDER, "llm", "beta"): 1,
        (WORKSPACE_ID, LEGACY_PROVIDER, "llm", "gamma"): 0,
        (WORKSPACE_ID, PROVIDER, "text-embedding", "embedder"): None,
        (OTHER_WORKSPACE_ID, PROVIDER, "llm", "alpha"): None,
        (WORKSPACE_ID, PROVIDER, "llm", "broken"): None,
    }


def test_replace_order_gives_both_provider_name_rows_of_a_model_its_rank(
    sqlite_session_factory: sessionmaker[Session],
) -> None:
    _add(sqlite_session_factory, model_name="alpha")
    _add(sqlite_session_factory, model_name="alpha", provider_name=LEGACY_PROVIDER)
    _add(sqlite_session_factory, model_name="beta")
    repository = SQLAlchemyCustomModelOrderRepository(session_factory=sqlite_session_factory)

    repository.replace_order(workspace_id=WORKSPACE_ID, order=_order("beta", "alpha"))

    assert _positions(sqlite_session_factory) == {
        (WORKSPACE_ID, PROVIDER, "llm", "alpha"): 1,
        (WORKSPACE_ID, LEGACY_PROVIDER, "llm", "alpha"): 1,
        (WORKSPACE_ID, PROVIDER, "llm", "beta"): 0,
    }


def test_replace_order_unranks_omitted_models(sqlite_session_factory: sessionmaker[Session]) -> None:
    for name in ("alpha", "beta", "gamma"):
        _add(sqlite_session_factory, model_name=name)
    repository = SQLAlchemyCustomModelOrderRepository(session_factory=sqlite_session_factory)
    repository.replace_order(workspace_id=WORKSPACE_ID, order=_order("gamma", "beta", "alpha"))

    repository.replace_order(workspace_id=WORKSPACE_ID, order=_order("alpha", "beta"))

    assert _positions(sqlite_session_factory) == {
        (WORKSPACE_ID, PROVIDER, "llm", "alpha"): 0,
        (WORKSPACE_ID, PROVIDER, "llm", "beta"): 1,
        (WORKSPACE_ID, PROVIDER, "llm", "gamma"): None,
    }


@pytest.mark.parametrize(
    "names",
    [
        pytest.param(("alpha", "beta", "unknown"), id="unknown-model"),
        pytest.param(("alpha", "broken"), id="invalid-model"),
    ],
)
def test_order_naming_a_model_the_group_lacks_writes_nothing(
    sqlite_session_factory: sessionmaker[Session], names: tuple[str, ...]
) -> None:
    _add(sqlite_session_factory, model_name="alpha")
    _add(sqlite_session_factory, model_name="beta")
    _add(sqlite_session_factory, model_name="broken", is_valid=False)
    repository = SQLAlchemyCustomModelOrderRepository(session_factory=sqlite_session_factory)

    with pytest.raises(CustomModelOrderMismatchError):
        repository.replace_order(workspace_id=WORKSPACE_ID, order=_order(*names))

    assert set(_positions(sqlite_session_factory).values()) == {None}
