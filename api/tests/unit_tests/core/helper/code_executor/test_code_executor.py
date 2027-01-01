from __future__ import annotations

import json
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack
from typing import Any, cast

import httpx
import pytest
from pytest_mock import MockerFixture

from core.helper.code_executor import code_executor as code_executor_module
from core.helper.code_executor.python3.python3_transformer import Python3TemplateTransformer

SandboxResult = httpx.Response | Exception
SandboxClientInstaller = Callable[[SandboxResult | Sequence[SandboxResult]], list[httpx.Request]]


def test_execute_workflow_code_template_raises_for_unsupported_language() -> None:
    with pytest.raises(code_executor_module.CodeExecutionError, match="Unsupported language"):
        code_executor_module.CodeExecutor.execute_workflow_code_template(cast(Any, "ruby"), "print(1)", {})


@pytest.fixture
def sandbox_client(mocker: MockerFixture) -> Iterator[SandboxClientInstaller]:
    with ExitStack() as stack:

        def install(result: SandboxResult | Sequence[SandboxResult]) -> list[httpx.Request]:
            requests: list[httpx.Request] = []
            results: Iterator[SandboxResult] | None = iter(result) if isinstance(result, Sequence) else None
            single: SandboxResult | None = None if isinstance(result, Sequence) else result

            def send(request: httpx.Request) -> httpx.Response:
                requests.append(request)
                current = next(results) if results is not None else single
                assert current is not None
                if isinstance(current, Exception):
                    raise current
                return current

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
    sandbox_client: SandboxClientInstaller,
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
        (
            httpx.Response(503),
            "Code execution service is unavailable after 2 attempts; please check if the sandbox service is running.",
        ),
        (
            httpx.Response(500),
            "Failed to execute code, which is likely a network issue, please check if the sandbox service is running."
            " (status 500 from sandbox)",
        ),
        (
            httpx.ConnectTimeout("timeout"),
            "Failed to execute code, which is likely a network issue, please check if the sandbox service is running."
            " ( Error: timeout )",
        ),
        (httpx.Response(200, content=b"bad json"), "Failed to parse response"),
        (
            httpx.Response(200, json={"code": 1, "message": "boom", "data": {"stdout": "", "error": None}}),
            "Got error code: 1. Got error msg: boom",
        ),
        (
            httpx.Response(200, json={"code": 0, "message": "ok", "data": {"stdout": "", "error": "runtime failed"}}),
            "runtime failed",
        ),
    ],
    ids=["unavailable", "server-error", "timeout", "invalid-json", "sandbox-error-code", "runtime-error"],
)
def test_execute_code_reports_sandbox_failures(
    sandbox_client: SandboxClientInstaller,
    config_overrides: Callable[..., None],
    result: SandboxResult,
    message: str,
) -> None:
    config_overrides(CODE_EXECUTION_PROXY_RETRY_DELAY=None)
    sandbox_client(result)

    with pytest.raises(code_executor_module.CodeExecutionError) as exc_info:
        code_executor_module.CodeExecutor.execute_code(
            code_executor_module.CodeLanguage.PYTHON3, preload="", code="print(1)"
        )

    assert str(exc_info.value) == message


# Regression tests for #40603: the upstream proxy (typically nginx in front
# of the sandbox) can return transient 502 / 503 / 504 responses. Without
# retries, those leak to the user as "sandbox is unavailable" even when
# the sandbox is healthy. The retry loop should retry on the transient
# status codes and surface the real error only when every attempt
# fails.
def test_execute_code_retries_transient_502_then_succeeds(
    sandbox_client: SandboxClientInstaller,
    config_overrides: Callable[..., None],
) -> None:
    """A first 502 from the upstream proxy should be retried and the
    eventual 200 should be returned normally, no error leaked to the
    caller. Regression for #40603."""
    config_overrides(CODE_EXECUTION_PROXY_RETRY_DELAY=None)
    requests = sandbox_client(
        [
            httpx.Response(502),
            httpx.Response(200, json={"code": 0, "message": "ok", "data": {"stdout": "done", "error": None}}),
        ]
    )

    assert (
        code_executor_module.CodeExecutor.execute_code(
            code_executor_module.CodeLanguage.PYTHON3, preload="", code="print(1)"
        )
        == "done"
    )
    assert len(requests) == 2


def test_execute_code_retries_transient_503_then_succeeds(
    sandbox_client: SandboxClientInstaller,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(CODE_EXECUTION_PROXY_RETRY_DELAY=None)
    requests = sandbox_client(
        [
            httpx.Response(503),
            httpx.Response(200, json={"code": 0, "message": "ok", "data": {"stdout": "done", "error": None}}),
        ]
    )

    assert (
        code_executor_module.CodeExecutor.execute_code(
            code_executor_module.CodeLanguage.PYTHON3, preload="", code="print(1)"
        )
        == "done"
    )
    assert len(requests) == 2


def test_execute_code_raises_when_persistent_502_exhausts_retries(
    sandbox_client: SandboxClientInstaller,
    config_overrides: Callable[..., None],
) -> None:
    """If the upstream proxy keeps returning 502 after every retry, the
    final error should mention that the sandbox may be down so the user
    knows where to look. Regression for #40603."""
    config_overrides(CODE_EXECUTION_PROXY_RETRY_DELAY=None)
    requests = sandbox_client([httpx.Response(502) for _ in range(4)])

    with pytest.raises(code_executor_module.CodeExecutionError, match="sandbox service is running"):
        code_executor_module.CodeExecutor.execute_code(
            code_executor_module.CodeLanguage.PYTHON3, preload="", code="print(1)"
        )
    # Default retry count is 1, so the total attempts is 2
    # (initial + 1 retry).
    assert len(requests) == 2


def test_execute_code_does_not_retry_persistent_500(
    sandbox_client: SandboxClientInstaller,
    config_overrides: Callable[..., None],
) -> None:
    """A 500 from the sandbox itself isn't transient — don't burn
    retries on it. Regression for #40603 (retry only the proxy 502/503/504
    envelope, not arbitrary 5xx)."""
    config_overrides(CODE_EXECUTION_PROXY_RETRY_DELAY=None)
    requests = sandbox_client([httpx.Response(500)])

    with pytest.raises(code_executor_module.CodeExecutionError, match="likely a network issue"):
        code_executor_module.CodeExecutor.execute_code(
            code_executor_module.CodeLanguage.PYTHON3, preload="", code="print(1)"
        )
    assert len(requests) == 1


def test_execute_code_retry_count_zero_disables_retries(
    sandbox_client: SandboxClientInstaller,
    config_overrides: Callable[..., None],
) -> None:
    config_overrides(CODE_EXECUTION_PROXY_RETRY_COUNT=0, CODE_EXECUTION_PROXY_RETRY_DELAY=None)
    requests = sandbox_client(
        [
            httpx.Response(502),
            httpx.Response(200, json={"code": 0, "message": "ok", "data": {"stdout": "done", "error": None}}),
        ]
    )

    with pytest.raises(code_executor_module.CodeExecutionError, match="sandbox service is running"):
        code_executor_module.CodeExecutor.execute_code(
            code_executor_module.CodeLanguage.PYTHON3, preload="", code="print(1)"
        )
    assert len(requests) == 1
