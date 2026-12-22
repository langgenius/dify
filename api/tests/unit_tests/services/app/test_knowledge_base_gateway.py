from uuid import UUID

from machinery.context import RequestContext
from services.app.knowledge_base_gateway import KnowledgeBaseGateway
from services.app_dsl_service import AppDslService
from tests.helpers.unit.services.dataset_ports import ListedDatasets

_CONTEXT = RequestContext("request-1", None, "account-1", "11111111-1111-4111-8111-111111111111")
_MINE = "22222222-2222-4222-8222-222222222222"
_OTHERS = "33333333-3333-4333-8333-333333333333"


def test_a_plain_id_and_an_exported_reference_both_resolve() -> None:
    exported = AppDslService.encrypt_dataset_id(dataset_id=_MINE, tenant_id=_CONTEXT.active_workspace_id)
    gateway = KnowledgeBaseGateway(datasets=ListedDatasets([_MINE]))

    assert gateway.usable(_CONTEXT, [_MINE, exported, _OTHERS, "product docs"]) == {_MINE: exported, exported: exported}


def test_names_alone_need_no_lookup() -> None:
    assert KnowledgeBaseGateway(datasets=ListedDatasets([_MINE])).usable(_CONTEXT, ["product docs"]) == {}


def test_more_knowledge_bases_than_one_listing_returns_are_all_looked_up() -> None:
    ids = [str(UUID(int=number)) for number in range(1, 151)]

    assert KnowledgeBaseGateway(datasets=ListedDatasets(ids)).usable(_CONTEXT, ids).keys() == set(ids)
