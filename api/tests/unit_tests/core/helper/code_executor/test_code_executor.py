from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from contextlib import ExitStack
from typing import Any, cast

import httpx
import pytest
from pytest_mock import MockerFixture

from core.helper.code_executor import code_executor as code_executor_module
from core.helper.code_executor.python3.python3_transformer import Python3TemplateTransformer


def test_execute_workflow_code_template_raises_for_unsupported_language() -> None:
    with pytest.raises(code_executor_module.CodeExecutionError, match="Unsupported language"):
        code_executor_module.CodeExecutor.execute_workflow_code_template(cast(Any, "ruby"), "print(1)", {})


@pytest.fixture
def sandbox_client(mocker: MockerFixture) -> Iterator[Callable[[httpx.Response | Exception], list[httpx.Request]]]:
    with ExitStack() as stack:

        def install(result: httpx.Response | Exception) -> list[httpx.Request]:
            requests: list[httpx.Request] = []

            def send(request: httpx.Request) -> httpx.Response:
                requests.append(request)
                if isinstance(result, Exception):
                    raise result
                return result

            client = stack.enter_context(httpx.Client(transport=httpx.MockTransport(send)))
            mocker.patch("core.helper.code_executor.code_executor.get_pooled_http_client", return_value=client)
            return requests

        yield install


def test_execute_workflow_code_template_uses_transformer(mocker: MockerFixture) -> None:
    transform = mocker.spy(Python3TemplateTransformer, "transform_caller")
    execute_mock = mocker.patch.object(
        code_executor_module.CodeExecutor,
        "execute_code",
        return_value='<<RESULT>>{"result":"ok"}<<RESULT>>',
    )
    code = "def main(a): return {'result': a}"
    language = code_executor_module.CodeLanguage.PYTHON3

    result = code_executor_module.CodeExecutor.execute_workflow_code_template(language, code, {"a": 1})

    assert result == {"result": "ok"}
    transform.assert_called_once_with(code, {"a": 1})
    runner, preload = transform.spy_return
    assert code in runner
    execute_mock.assert_called_once_with(language, preload, runner)


def test_execute_code_returns_stdout_on_success(
    sandbox_client: Callable[[httpx.Response | Exception], list[httpx.Request]],
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(CODE_EXECUTION_API_KEY="sandbox-key")
    response = httpx.Response(200, json={"code": 0, "message": "ok", "data": {"stdout": "done", "error": None}})
    requests = sandbox_client(response)

    assert (
        code_executor_module.CodeExecutor.execute_code(
            code_executor_module.CodeLanguage.PYTHON3, preload="", code="print(1)"
        )
        == "done"
    )
    assert len(requests) == 1
    assert requests[0].method == "POST"
    assert requests[0].url.path == "/v1/sandbox/run"
    assert requests[0].headers["X-Api-Key"] == "sandbox-key"
    assert json.loads(requests[0].content) == {
        "language": "python3",
        "code": "print(1)",
        "preload": "",
        "enable_network": True,
    }


@pytest.mark.parametrize(
    ("result", "message"),
    [
        (httpx.Response(503), "Code execution service is unavailable"),
        (
            httpx.Response(500),
            "Failed to execute code, which is likely a network issue, please check if the sandbox service is running."
            " ( Error: Failed to execute code, got status code 500, please check if the sandbox service is running )",
        ),
        (
            httpx.ConnectTimeout("timeout"),
            "Failed to execute code, which is likely a network issue, please check if the sandbox service is running."
            " ( Error: timeout )",
        ),
        (httpx.Response(200, content=b"bad json"), "Failed to parse response"),
        (httpx.Response(200, json=None), "Failed to parse response"),
        (httpx.Response(200, json=[]), "Failed to parse response"),
        (httpx.Response(200, json="error"), "Failed to parse response"),
        (
            httpx.Response(200, json={"code": 1, "message": "boom", "data": {"stdout": "", "error": None}}),
            "Got error code: 1. Got error msg: boom",
        ),
        (
            httpx.Response(200, json={"code": 0, "message": "ok", "data": {"stdout": "", "error": "runtime failed"}}),
            "runtime failed",
        ),
    ],
    ids=[
        "unavailable",
        "server-error",
        "timeout",
        "invalid-json",
        "null-json",
        "list-json",
        "string-json",
        "sandbox-error-code",
        "runtime-error",
    ],
)
def test_execute_code_reports_sandbox_failures(
    sandbox_client: Callable[[httpx.Response | Exception], list[httpx.Request]],
    result: httpx.Response | Exception,
    message: str,
) -> None:
    sandbox_client(result)

    with pytest.raises(code_executor_module.CodeExecutionError) as exc_info:
        code_executor_module.CodeExecutor.execute_code(
            code_executor_module.CodeLanguage.PYTHON3, preload="", code="print(1)"
        )

    assert str(exc_info.value) == message
