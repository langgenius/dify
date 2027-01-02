from core.app.entities.app_invoke_entities import InvokeFrom
from core.datasource.__base.datasource_runtime import FakeDatasourceRuntime
from core.datasource.entities.datasource_entities import DatasourceInvokeFrom


class TestDatasourceRuntime:
    def test_fake_datasource_runtime(self) -> None:
        # This covers the FakeDatasourceRuntime class and its __init__
        runtime = FakeDatasourceRuntime()
        assert runtime.tenant_id == "fake_tenant_id"
        assert runtime.datasource_id == "fake_datasource_id"
        assert runtime.invoke_from == InvokeFrom.DEBUGGER
        assert runtime.datasource_invoke_from == DatasourceInvokeFrom.RAG_PIPELINE
