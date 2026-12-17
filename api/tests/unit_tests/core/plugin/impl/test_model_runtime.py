"""Unit tests for the plugin-backed model runtime adapter."""

from __future__ import annotations

import datetime
import inspect
import uuid
from collections import defaultdict
from collections.abc import Callable, Generator
from unittest.mock import call, patch, sentinel

import pytest
from redis import Redis
from redis.lock import Lock

from core.app.llm.output_cap import resolve_metered_output_cap
from core.app.llm.usage_capture import RawLLMUsageTracker, capture_raw_llm_usage, stream_with_usage_capture
from core.plugin.entities.plugin import PluginInstallationSource
from core.plugin.entities.plugin_daemon import PluginModelProviderEntity
from core.plugin.impl import model_runtime as model_runtime_module
from core.plugin.impl.model import PluginModelClient
from core.plugin.impl.model_runtime import TENANT_SCOPE_SCHEMA_CACHE_USER_ID, PluginModelRuntime
from core.plugin.impl.model_runtime_factory import create_plugin_model_runtime
from core.plugin.plugin_service import PluginService
from graphon.model_runtime.entities.common_entities import I18nObject
from graphon.model_runtime.entities.llm_entities import (
    LLMPollingResult,
    LLMPollingStatus,
    LLMResultChunk,
    LLMResultChunkDelta,
    LLMUsage,
)
from graphon.model_runtime.entities.message_entities import AssistantPromptMessage, PromptMessageTool
from graphon.model_runtime.entities.model_entities import (
    AIModelEntity,
    FetchFrom,
    ModelType,
    ParameterRule,
    ParameterType,
)
from graphon.model_runtime.entities.provider_entities import ConfigurateMethod, ProviderEntity
from graphon.model_runtime.protocols.tts_runtime import TTSChunk


def _recording_model_client(
    monkeypatch: pytest.MonkeyPatch,
) -> tuple[
    PluginModelClient,
    dict[str, object],
    dict[str, list[tuple[tuple[object, ...], dict[str, object]]]],
]:
    """Use a real client with isolated provider I/O and exact invocation records."""
    client = PluginModelClient()
    results: dict[str, object] = {"fetch_model_providers": [_build_plugin_model_provider(tenant_id="tenant")]}
    calls: dict[str, list[tuple[tuple[object, ...], dict[str, object]]]] = defaultdict(list)

    def recorder(method: Callable[..., object]) -> Callable[..., object]:
        signature = inspect.signature(method)
        operation = method.__name__

        def record(*args: object, **kwargs: object) -> object:
            signature.bind(*args, **kwargs)
            calls[operation].append((args, kwargs))
            if operation not in results:
                raise AssertionError(f"No result configured for {operation}")
            return results[operation]

        return record

    for method in (
        client.fetch_model_providers,
        client.validate_provider_credentials,
        client.invoke_llm,
        client.start_llm_polling,
        client.check_llm_polling,
        client.invoke_tts,
        client.get_model_schema,
        client.get_llm_num_tokens,
    ):
        monkeypatch.setattr(client, method.__name__, recorder(method))
    return client, results, calls


def _redis_cache(monkeypatch: pytest.MonkeyPatch) -> tuple[Redis[bytes], list[tuple[str, int, str]]]:
    redis = Redis()
    values: dict[str, str] = {}
    writes: list[tuple[str, int, str]] = []

    def setex(key: str, ttl: int, value: str) -> None:
        values[key] = value
        writes.append((key, ttl, value))

    def lock(name: str, *, timeout: int, sleep: float) -> Lock:
        result = Lock(redis, name, timeout=timeout, sleep=sleep)

        def acquire(*, blocking: bool = True, blocking_timeout: float | None = None) -> bool:
            del blocking, blocking_timeout
            if name in values:
                return False
            values[name] = "locked"
            return True

        monkeypatch.setattr(result, "acquire", acquire)
        monkeypatch.setattr(result, "release", lambda: values.pop(name, None))
        return result

    monkeypatch.setattr(redis, "get", values.get)
    monkeypatch.setattr(redis, "mget", lambda keys: [values.get(key) for key in keys])
    monkeypatch.setattr(redis, "setex", setex)
    monkeypatch.setattr(redis, "delete", lambda key: values.pop(key, None))
    monkeypatch.setattr(redis, "lock", lock)
    return redis, writes


def _build_model_schema() -> AIModelEntity:
    return AIModelEntity(
        model="gpt-4o-mini",
        label=I18nObject(en_US="GPT-4o mini"),
        model_type=ModelType.LLM,
        fetch_from=FetchFrom.PREDEFINED_MODEL,
        model_properties={},
    )


def _build_plugin_model_provider(*, tenant_id: str, provider: str = "openai") -> PluginModelProviderEntity:
    return PluginModelProviderEntity(
        id=uuid.uuid4().hex,
        created_at=datetime.datetime.now(),
        updated_at=datetime.datetime.now(),
        provider=provider,
        tenant_id=tenant_id,
        plugin_unique_identifier=f"langgenius/{provider}:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        plugin_id=f"langgenius/{provider}",
        installation_source=PluginInstallationSource.Marketplace,
        declaration=ProviderEntity(
            provider=provider,
            label=I18nObject(en_US=provider.title()),
            supported_model_types=[],
            configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
        ),
    )


class TestPluginModelRuntime:
    """Validate the adapter keeps plugin-specific routing out of the runtime port."""

    def test_fetch_model_providers_returns_runtime_entities(self, monkeypatch: pytest.MonkeyPatch) -> None:
        client, client_results, client_calls = _recording_model_client(monkeypatch)
        client_results["fetch_model_providers"] = [
            PluginModelProviderEntity(
                id=uuid.uuid4().hex,
                created_at=datetime.datetime.now(),
                updated_at=datetime.datetime.now(),
                provider="openai",
                tenant_id="tenant",
                plugin_unique_identifier="langgenius/openai:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                plugin_id="langgenius/openai",
                installation_source=PluginInstallationSource.Marketplace,
                declaration=ProviderEntity(
                    provider="openai",
                    label=I18nObject(en_US="OpenAI"),
                    supported_model_types=[],
                    configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
                ),
            )
        ]
        runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)

        providers = runtime.fetch_model_providers()

        assert len(providers) == 1
        assert providers[0].provider == "langgenius/openai/openai"
        assert providers[0].provider_name == "openai"
        assert providers[0].label.en_us == "OpenAI"
        assert client_calls["fetch_model_providers"] == [call("tenant")]

    def test_fetch_model_providers_only_exposes_short_name_for_canonical_provider(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        client, client_results, _client_calls = _recording_model_client(monkeypatch)
        client_results["fetch_model_providers"] = [
            PluginModelProviderEntity(
                id=uuid.uuid4().hex,
                created_at=datetime.datetime.now(),
                updated_at=datetime.datetime.now(),
                provider="openai",
                tenant_id="tenant",
                plugin_unique_identifier="acme/openai/openai",
                plugin_id="acme/openai",
                installation_source=PluginInstallationSource.Marketplace,
                declaration=ProviderEntity(
                    provider="openai",
                    label=I18nObject(en_US="Acme OpenAI"),
                    supported_model_types=[],
                    configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
                ),
            ),
            PluginModelProviderEntity(
                id=uuid.uuid4().hex,
                created_at=datetime.datetime.now(),
                updated_at=datetime.datetime.now(),
                provider="openai",
                tenant_id="tenant",
                plugin_unique_identifier="langgenius/openai:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
                plugin_id="langgenius/openai",
                installation_source=PluginInstallationSource.Marketplace,
                declaration=ProviderEntity(
                    provider="openai",
                    label=I18nObject(en_US="OpenAI"),
                    supported_model_types=[],
                    configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
                ),
            ),
        ]
        runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)

        providers = runtime.fetch_model_providers()

        provider_aliases = {provider.provider: provider.provider_name for provider in providers}
        assert provider_aliases["acme/openai/openai"] == ""
        assert provider_aliases["langgenius/openai/openai"] == "openai"

    def test_fetch_model_providers_keeps_google_alias_on_canonical_gemini_provider(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        client, client_results, _client_calls = _recording_model_client(monkeypatch)
        client_results["fetch_model_providers"] = [
            PluginModelProviderEntity(
                id=uuid.uuid4().hex,
                created_at=datetime.datetime.now(),
                updated_at=datetime.datetime.now(),
                provider="google",
                tenant_id="tenant",
                plugin_unique_identifier="langgenius/gemini/google",
                plugin_id="langgenius/gemini",
                installation_source=PluginInstallationSource.Marketplace,
                declaration=ProviderEntity(
                    provider="google",
                    label=I18nObject(en_US="Google"),
                    supported_model_types=[],
                    configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
                ),
            )
        ]
        runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)

        providers = runtime.fetch_model_providers()

        assert providers[0].provider == "langgenius/gemini/google"
        assert providers[0].provider_name == "google"

    def test_validate_provider_credentials_resolves_plugin_fields(self, monkeypatch: pytest.MonkeyPatch) -> None:
        client, client_results, client_calls = _recording_model_client(monkeypatch)
        client_results["validate_provider_credentials"] = True
        runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)
        runtime.fetch_model_providers()

        runtime.validate_provider_credentials(
            provider="langgenius/openai/openai",
            credentials={"api_key": "secret"},
        )

        assert client_calls["validate_provider_credentials"] == [
            call(
                tenant_id="tenant",
                user_id="user",
                plugin_id="langgenius/openai",
                provider="openai",
                credentials={"api_key": "secret"},
                plugin_unique_identifier="langgenius/openai:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            )
        ]

    def test_invoke_llm_resolves_plugin_fields(self, monkeypatch: pytest.MonkeyPatch) -> None:
        client, client_results, client_calls = _recording_model_client(monkeypatch)
        usage = LLMUsage.empty_usage()
        client_results["invoke_llm"] = iter(
            [
                LLMResultChunk(
                    model="gpt-4o-mini",
                    prompt_messages=[],
                    system_fingerprint="fp-plugin",
                    delta=LLMResultChunkDelta(
                        index=0,
                        message=AssistantPromptMessage(content="plugin "),
                    ),
                ),
                LLMResultChunk(
                    model="gpt-4o-mini",
                    prompt_messages=[],
                    system_fingerprint="fp-plugin",
                    delta=LLMResultChunkDelta(
                        index=1,
                        message=AssistantPromptMessage(content="response"),
                        usage=usage,
                        finish_reason="stop",
                    ),
                ),
            ]
        )
        runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)
        runtime.fetch_model_providers()

        result = runtime.invoke_llm(
            provider="langgenius/openai/openai",
            model="gpt-4o-mini",
            credentials={"api_key": "secret"},
            model_parameters={"temperature": 0.3},
            prompt_messages=[],
            tools=None,
            stop=None,
            stream=False,
        )

        assert result.model == "gpt-4o-mini"
        assert result.prompt_messages == []
        assert result.message.content == "plugin response"
        assert result.usage == usage
        assert result.system_fingerprint == "fp-plugin"
        assert client_calls["invoke_llm"] == [
            call(
                tenant_id="tenant",
                user_id="user",
                plugin_id="langgenius/openai",
                provider="openai",
                model="gpt-4o-mini",
                credentials={"api_key": "secret"},
                model_parameters={"temperature": 0.3},
                prompt_messages=[],
                tools=None,
                stop=None,
                stream=False,
                plugin_unique_identifier="langgenius/openai:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            )
        ]

    def test_invoke_llm_forwards_string_app_id_from_request_metadata(self, monkeypatch: pytest.MonkeyPatch) -> None:
        client, client_results, client_calls = _recording_model_client(monkeypatch)
        client_results["invoke_llm"] = iter([])
        runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)
        runtime.fetch_model_providers()

        result = runtime.invoke_llm(
            provider="langgenius/openai/openai",
            model="gpt-4o-mini",
            credentials={"api_key": "secret"},
            model_parameters={"temperature": 0.3},
            prompt_messages=[],
            tools=None,
            stop=None,
            stream=True,
            request_metadata={"app_id": "app-1"},
        )

        assert list(result) == []
        assert client_calls["invoke_llm"] == [
            call(
                tenant_id="tenant",
                user_id="user",
                plugin_id="langgenius/openai",
                provider="openai",
                model="gpt-4o-mini",
                credentials={"api_key": "secret"},
                model_parameters={"temperature": 0.3},
                prompt_messages=[],
                tools=None,
                stop=None,
                stream=True,
                app_id="app-1",
                plugin_unique_identifier="langgenius/openai:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            )
        ]

    def test_invoke_llm_ignores_non_string_app_id_request_metadata(self, monkeypatch: pytest.MonkeyPatch) -> None:
        client, client_results, client_calls = _recording_model_client(monkeypatch)
        client_results["invoke_llm"] = iter([])
        runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)

        result = runtime.invoke_llm(
            provider="langgenius/openai/openai",
            model="gpt-4o-mini",
            credentials={"api_key": "secret"},
            model_parameters={"temperature": 0.3},
            prompt_messages=[],
            tools=None,
            stop=None,
            stream=True,
            request_metadata={"app_id": 123},
        )

        assert result is client_results["invoke_llm"]
        assert "app_id" not in client_calls["invoke_llm"][-1][1]

    def test_invoke_llm_returns_plugin_stream_directly(self, monkeypatch: pytest.MonkeyPatch) -> None:
        client, client_results, client_calls = _recording_model_client(monkeypatch)
        stream_result = iter([])
        client_results["invoke_llm"] = stream_result
        runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)
        runtime.fetch_model_providers()

        result = runtime.invoke_llm(
            provider="langgenius/openai/openai",
            model="gpt-4o-mini",
            credentials={"api_key": "secret"},
            model_parameters={"temperature": 0.3},
            prompt_messages=[],
            tools=None,
            stop=("END",),
            stream=True,
        )

        assert result is stream_result
        assert client_calls["invoke_llm"] == [
            call(
                tenant_id="tenant",
                user_id="user",
                plugin_id="langgenius/openai",
                provider="openai",
                model="gpt-4o-mini",
                credentials={"api_key": "secret"},
                model_parameters={"temperature": 0.3},
                prompt_messages=[],
                tools=None,
                stop=["END"],
                stream=True,
                plugin_unique_identifier="langgenius/openai:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            )
        ]

    @pytest.mark.parametrize("explicit_usage", [False, True])
    def test_non_stream_observes_raw_usage_before_normalization(
        self, monkeypatch: pytest.MonkeyPatch, explicit_usage: bool
    ) -> None:
        client, results, calls = _recording_model_client(monkeypatch)
        zero = LLMUsage.empty_usage()
        chunk = LLMResultChunk(
            model="gpt-4o-mini",
            delta=LLMResultChunkDelta(
                index=0,
                message=AssistantPromptMessage(content="response"),
                usage=zero if explicit_usage else None,
            ),
        )
        results["invoke_llm"] = (item for item in [chunk])
        runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)
        runtime.fetch_model_providers()
        tracker = RawLLMUsageTracker()
        schema = _build_model_schema()
        schema.parameter_rules = [
            ParameterRule(name="max_tokens", type=ParameterType.INT, label=I18nObject(en_US="Max tokens"), max=16384)
        ]
        cap = resolve_metered_output_cap(schema, {"max_completion_tokens": 20000, "temperature": 0.2})
        with capture_raw_llm_usage(tracker):
            result = runtime.invoke_llm(
                provider="langgenius/openai/openai",
                model="gpt-4o-mini",
                credentials={},
                model_parameters=cap.enforced_model_parameters,
                prompt_messages=[],
                tools=None,
                stop=None,
                stream=False,
            )
        # Graphon normalizes both cases to a zero-usage result, but the raw
        # tracker must preserve the distinction.
        assert result.usage == zero
        assert tracker.usage_present is explicit_usage
        assert tracker.latest_usage == (zero if explicit_usage else None)
        assert calls["invoke_llm"][0][1]["model_parameters"] == {
            "max_tokens": cap.effective_output_cap,
            "temperature": 0.2,
        }
        assert cap.effective_output_cap == 16384

    @pytest.mark.parametrize("explicit_usage", [False, True])
    def test_non_stream_failure_keeps_usage_already_observed(
        self, monkeypatch: pytest.MonkeyPatch, explicit_usage: bool
    ) -> None:
        client, results, _ = _recording_model_client(monkeypatch)
        closed: list[bool] = []
        usage = LLMUsage.from_metadata({"prompt_tokens": 100, "completion_tokens": 25})

        def raw() -> Generator[LLMResultChunk]:
            try:
                yield LLMResultChunk(
                    model="gpt-4o-mini",
                    delta=LLMResultChunkDelta(
                        index=0, message=AssistantPromptMessage(), usage=usage if explicit_usage else None
                    ),
                )
                raise TimeoutError("provider timeout")
            finally:
                closed.append(True)

        results["invoke_llm"] = raw()
        runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)
        runtime.fetch_model_providers()
        tracker = RawLLMUsageTracker()
        with capture_raw_llm_usage(tracker), pytest.raises(TimeoutError, match="provider timeout"):
            runtime.invoke_llm(
                provider="langgenius/openai/openai",
                model="gpt-4o-mini",
                credentials={},
                model_parameters={},
                prompt_messages=[],
                tools=None,
                stop=None,
                stream=False,
            )
        assert closed == [True]
        assert tracker.usage_present is explicit_usage
        assert tracker.latest_usage == (usage if explicit_usage else None)

    @pytest.mark.parametrize("usage_kind", ["absent", "zero", "cumulative"])
    def test_stream_observes_each_raw_chunk_before_delivery(
        self, monkeypatch: pytest.MonkeyPatch, usage_kind: str
    ) -> None:
        client, results, _ = _recording_model_client(monkeypatch)
        events: list[str] = []
        middle = LLMUsage.from_metadata({"prompt_tokens": 100, "completion_tokens": 25})
        latest = (
            LLMUsage.from_metadata({"prompt_tokens": 100, "completion_tokens": 50})
            if usage_kind == "cumulative"
            else LLMUsage.empty_usage()
            if usage_kind == "zero"
            else None
        )

        def raw() -> Generator[LLMResultChunk]:
            try:
                for index, usage in enumerate([None, middle if usage_kind == "cumulative" else None, latest]):
                    events.append(f"chunk {index}")
                    yield LLMResultChunk(
                        model="gpt-4o-mini",
                        delta=LLMResultChunkDelta(
                            index=index, message=AssistantPromptMessage(content="x"), usage=usage
                        ),
                    )
            finally:
                events.append("closed")

        results["invoke_llm"] = raw()
        runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)
        runtime.fetch_model_providers()
        tracker = RawLLMUsageTracker()
        finalized: list[RawLLMUsageTracker] = []

        def invoke() -> Generator[LLMResultChunk]:
            return runtime.invoke_llm(
                provider="langgenius/openai/openai",
                model="gpt-4o-mini",
                credentials={},
                model_parameters={},
                prompt_messages=[],
                tools=None,
                stop=None,
                stream=True,
            )

        stream = stream_with_usage_capture(invoke, tracker, lambda observed, _success: finalized.append(observed))
        assert next(stream).delta.usage is None
        assert events == ["chunk 0"]
        assert not tracker.usage_present
        next(stream)
        assert events == ["chunk 0", "chunk 1"]
        assert tracker.latest_usage == (middle if usage_kind == "cumulative" else None)
        delivered = next(stream)
        assert events == ["chunk 0", "chunk 1", "chunk 2"]
        assert tracker.latest_usage == latest
        assert tracker.usage_present is (latest is not None)
        if delivered.delta.usage is not None:
            delivered.delta.usage.prompt_tokens = 999
            assert tracker.latest_usage is not None
            assert tracker.latest_usage.prompt_tokens != 999
        assert list(stream) == []
        assert events[-1] == "closed"
        assert finalized == [tracker]

    def test_start_llm_polling_resolves_plugin_fields(self, monkeypatch: pytest.MonkeyPatch) -> None:
        client, client_results, client_calls = _recording_model_client(monkeypatch)
        polling_result = LLMPollingResult(
            status=LLMPollingStatus.RUNNING,
            plugin_state={"task_id": "poll-1"},
            next_check_after_seconds=2,
        )
        client_results["start_llm_polling"] = polling_result
        runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)
        runtime.fetch_model_providers()

        result = runtime.start_llm_polling(
            provider="langgenius/openai/openai",
            model="gpt-4o-mini",
            credentials={"api_key": "secret"},
            model_parameters={"temperature": 0.2},
            prompt_messages=[],
            tools=None,
            stop=("END",),
            json_schema={"type": "object"},
        )

        assert result == polling_result
        assert client_calls["start_llm_polling"] == [
            call(
                tenant_id="tenant",
                user_id="user",
                plugin_id="langgenius/openai",
                provider="openai",
                model="gpt-4o-mini",
                credentials={"api_key": "secret"},
                prompt_messages=[],
                model_parameters={"temperature": 0.2},
                tools=None,
                stop=["END"],
                json_schema={"type": "object"},
                plugin_unique_identifier="langgenius/openai:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            )
        ]

    def test_check_llm_polling_resolves_plugin_fields(self, monkeypatch: pytest.MonkeyPatch) -> None:
        client, client_results, client_calls = _recording_model_client(monkeypatch)
        polling_result = LLMPollingResult(
            status=LLMPollingStatus.SUCCEEDED,
            result=model_runtime_module.LLMResult(
                model="gpt-4o-mini",
                prompt_messages=[],
                message=AssistantPromptMessage(content="done"),
                usage=LLMUsage.empty_usage(),
            ),
        )
        client_results["check_llm_polling"] = polling_result
        runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)
        runtime.fetch_model_providers()

        result = runtime.check_llm_polling(
            provider="langgenius/openai/openai",
            model="gpt-4o-mini",
            credentials={"api_key": "secret"},
            plugin_state={"task_id": "poll-1"},
        )

        assert result == polling_result
        assert client_calls["check_llm_polling"] == [
            call(
                tenant_id="tenant",
                user_id="user",
                plugin_id="langgenius/openai",
                provider="openai",
                model="gpt-4o-mini",
                credentials={"api_key": "secret"},
                plugin_state={"task_id": "poll-1"},
                plugin_unique_identifier="langgenius/openai:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            )
        ]

    def test_invoke_llm_rejects_per_call_user_override(self, monkeypatch: pytest.MonkeyPatch) -> None:
        client, client_results, client_calls = _recording_model_client(monkeypatch)
        client_results["invoke_llm"] = sentinel.result
        runtime = PluginModelRuntime(
            tenant_id="tenant", user_id="bound-user", client=client, plugin_service=PluginService
        )

        with pytest.raises(TypeError, match="unexpected keyword argument 'user_id'"):
            runtime.invoke_llm(  # type: ignore[call-arg]
                provider="langgenius/openai/openai",
                model="gpt-4o-mini",
                credentials={"api_key": "secret"},
                model_parameters={"temperature": 0.3},
                prompt_messages=[],
                tools=None,
                stop=None,
                stream=False,
                user_id="request-user",
            )

        assert not client_calls["invoke_llm"]

    def test_invoke_tts_uses_bound_runtime_user_when_runtime_is_unbound(self, monkeypatch: pytest.MonkeyPatch) -> None:
        client, client_results, client_calls = _recording_model_client(monkeypatch)
        client_results["invoke_tts"] = iter([b"chunk"])
        runtime = PluginModelRuntime(tenant_id="tenant", user_id=None, client=client, plugin_service=PluginService)
        runtime.fetch_model_providers()

        result = runtime.invoke_tts(
            provider="langgenius/openai/openai",
            model="tts-1",
            credentials={"api_key": "secret"},
            content_text="hello",
            voice="alloy",
        )

        assert list(result) == [TTSChunk(data=b"chunk", mime_type=None)]
        assert client_calls["invoke_tts"] == [
            call(
                tenant_id="tenant",
                user_id=None,
                plugin_id="langgenius/openai",
                provider="openai",
                model="tts-1",
                credentials={"api_key": "secret"},
                content_text="hello",
                voice="alloy",
                plugin_unique_identifier="langgenius/openai:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            )
        ]

    def test_fetch_model_providers_does_not_keep_bound_runtime_cache(
        self, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
    ) -> None:
        client, client_results, client_calls = _recording_model_client(monkeypatch)
        client_results["fetch_model_providers"] = list[object]()
        from core.plugin import plugin_service as plugin_service_module

        redis = Redis()
        lock = redis.lock("provider-test")
        monkeypatch.setattr(lock, "acquire", lambda **_kwargs: True)
        monkeypatch.setattr(lock, "release", lambda: None)
        monkeypatch.setattr(redis, "get", lambda _key: None)
        monkeypatch.setattr(redis, "mget", lambda _keys: [None])
        monkeypatch.setattr(redis, "delete", lambda _key: None)
        monkeypatch.setattr(redis, "setex", lambda _key, _ttl, _value: None)
        monkeypatch.setattr(redis, "lock", lambda *_args, **_kwargs: lock)
        monkeypatch.setattr(plugin_service_module, "redis_client", redis)
        config_overrides(PLUGIN_MODEL_PROVIDERS_CACHE_TTL=0)
        runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)

        runtime.fetch_model_providers()
        runtime.fetch_model_providers()

        assert len(client_calls["fetch_model_providers"]) == 2

    def test_fetch_model_providers_uses_tenant_ttl_cache_across_runtime_instances(
        self, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(PLUGIN_MODEL_PROVIDERS_CACHE_TTL=300)
        redis, writes = _redis_cache(monkeypatch)
        from core.plugin import plugin_service as plugin_service_module

        monkeypatch.setattr(plugin_service_module, "redis_client", redis)
        first_client, first_client_results, first_client_calls = _recording_model_client(monkeypatch)
        first_client_results["fetch_model_providers"] = [_build_plugin_model_provider(tenant_id="tenant")]
        second_client, _second_client_results, second_client_calls = _recording_model_client(monkeypatch)
        first_runtime = PluginModelRuntime(
            tenant_id="tenant", user_id="user-a", client=first_client, plugin_service=PluginService
        )
        second_runtime = PluginModelRuntime(
            tenant_id="tenant", user_id="user-b", client=second_client, plugin_service=PluginService
        )

        first_providers = first_runtime.fetch_model_providers()
        second_providers = second_runtime.fetch_model_providers()

        assert [provider.provider for provider in first_providers] == ["langgenius/openai/openai"]
        assert [provider.provider for provider in second_providers] == ["langgenius/openai/openai"]
        assert first_client_calls["fetch_model_providers"] == [call("tenant")]
        assert not second_client_calls["fetch_model_providers"]
        assert writes[0][1] == 300

    def test_fetch_model_providers_cache_is_tenant_isolated(
        self, monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
    ) -> None:
        config_overrides(PLUGIN_MODEL_PROVIDERS_CACHE_TTL=300)
        redis, writes = _redis_cache(monkeypatch)
        from core.plugin import plugin_service as plugin_service_module

        monkeypatch.setattr(plugin_service_module, "redis_client", redis)
        first_client, first_client_results, first_client_calls = _recording_model_client(monkeypatch)
        first_client_results["fetch_model_providers"] = [_build_plugin_model_provider(tenant_id="tenant-a")]
        second_client, second_client_results, second_client_calls = _recording_model_client(monkeypatch)
        second_client_results["fetch_model_providers"] = [_build_plugin_model_provider(tenant_id="tenant-b")]
        first_runtime = PluginModelRuntime(
            tenant_id="tenant-a", user_id="user", client=first_client, plugin_service=PluginService
        )
        second_runtime = PluginModelRuntime(
            tenant_id="tenant-b", user_id="user", client=second_client, plugin_service=PluginService
        )

        first_providers = first_runtime.fetch_model_providers()
        second_providers = second_runtime.fetch_model_providers()

        assert [provider.provider for provider in first_providers] == ["langgenius/openai/openai"]
        assert [provider.provider for provider in second_providers] == ["langgenius/openai/openai"]
        assert first_client_calls["fetch_model_providers"] == [call("tenant-a")]
        assert second_client_calls["fetch_model_providers"] == [call("tenant-b")]
        assert len(writes) == 2

    def test_fetch_model_providers_delegates_cache_to_injected_plugin_service(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        client, _client_results, client_calls = _recording_model_client(monkeypatch)
        service_result = [
            ProviderEntity(
                provider="langgenius/openai/openai",
                label=I18nObject(en_US="OpenAI"),
                supported_model_types=[],
                configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            )
        ]
        calls: list[tuple[str, PluginModelClient]] = []

        def fetch_plugin_model_providers(*, tenant_id: str, client: PluginModelClient) -> list[ProviderEntity]:
            calls.append((tenant_id, client))
            return service_result

        monkeypatch.setattr(PluginService, "fetch_plugin_model_providers", fetch_plugin_model_providers)

        runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)

        result = runtime.fetch_model_providers()

        assert result is service_result
        assert calls == [("tenant", client)]
        assert not client_calls["fetch_model_providers"]


def test_create_plugin_model_runtime_without_user_context() -> None:
    runtime = create_plugin_model_runtime(tenant_id="tenant")

    assert runtime.user_id is None


def test_plugin_model_runtime_requires_client() -> None:
    with pytest.raises(ValueError, match="client is required"):
        PluginModelRuntime(tenant_id="tenant", user_id="user", client=None, plugin_service=PluginService)  # type: ignore[arg-type]


def test_plugin_model_runtime_requires_plugin_service() -> None:
    with pytest.raises(ValueError, match="plugin_service is required"):
        PluginModelRuntime(
            tenant_id="tenant",
            user_id="user",
            client=PluginModelClient(),
            plugin_service=None,  # type: ignore[arg-type]
        )


def test_get_model_schema_uses_cached_schema_without_hitting_client(monkeypatch: pytest.MonkeyPatch) -> None:
    client, _client_results, client_calls = _recording_model_client(monkeypatch)
    schema = _build_model_schema()
    redis = Redis()
    monkeypatch.setattr(redis, "get", lambda _key: schema.model_dump_json())
    monkeypatch.setattr(model_runtime_module, "redis_client", redis)

    runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)
    result = runtime.get_model_schema(
        provider="langgenius/openai/openai",
        model_type=ModelType.LLM,
        model="gpt-4o-mini",
        credentials={"api_key": "secret"},
    )

    assert result == schema
    assert not client_calls["get_model_schema"]


def test_structured_output_adapter_invokes_bound_runtime_streaming(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = create_plugin_model_runtime(tenant_id="tenant", user_id="user")
    calls: list[dict[str, object]] = []

    def invoke_llm(**kwargs: object) -> object:
        calls.append(kwargs)
        return sentinel.stream_result

    monkeypatch.setattr(runtime, "invoke_llm", invoke_llm)
    adapter = model_runtime_module._PluginStructuredOutputModelInstance(
        runtime=runtime,
        provider="langgenius/openai/openai",
        model="gpt-4o-mini",
        credentials={"api_key": "secret"},
    )
    tool = PromptMessageTool(name="lookup", description="Look up a value", parameters={})

    result = adapter.invoke_llm(
        prompt_messages=[],
        model_parameters=None,
        tools=[tool],
        stop=["END"],
        stream=True,
        callbacks=sentinel.callbacks,
    )

    assert result is sentinel.stream_result
    assert calls == [
        {
            "provider": "langgenius/openai/openai",
            "model": "gpt-4o-mini",
            "credentials": {"api_key": "secret"},
            "model_parameters": {},
            "prompt_messages": [],
            "tools": [tool],
            "stop": ["END"],
            "stream": True,
        }
    ]


def test_structured_output_adapter_invokes_bound_runtime_non_streaming(monkeypatch: pytest.MonkeyPatch) -> None:
    runtime = create_plugin_model_runtime(tenant_id="tenant", user_id="user")
    calls: list[dict[str, object]] = []

    def invoke_llm(**kwargs: object) -> object:
        calls.append(kwargs)
        return sentinel.result

    monkeypatch.setattr(runtime, "invoke_llm", invoke_llm)
    adapter = model_runtime_module._PluginStructuredOutputModelInstance(
        runtime=runtime,
        provider="langgenius/openai/openai",
        model="gpt-4o-mini",
        credentials={"api_key": "secret"},
    )

    result = adapter.invoke_llm(
        prompt_messages=[],
        model_parameters={"temperature": 0},
        tools=None,
        stop=None,
        stream=False,
    )

    assert result is sentinel.result
    assert calls == [
        {
            "provider": "langgenius/openai/openai",
            "model": "gpt-4o-mini",
            "credentials": {"api_key": "secret"},
            "model_parameters": {"temperature": 0},
            "prompt_messages": [],
            "tools": None,
            "stop": None,
            "stream": False,
        }
    ]


def test_invoke_llm_with_structured_output_delegates_with_bound_adapter(monkeypatch: pytest.MonkeyPatch) -> None:
    client, _client_results, _client_calls = _recording_model_client(monkeypatch)
    runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)
    schema = _build_model_schema()
    schema_calls: list[dict[str, object]] = []

    def get_model_schema(**kwargs: object) -> AIModelEntity:
        schema_calls.append(kwargs)
        return schema

    monkeypatch.setattr(runtime, "get_model_schema", get_model_schema)

    with patch.object(
        model_runtime_module,
        "invoke_llm_with_structured_output_helper",
        return_value=sentinel.structured_result,
    ) as mock_helper:
        result = runtime.invoke_llm_with_structured_output(
            provider="langgenius/openai/openai",
            model="gpt-4o-mini",
            credentials={"api_key": "secret"},
            json_schema={"type": "object"},
            model_parameters={"temperature": 0},
            prompt_messages=[],
            stop=("END",),
            stream=False,
        )

    assert result is sentinel.structured_result
    assert schema_calls == [
        {
            "provider": "langgenius/openai/openai",
            "model_type": ModelType.LLM,
            "model": "gpt-4o-mini",
            "credentials": {"api_key": "secret"},
        }
    ]
    helper_kwargs = mock_helper.call_args.kwargs
    assert helper_kwargs["provider"] == "langgenius/openai/openai"
    assert helper_kwargs["model_schema"] == schema
    assert helper_kwargs["json_schema"] == {"type": "object"}
    assert helper_kwargs["model_parameters"] == {"temperature": 0}
    assert helper_kwargs["prompt_messages"] == []
    assert helper_kwargs["tools"] is None
    assert helper_kwargs["stop"] == ["END"]
    assert helper_kwargs["stream"] is False
    assert isinstance(helper_kwargs["model_instance"], model_runtime_module._PluginStructuredOutputModelInstance)


def test_invoke_llm_with_structured_output_raises_when_model_schema_is_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    client, _client_results, _client_calls = _recording_model_client(monkeypatch)
    runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)
    monkeypatch.setattr(runtime, "get_model_schema", lambda **_kwargs: None)

    with pytest.raises(ValueError, match="Model schema not found for gpt-4o-mini"):
        runtime.invoke_llm_with_structured_output(
            provider="langgenius/openai/openai",
            model="gpt-4o-mini",
            credentials={"api_key": "secret"},
            json_schema={"type": "object"},
            model_parameters={},
            prompt_messages=[],
            stop=None,
            stream=False,
        )


def test_get_model_schema_deletes_invalid_cache_and_refetches(
    monkeypatch: pytest.MonkeyPatch, config_overrides: Callable[..., None]
) -> None:
    config_overrides(PLUGIN_MODEL_SCHEMA_CACHE_TTL=300)
    client, client_results, client_calls = _recording_model_client(monkeypatch)
    schema = _build_model_schema()
    redis = Redis()
    deleted: list[str] = []
    writes: list[tuple[str, int, str]] = []

    def setex(key: str, ttl: int, value: str) -> None:
        writes.append((key, ttl, value))

    monkeypatch.setattr(redis, "get", lambda _key: "not-json")
    monkeypatch.setattr(redis, "delete", deleted.append)
    monkeypatch.setattr(redis, "setex", setex)
    monkeypatch.setattr(model_runtime_module, "redis_client", redis)
    client_results["get_model_schema"] = schema
    runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)
    runtime.fetch_model_providers()

    result = runtime.get_model_schema(
        provider="langgenius/openai/openai",
        model_type=ModelType.LLM,
        model="gpt-4o-mini",
        credentials={"api_key": "secret"},
    )

    assert result == schema
    assert len(deleted) == 1
    assert client_calls["get_model_schema"] == [
        call(
            tenant_id="tenant",
            user_id="user",
            plugin_id="langgenius/openai",
            provider="openai",
            model_type=ModelType.LLM.value,
            model="gpt-4o-mini",
            credentials={"api_key": "secret"},
            plugin_unique_identifier="langgenius/openai:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
        )
    ]
    assert writes == [(deleted[0], 300, schema.model_dump_json())]


def test_get_llm_num_tokens_returns_zero_when_plugin_counting_is_disabled(
    config_overrides: Callable[..., None],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    client, _client_results, client_calls = _recording_model_client(monkeypatch)
    config_overrides(PLUGIN_BASED_TOKEN_COUNTING_ENABLED=False)
    runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)

    assert (
        runtime.get_llm_num_tokens(
            provider="langgenius/openai/openai",
            model_type=ModelType.LLM,
            model="gpt-4o-mini",
            credentials={"api_key": "secret"},
            prompt_messages=[],
            tools=None,
        )
        == 0
    )
    assert not client_calls["get_llm_num_tokens"]


def test_get_provider_icon_reads_requested_variant_and_detects_svg_mime(monkeypatch: pytest.MonkeyPatch) -> None:
    client, client_results, _client_calls = _recording_model_client(monkeypatch)
    client_results["fetch_model_providers"] = [
        PluginModelProviderEntity(
            id=uuid.uuid4().hex,
            created_at=datetime.datetime.now(),
            updated_at=datetime.datetime.now(),
            provider="openai",
            tenant_id="tenant",
            plugin_unique_identifier="langgenius/openai:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            plugin_id="langgenius/openai",
            installation_source=PluginInstallationSource.Marketplace,
            declaration=ProviderEntity(
                provider="openai",
                label=I18nObject(en_US="OpenAI"),
                icon_small=I18nObject(en_US="logo.svg"),
                icon_small_dark=I18nObject(en_US="logo-dark.png"),
                supported_model_types=[],
                configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            ),
        )
    ]
    asset_calls: list[tuple[str, str]] = []

    def fetch_asset(_self: model_runtime_module.PluginAssetManager, *, tenant_id: str, id: str) -> bytes:
        asset_calls.append((tenant_id, id))
        return b"<svg></svg>"

    monkeypatch.setattr(model_runtime_module.PluginAssetManager, "fetch_asset", fetch_asset)
    runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)

    icon_bytes, mime_type = runtime.get_provider_icon(
        provider="langgenius/openai/openai",
        icon_type="icon_small",
        lang="en_US",
    )

    assert icon_bytes == b"<svg></svg>"
    assert mime_type == "image/svg+xml"
    assert asset_calls == [("tenant", "logo.svg")]


def test_get_provider_icon_rejects_unsupported_types_and_missing_variants(monkeypatch: pytest.MonkeyPatch) -> None:
    client, client_results, _client_calls = _recording_model_client(monkeypatch)
    client_results["fetch_model_providers"] = [
        PluginModelProviderEntity(
            id=uuid.uuid4().hex,
            created_at=datetime.datetime.now(),
            updated_at=datetime.datetime.now(),
            provider="openai",
            tenant_id="tenant",
            plugin_unique_identifier="langgenius/openai:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            plugin_id="langgenius/openai",
            installation_source=PluginInstallationSource.Marketplace,
            declaration=ProviderEntity(
                provider="openai",
                label=I18nObject(en_US="OpenAI"),
                supported_model_types=[],
                configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            ),
        )
    ]
    runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)

    with pytest.raises(ValueError, match="does not have small dark icon"):
        runtime.get_provider_icon(
            provider="langgenius/openai/openai",
            icon_type="icon_small_dark",
            lang="en_US",
        )

    with pytest.raises(ValueError, match="Unsupported icon type"):
        runtime.get_provider_icon(
            provider="langgenius/openai/openai",
            icon_type="icon_large",
            lang="en_US",
        )


def test_get_schema_cache_key_is_stable_across_credential_order() -> None:
    runtime = PluginModelRuntime(
        tenant_id="tenant", user_id="user", client=PluginModelClient(), plugin_service=PluginService
    )

    first = runtime._get_schema_cache_key(
        provider="langgenius/openai/openai",
        model_type=ModelType.LLM,
        model="gpt-4o-mini",
        credentials={"b": "2", "a": "1"},
    )
    second = runtime._get_schema_cache_key(
        provider="langgenius/openai/openai",
        model_type=ModelType.LLM,
        model="gpt-4o-mini",
        credentials={"a": "1", "b": "2"},
    )

    assert first == second


def test_get_schema_cache_key_separates_distinct_user_scopes() -> None:
    first_runtime = PluginModelRuntime(
        tenant_id="tenant", user_id="user-a", client=PluginModelClient(), plugin_service=PluginService
    )
    second_runtime = PluginModelRuntime(
        tenant_id="tenant", user_id="user-b", client=PluginModelClient(), plugin_service=PluginService
    )

    first = first_runtime._get_schema_cache_key(
        provider="langgenius/openai/openai",
        model_type=ModelType.LLM,
        model="gpt-4o-mini",
        credentials={"a": "1"},
    )
    second = second_runtime._get_schema_cache_key(
        provider="langgenius/openai/openai",
        model_type=ModelType.LLM,
        model="gpt-4o-mini",
        credentials={"a": "1"},
    )

    assert first != second


def test_get_schema_cache_key_separates_tenant_scope_from_user_scope() -> None:
    tenant_runtime = PluginModelRuntime(
        tenant_id="tenant", user_id=None, client=PluginModelClient(), plugin_service=PluginService
    )
    user_runtime = PluginModelRuntime(
        tenant_id="tenant", user_id="user-a", client=PluginModelClient(), plugin_service=PluginService
    )

    tenant_key = tenant_runtime._get_schema_cache_key(
        provider="langgenius/openai/openai",
        model_type=ModelType.LLM,
        model="gpt-4o-mini",
        credentials={"a": "1"},
    )
    user_key = user_runtime._get_schema_cache_key(
        provider="langgenius/openai/openai",
        model_type=ModelType.LLM,
        model="gpt-4o-mini",
        credentials={"a": "1"},
    )

    assert tenant_key != user_key
    assert f":{TENANT_SCOPE_SCHEMA_CACHE_USER_ID}" in tenant_key


def test_get_schema_cache_key_separates_tenant_scope_from_empty_string_user_scope() -> None:
    tenant_runtime = PluginModelRuntime(
        tenant_id="tenant", user_id=None, client=PluginModelClient(), plugin_service=PluginService
    )
    empty_user_runtime = PluginModelRuntime(
        tenant_id="tenant", user_id="", client=PluginModelClient(), plugin_service=PluginService
    )

    tenant_key = tenant_runtime._get_schema_cache_key(
        provider="langgenius/openai/openai",
        model_type=ModelType.LLM,
        model="gpt-4o-mini",
        credentials={},
    )
    empty_user_key = empty_user_runtime._get_schema_cache_key(
        provider="langgenius/openai/openai",
        model_type=ModelType.LLM,
        model="gpt-4o-mini",
        credentials={},
    )

    assert tenant_key != empty_user_key
    assert empty_user_key.endswith(":")
    assert TENANT_SCOPE_SCHEMA_CACHE_USER_ID not in empty_user_key


def test_get_provider_schema_supports_short_alias_and_rejects_invalid_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    client, client_results, _client_calls = _recording_model_client(monkeypatch)
    client_results["fetch_model_providers"] = [
        PluginModelProviderEntity(
            id=uuid.uuid4().hex,
            created_at=datetime.datetime.now(),
            updated_at=datetime.datetime.now(),
            provider="openai",
            tenant_id="tenant",
            plugin_unique_identifier="langgenius/openai:1.0.0@aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
            plugin_id="langgenius/openai",
            installation_source=PluginInstallationSource.Marketplace,
            declaration=ProviderEntity(
                provider="openai",
                label=I18nObject(en_US="OpenAI"),
                supported_model_types=[],
                configurate_methods=[ConfigurateMethod.PREDEFINED_MODEL],
            ),
        )
    ]
    runtime = PluginModelRuntime(tenant_id="tenant", user_id="user", client=client, plugin_service=PluginService)

    assert runtime._get_provider_schema("openai").provider == "langgenius/openai/openai"

    with pytest.raises(ValueError, match="Invalid provider"):
        runtime._get_provider_schema("missing")
