import pytest

from core.datasource.entities.datasource_entities import DatasourceInvokeMeta
from core.datasource.errors import (
    DatasourceApiSchemaError,
    DatasourceEngineInvokeError,
    DatasourceInvokeError,
    DatasourceNotFoundError,
    DatasourceNotSupportedError,
    DatasourceParameterValidationError,
    DatasourceProviderCredentialValidationError,
    DatasourceProviderNotFoundError,
)


@pytest.mark.parametrize(
    ("error_type", "message"),
    [
        (DatasourceProviderNotFoundError, "Provider not found"),
        (DatasourceNotFoundError, "Datasource not found"),
        (DatasourceParameterValidationError, "Validation failed"),
        (DatasourceProviderCredentialValidationError, "Credential validation failed"),
        (DatasourceNotSupportedError, "Not supported"),
        (DatasourceInvokeError, "Invoke error"),
        (DatasourceApiSchemaError, "API schema error"),
    ],
)
def test_value_errors_keep_their_message(error_type: type[Exception], message: str) -> None:
    error = error_type(message)
    assert str(error) == message
    assert isinstance(error, ValueError)


def test_datasource_engine_invoke_error_keeps_meta() -> None:
    meta = DatasourceInvokeMeta(time_cost=1.5, error="Engine failed")
    error = DatasourceEngineInvokeError(meta=meta)
    assert isinstance(error, Exception)
    assert error.meta == meta
    assert error.meta.time_cost == 1.5
    assert error.meta.error == "Engine failed"
