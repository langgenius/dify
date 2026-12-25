"""Measure native scheduler deadlines and owner loss against isolated real Redis.

This opt-in fixture changes only the exact test model and adds a native tool.
ASGI admission, the scheduler, runner, Redis store and SDK stay real. A hard kill
targets only subprocesses spawned by this driver. Redis facts surviving a kill
are not described as execution recovery: an orphan can remain ``running`` past
its elapsed deadline. Tool-finally observations prove native scope cleanup,
not physical Sandbox lease release or retirement.

Example:
  BE00_ISOLATED_FIXTURE=1 BE00_REDIS_URL=redis://127.0.0.1:16379/0 \
    python be00_worker_loss_probe.py exercise --redis-url-env BE00_REDIS_URL \
      --output-dir /tmp/be00-worker-loss
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Awaitable
from datetime import UTC, datetime
from enum import StrEnum
import json
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import time
from types import ModuleType
from typing import Any, cast
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict
from pydantic_ai import RunContext
from pydantic_ai.messages import ModelRequest, ToolReturnPart
from pydantic_ai.models.function import DeltaToolCall, FunctionModel
from pydantic_ai.toolsets import FunctionToolset
from redis import Redis
from redis.asyncio import Redis as AsyncRedis

from dify_agent.client import Client, DifyAgentTimeoutError
from dify_agent.layers.dify_plugin import llm_layer
from dify_agent.protocol.schemas import CreateRunRequest, RunComposition, RunLayerSpec
from dify_agent.runtime.context import Deps
from dify_agent.runtime.modules import REGISTRY

_MODEL = "be00-worker-loss-fixture"
_MODULE = "be00_worker_loss"
_AUDIT: AsyncRedis | None = None
_PREFIX = ""


class ProbeMode(StrEnum):
    HOLD = "hold"
    COMPLETE = "complete"


class Config(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: ProbeMode
    label: str


class State(BaseModel):
    model_config = ConfigDict(extra="forbid")
    entered: bool = False
    cleaned: bool = False


def _now() -> str:
    """Return an aware observation timestamp without reading any credentials."""
    return datetime.now(UTC).isoformat()


async def _audit(run_id: str, label: str, event: str) -> None:
    """Persist a fixture observation; no observation substitutes for run state."""
    assert _AUDIT is not None
    await cast(
        Awaitable[int],
        _AUDIT.rpush(
            _PREFIX + ":audit",
            json.dumps({"run_id": run_id, "label": label, "event": event, "pid": os.getpid(), "at": _now()}),
        ),
    )


async def probe_block(ctx: RunContext[Deps]) -> str:
    """Enter one observable native tool scope and clean it on ordinary cancellation.

    The model selects this fixture explicitly. A hold waits indefinitely until
    the real runner deadline/cancellation exits it; complete returns normally.
    The entered counter counts actual fixture tool executions, not admissions.
    """
    assert _AUDIT is not None
    entry = ctx.deps.layers[_MODULE]
    config = Config.model_validate(entry["config"])
    entry["state"] = State(entered=True).model_dump(mode="json")
    await _AUDIT.incr(_PREFIX + ":entered:" + config.label)
    await _audit(ctx.deps.run_id, config.label, "tool_entered")
    try:
        if config.mode == ProbeMode.HOLD:
            await asyncio.Event().wait()
        return "fixture work complete"
    finally:
        entry["state"] = State(entered=True, cleaned=True).model_dump(mode="json")
        await _audit(ctx.deps.run_id, config.label, "tool_finally")


class Toolset(FunctionToolset[Deps]):
    def __init__(self, name: str) -> None:
        """Register the native fixture tool without replacing its execution engine."""
        super().__init__(id=name)
        self.add_function(probe_block)


def _register() -> None:
    """Install an exact-model adapter only inside the disposable server process."""
    module = ModuleType(_MODULE)
    setattr(module, "Config", Config)
    setattr(module, "State", State)
    setattr(module, "Toolset", Toolset)
    REGISTRY[_MODULE] = module
    original = llm_layer.Capability.build_model

    def build_model(self: Any, deps: Deps) -> Any:
        if deps.layers[self.name]["config"].get("model") != _MODEL:
            return original(self, deps)

        async def stream(messages: Any, _info: Any) -> Any:
            returned = any(
                isinstance(part, ToolReturnPart)
                for message in messages
                if isinstance(message, ModelRequest)
                for part in message.parts
            )
            if returned:
                yield "BE00_COMPLETE"
            else:
                yield {0: DeltaToolCall(name="probe_block", json_args="{}", tool_call_id="fixture-tool")}

        return FunctionModel(stream_function=stream)

    llm_layer.Capability.build_model = build_model


def _isolated_url(env_name: str) -> str:
    """Require an explicit Redis environment setting on the isolated network."""
    value = os.environ.get(env_name)
    if not value or urlsplit(value).hostname not in {"127.0.0.1", "localhost", "redis"}:
        raise ValueError("An explicit loopback or isolated-project Redis URL is required")
    return value


def _serve(args: argparse.Namespace) -> None:
    """Run ordinary ASGI routes using only the driver's explicit Redis scope."""
    global _AUDIT, _PREFIX
    redis_url = _isolated_url(args.redis_url_env)
    for name in tuple(os.environ):
        if name.startswith(("DIFY_AGENT_", "OTEL_", "LOGFIRE_")) or name.lower() in {
            "http_proxy",
            "https_proxy",
            "all_proxy",
        }:
            os.environ.pop(name, None)
    os.environ.update(
        DIFY_AGENT_REDIS_URL=redis_url,
        DIFY_AGENT_REDIS_PREFIX=args.prefix,
        DIFY_AGENT_API_TOKEN=os.environ["BE00_WORKER_API_TOKEN"],
        DIFY_AGENT_RUN_TIMEOUT_SECONDS=str(args.deadline_seconds),
        DIFY_AGENT_RUN_RETENTION_SECONDS="120",
        DIFY_AGENT_STUB_CHANNEL_MODE="direct",
        DIFY_AGENT_LOCAL_SANDBOX_ENDPOINT="",
        PYDANTIC_AI_NO_BANNER="1",
    )
    _PREFIX = args.prefix
    _AUDIT = AsyncRedis.from_url(redis_url, decode_responses=True)
    _register()
    import uvicorn

    from dify_agent.server.app import create_app

    uvicorn.run(create_app(), host="127.0.0.1", port=args.port, log_level="warning")


def _request(label: str, mode: ProbeMode, key: str) -> CreateRunRequest:
    """Create a normal native composition carrying only explicit fixture data."""
    return CreateRunRequest(
        idempotency_key=key,
        composition=RunComposition(
            layers=[
                RunLayerSpec(name="prompt", config={"user": "Run the isolated worker-loss probe"}),
                RunLayerSpec(
                    name="execution_context",
                    config={
                        "tenant_id": "be00-isolated",
                        "user_from": "account",
                        "agent_mode": "workflow_run",
                        "invoke_from": "service-api",
                    },
                ),
                RunLayerSpec(
                    name="llm",
                    config={"plugin_id": "langgenius/openai", "model_provider": "openai", "model": _MODEL},
                ),
                RunLayerSpec(name="history"),
                RunLayerSpec(name=_MODULE, config={"mode": mode.value, "label": label}),
            ]
        ),
    )


def _wait_for(check: Any, *, timeout: float = 10) -> Any:
    """Poll a bounded observation, returning its first truthy value or failing."""
    deadline = time.monotonic() + timeout
    value = check()
    while not value and time.monotonic() < deadline:
        time.sleep(0.02)
        value = check()
    if not value:
        raise AssertionError("The bounded fixture observation did not become ready")
    return value


class Owner:
    """One uniquely spawned native server; termination never targets existing PIDs."""

    def __init__(self, args: argparse.Namespace, prefix: str, name: str, token: str) -> None:
        with socket.socket() as listener:
            listener.bind(("127.0.0.1", 0))
            port = listener.getsockname()[1]
        self.base_url = f"http://127.0.0.1:{port}"
        env = dict(os.environ, BE00_WORKER_API_TOKEN=token)
        self.log = (args.output_dir / (name + ".log")).open("w")
        self.process = subprocess.Popen(
            [
                sys.executable,
                str(Path(__file__).resolve()),
                "serve",
                "--redis-url-env",
                args.redis_url_env,
                "--prefix",
                prefix,
                "--port",
                str(port),
                "--deadline-seconds",
                str(args.deadline_seconds),
            ],
            cwd=args.output_dir,
            env=env,
            stdout=self.log,
            stderr=subprocess.STDOUT,
        )
        self.transport = httpx.Client(timeout=2, trust_env=False)
        self.client = Client(
            base_url=self.base_url,
            headers={"Authorization": "Bearer " + token},
            timeout=2,
            sync_http_client=self.transport,
        )

        def healthy() -> bool:
            if self.process.poll() is not None:
                raise RuntimeError(f"The spawned fixture {name} exited; inspect its log")
            try:
                return httpx.get(self.base_url + "/openapi.json", timeout=0.3, trust_env=False).status_code == 200
            except httpx.HTTPError:
                return False

        try:
            _wait_for(healthy, timeout=20)
        except BaseException:
            self.close()
            raise

    def kill(self) -> None:
        """Hard-kill only this driver's process and confirm its signal exit."""
        self.process.kill()
        assert self.process.wait(timeout=5) == -signal.SIGKILL

    def close(self) -> None:
        """Close SDK transports and gracefully stop a still-live owned process."""
        self.client.close_sync()
        self.transport.close()
        if self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=10)
        self.log.close()


def _events(owner: Owner, run_id: str) -> list[dict[str, Any]]:
    """Read actual retained public events through the ordinary SDK endpoint."""
    return [event.model_dump(mode="json") for event in owner.client.get_events_sync(run_id, limit=500).events]


def _terminal(owner: Owner, run_id: str) -> dict[str, Any]:
    """Wait for and read the terminal state, without cancelling the run."""
    status = owner.client.wait_run_sync(run_id, timeout_seconds=10, poll_interval_seconds=0.02)
    events = _events(owner, run_id)
    terminals = [event for event in events if event["type"] in {"run_succeeded", "run_failed", "run_cancelled"}]
    assert len(terminals) == 1
    return {"status": status.model_dump(mode="json"), "event": terminals[0], "event_count": len(events)}


def _exercise(args: argparse.Namespace) -> dict[str, Any]:
    """Measure deadline cleanup, orphan replay, cancellation intent and explicit new work."""
    redis_url = _isolated_url(args.redis_url_env)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    prefix = "be00-worker-loss:" + secrets.token_hex(8)
    redis = Redis.from_url(redis_url, decode_responses=True)
    redis.ping()
    token = secrets.token_urlsafe(24)
    owners: list[Owner] = []
    report: dict[str, Any] = {
        "started_at": _now(),
        "prefix": prefix,
        "deadline_seconds": args.deadline_seconds,
        "run_retention_seconds": 120,
        "replay_observed_within_retention": True,
        "scope": "real native ASGI/scheduler/runner/SDK and Redis; deterministic fixture model/tool only",
        "cases": {},
    }

    def count(label: str) -> int:
        return int(cast(str | None, redis.get(prefix + ":entered:" + label)) or 0)

    def audit(run_id: str) -> list[dict[str, Any]]:
        raw_rows = cast(list[str], redis.lrange(prefix + ":audit", 0, -1))
        return [row for raw in raw_rows if (row := json.loads(raw))["run_id"] == run_id]

    try:
        first = Owner(args, prefix, "owner-a", token)
        owners.append(first)
        request = _request("deadline", ProbeMode.HOLD, "deadline")
        started = time.monotonic()
        deadline_run = first.client.create_run_sync(request)
        _wait_for(lambda: count("deadline") == 1)
        try:
            first.client.wait_run_sync(deadline_run.run_id, timeout_seconds=0.02, poll_interval_seconds=0.01)
        except DifyAgentTimeoutError:
            pass
        else:
            raise AssertionError("A short SDK wait unexpectedly reached the execution deadline")
        assert first.client.get_run_sync(deadline_run.run_id).status == "running"
        outcome = _terminal(first, deadline_run.run_id)
        assert outcome["status"]["status"] == "failed"
        assert outcome["event"]["data"]["error_type"] == "agent_run_limit_exceeded"
        assert outcome["event"]["data"]["session_snapshot"]["layers"][_MODULE] == {"entered": True, "cleaned": True}
        observed = audit(deadline_run.run_id)
        assert [row["event"] for row in observed] == ["tool_entered", "tool_finally"]
        assert datetime.fromisoformat(observed[-1]["at"]) <= datetime.fromisoformat(outcome["event"]["created_at"])
        report["cases"]["deadline"] = {
            "run_id": deadline_run.run_id,
            "elapsed_seconds": time.monotonic() - started,
            "tool_active_seconds": (
                datetime.fromisoformat(observed[-1]["at"]) - datetime.fromisoformat(observed[0]["at"])
            ).total_seconds(),
            "cleanup_to_terminal_seconds": (
                datetime.fromisoformat(outcome["event"]["created_at"]) - datetime.fromisoformat(observed[-1]["at"])
            ).total_seconds(),
            "short_wait_did_not_cancel": True,
            "outcome": outcome,
            "audit": observed,
        }

        orphan_request = _request("lost-owner", ProbeMode.HOLD, "lost-owner")
        orphan = first.client.create_run_sync(orphan_request)
        _wait_for(lambda: count("lost-owner") == 1)
        first.kill()
        time.sleep(args.deadline_seconds + 0.1)
        second = Owner(args, prefix, "owner-b", token)
        owners.append(second)
        orphan_status = second.client.get_run_sync(orphan.run_id)
        assert orphan_status.status == "running"
        replay = second.client.create_run_sync(orphan_request)
        time.sleep(0.1)
        assert replay.run_id == orphan.run_id and replay.status == "running"
        assert count("lost-owner") == 1
        assert all(
            event["type"] not in {"run_succeeded", "run_failed", "run_cancelled"}
            for event in _events(second, orphan.run_id)
        )
        assert [row["event"] for row in audit(orphan.run_id)] == ["tool_entered"]
        cancellation = second.client.cancel_run_sync(orphan.run_id)
        time.sleep(0.1)
        assert cancellation.status == "cancelled"
        assert second.client.get_run_sync(orphan.run_id).status == "running"
        report["cases"]["owner_lost"] = {
            "run_id": orphan.run_id,
            "killed_pid": first.process.pid,
            "past_deadline_status": orphan_status.model_dump(mode="json"),
            "same_key_replay": replay.model_dump(mode="json"),
            "tool_executions": count("lost-owner"),
            "cancel_receipt": cancellation.model_dump(mode="json"),
            "after_cancel_status": second.client.get_run_sync(orphan.run_id).model_dump(mode="json"),
            "events": _events(second, orphan.run_id),
            "audit": audit(orphan.run_id),
            "classification": "execution outcome unconfirmed; retained running is not recovery or confirmed stop",
        }

        explicit = second.client.create_run_sync(
            orphan_request.model_copy(update={"idempotency_key": "explicit-new-work"})
        )
        assert explicit.run_id != orphan.run_id
        explicit_outcome = _terminal(second, explicit.run_id)
        assert explicit_outcome["status"]["status"] == "failed" and count("lost-owner") == 2
        assert second.client.get_run_sync(orphan.run_id).status == "running"
        report["cases"]["explicit_new_key"] = {
            "run_id": explicit.run_id,
            "outcome": explicit_outcome,
            "combined_tool_executions": count("lost-owner"),
            "old_run_unchanged": True,
        }

        complete_request = _request("durable-terminal", ProbeMode.COMPLETE, "durable-terminal")
        complete = second.client.create_run_sync(complete_request)
        complete_outcome = _terminal(second, complete.run_id)
        assert complete_outcome["status"]["status"] == "succeeded" and count("durable-terminal") == 1
        second.kill()
        third = Owner(args, prefix, "owner-c", token)
        owners.append(third)
        complete_replay = third.client.create_run_sync(complete_request)
        assert complete_replay.run_id == complete.run_id and complete_replay.status == "succeeded"
        assert count("durable-terminal") == 1
        report["cases"]["durable_terminal"] = {
            "run_id": complete.run_id,
            "outcome": _terminal(third, complete.run_id),
            "same_key_replay": complete_replay.model_dump(mode="json"),
            "tool_executions": 1,
        }
        report["result"] = "passed"
        return report
    finally:
        for owner in owners:
            owner.close()
        redis.close()
        report["finished_at"] = _now()
        report["not_claimed"] = [
            "durable active-run recovery",
            "automatic business retry",
            "Sandbox lease release or retirement",
            "indefinite idempotency after Redis retention",
        ]
        (args.output_dir / "worker-loss-report.json").write_text(json.dumps(report, indent=2) + "\n")


def main() -> None:
    """Require explicit fixture opt-in and isolate all observations under a new prefix."""
    if os.environ.get("BE00_ISOLATED_FIXTURE") != "1":
        raise SystemExit("BE00_ISOLATED_FIXTURE=1 is required")
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    server = sub.add_parser("serve")
    server.add_argument("--redis-url-env", required=True)
    server.add_argument("--prefix", required=True)
    server.add_argument("--port", type=int, required=True)
    server.add_argument("--deadline-seconds", type=float, required=True)
    exercise = sub.add_parser("exercise")
    exercise.add_argument("--redis-url-env", required=True)
    exercise.add_argument("--output-dir", type=Path, required=True)
    exercise.add_argument("--deadline-seconds", type=float, default=0.5)
    args = parser.parse_args()
    if args.deadline_seconds < 0.2:
        parser.error("Use a deadline of at least 0.2 seconds for the bounded experiment")
    if args.command == "serve":
        _serve(args)
    else:
        report = _exercise(args)
        print(json.dumps({"result": report["result"], "prefix": report["prefix"], "cases": list(report["cases"])}))


if __name__ == "__main__":
    main()
