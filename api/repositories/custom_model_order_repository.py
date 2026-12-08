from typing import override

from sqlalchemy import String, literal, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.sql.elements import BindParameter

from graphon.model_runtime.entities.model_entities import ModelType
from models.provider import ProviderModel
from models.provider_ids import ModelProviderID
from services.model_provider.custom_model_order_service import (
    CustomModelOrder,
    CustomModelOrderMismatchError,
    CustomModelOrderStore,
)


class SQLAlchemyCustomModelOrderRepository(CustomModelOrderStore):
    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        self._session_factory = session_factory

    @override
    def replace_order(self, *, workspace_id: str, order: CustomModelOrder) -> None:
        ranks = {model_name: rank for rank, model_name in enumerate(order.model_names)}
        with self._session_factory() as session:
            # Locking in primary-key order keeps concurrent reorders of one group from deadlocking.
            rows = session.scalars(
                select(ProviderModel)
                .where(
                    ProviderModel.tenant_id == workspace_id,
                    ProviderModel.provider_name.in_(_provider_names(order.provider)),
                    ProviderModel.model_type.in_(_model_type_literals(order.model_type)),
                    ProviderModel.is_valid.is_(True),
                )
                .order_by(ProviderModel.id)
                .with_for_update()
            ).all()
            # Compare names, not row counts: a model can have rows under both the short and qualified provider name.
            if ranks.keys() - {row.model_name for row in rows}:
                session.rollback()
                raise CustomModelOrderMismatchError("the order names models the provider does not have")
            for row in rows:
                row.position = ranks.get(row.model_name)
            session.commit()


def _provider_names(provider: str) -> list[str]:
    """Rows created before the plugin migration store the short provider name (`openai`), newer rows the full ID."""
    names = [provider]
    provider_id = ModelProviderID(provider)
    if provider_id.is_langgenius():
        names.append(provider_id.provider_name if "/" in provider else str(provider_id))
    return names


def _model_type_literals(model_type: ModelType) -> tuple[BindParameter[str], ...]:
    """Match legacy model type spellings too; `EnumText` refuses to bind them, so plain string literals are used."""
    values = dict.fromkeys((model_type.value, model_type.to_origin_model_type()))
    return tuple(literal(value, type_=String) for value in values)
