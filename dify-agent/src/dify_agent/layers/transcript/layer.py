"""Editable session transcript for the minimal Agent App harness.

FreeHand lets the model rewrite the active message array between turns. This
layer copies that mechanism onto Dify's persistent ``RunContext.messages``:
the runtime writes a native ``ModelMessage`` array to a fixed workspace file,
the model edits it through ``shell_run``, and the next model request adopts the
edit. Invalid edits never enter history; they are reverted to the last accepted
transcript and reported through a persistent harness notice.
"""

from __future__ import annotations

import base64
import hashlib
import json
import shlex
import time
from collections.abc import Sequence
from dataclasses import replace
from pathlib import PurePosixPath
from typing import override

from pydantic import ValidationError
from pydantic_ai import RunContext
from pydantic_ai.capabilities import AbstractCapability
from pydantic_ai.messages import ModelMessage, ModelMessagesTypeAdapter, ModelRequest, UserPromptPart
from pydantic_ai.models import ModelRequestContext
from pydantic_ai.run import AgentRunResult
from pydantic_ai_harness.compaction import estimate_context_tokens

from dify_agent.layers.shell.layer import ShellSession
from dify_agent.layers.transcript.configs import DifyTranscriptLayerConfig, DifyTranscriptRuntimeState
from dify_agent.runtime.context import Deps

Config = DifyTranscriptLayerConfig
State = DifyTranscriptRuntimeState

_TRANSCRIPT_HINT = (
    "This run has an editable session transcript at `./{path}`. It contains "
    '`{{"items": [...]}}` in the model-native message format. You may shorten or '
    "reorganize it with shell_run; edits take effect on the next model request. "
    "Invalid edits are reverted and reported. Never write secrets into it. "
    "Watch the context usage reported in the per-turn receipt. When context usage "
    "is high or you see an URGENT warning, decide for yourself whether to condense "
    "the transcript; do not wait for 100%. If this turn already has a "
    "`[harness] auto-compacted transcript` notice, the framework has compacted for "
    "you, so do not compact again. When you condense, keep the first user message, "
    "the current goal, key findings, file paths, IDs, and unfinished work; drop "
    "verbose tool output, repeated attempts, and completed intermediate steps. "
    'Keep the file valid `{{"items": [...]}}`.'
)
_STATUS_PREFIX = "[harness]"
_READ_LIMIT_BYTES = 16 * 1024 * 1024


class Capability(AbstractCapability[Deps]):
    """Adopt model edits to the transcript before each model request."""

    def __init__(self, name: str):
        self.id = name
        self.name = name
        self._started_at: float | None = None

    @override
    def get_instructions(self):
        return lambda ctx: self._instructions(ctx)

    def _instructions(self, ctx: RunContext[Deps]) -> str:
        return _TRANSCRIPT_HINT.format(path=Config.model_validate(ctx.deps.layers[self.name]["config"]).path)

    @override
    async def before_run(self, ctx: RunContext[Deps]) -> None:
        self._started_at = time.monotonic()

    @override
    async def before_model_request(
        self, ctx: RunContext[Deps], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        return await _TranscriptOperations(self.name, ctx.deps, self._started_at).before_model_request(
            ctx, request_context
        )

    @override
    async def after_run(self, ctx: RunContext[Deps], *, result: AgentRunResult) -> AgentRunResult:
        await _TranscriptOperations(self.name, ctx.deps, self._started_at).after_run(ctx)
        return result


class _TranscriptOperations:
    def __init__(self, name: str, deps: Deps, started_at: float | None):
        self.name = name
        self.deps = deps
        self.started_at = started_at

    @property
    def config(self) -> Config:
        return Config.model_validate(self.deps.layers[self.name]["config"])

    @property
    def state(self) -> State:
        return State.model_validate(self.deps.layers[self.name]["state"])

    def _save_state(self, state: State) -> None:
        self.deps.layers[self.name]["state"] = state.model_dump(mode="json")

    async def before_model_request(
        self, ctx: RunContext[Deps], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        if self.config.shell is None:
            return request_context
        state = self.state
        existing = await self._read_file()
        if state.last_saved_hash is None and existing is None:
            # Make the transcript real before the first response so a tool call in
            # the first step can already edit it.
            await self._write_messages(list(ctx.messages))
            state = state.model_copy(
                update={
                    "last_saved_hash": self._hash_messages(list(ctx.messages)),
                    "last_saved_item_count": len(ctx.messages),
                }
            )
            self._save_state(state)
            return request_context

        if existing is not None:
            raw, current_hash = existing
            if current_hash != state.last_saved_hash:
                adopted, error = self._parse(raw)
                if error is None and adopted is not None:
                    tail = list(ctx.messages[state.last_saved_item_count :])
                    merged = [*adopted, *tail]
                    ctx.messages[:] = merged
                    request_context = self._append_notice(
                        ctx, request_context, "[harness] loaded your edited transcript.json"
                    )
                    state = state.model_copy(
                        update={"last_saved_hash": current_hash, "last_saved_item_count": len(ctx.messages)}
                    )
                else:
                    if state.last_notified_hash != current_hash:
                        await self._restore_last_good(raw)
                        request_context = self._append_notice(
                            ctx,
                            request_context,
                            f"[harness] transcript.json was edited but could not be loaded ({error}); "
                            "the previous transcript is used.",
                        )
                        state = state.model_copy(update={"last_notified_hash": current_hash})
                    restored = await self._read_file()
                    if restored is not None:
                        state = state.model_copy(
                            update={"last_saved_hash": restored[1], "last_saved_item_count": len(ctx.messages)}
                        )
                self._save_state(state)

        if self._has_new_step(ctx, state):
            await self._save_with_status(ctx)
            request_context = replace(request_context, messages=ctx.messages)
        return request_context

    async def after_run(self, ctx: RunContext[Deps]) -> None:
        if self.config.shell is None:
            return
        state = self.state
        if self._has_new_step(ctx, state):
            await self._save_with_status(ctx)

    def _has_new_step(self, ctx: RunContext[Deps], state: State) -> bool:
        return len(ctx.messages) > state.last_saved_item_count

    async def _save_with_status(self, ctx: RunContext[Deps]) -> None:
        status = self._status_line(ctx)
        ctx.messages.append(ModelRequest(parts=[UserPromptPart(content=status)]))
        messages = list(ctx.messages)
        await self._write_messages(messages)
        self._save_state(
            self.state.model_copy(
                update={"last_saved_hash": self._hash_messages(messages), "last_saved_item_count": len(messages)}
            )
        )

    def _append_notice(
        self, ctx: RunContext[Deps], request_context: ModelRequestContext, text: str
    ) -> ModelRequestContext:
        # History is the single owner of the notice. Appending to the
        # request-only list as well duplicates it when the runtime hands the
        # same list to the hook, so only the persistent list is touched and the
        # request is pointed at it.
        ctx.messages.append(ModelRequest(parts=[UserPromptPart(content=text)]))
        return replace(request_context, messages=ctx.messages)

    def _status_line(self, ctx: RunContext[Deps]) -> str:
        used = estimate_context_tokens(list(ctx.messages))
        elapsed = None if self.started_at is None else time.monotonic() - self.started_at
        fields = [
            f"turn={ctx.usage.requests}",
            f"context={used} tokens",
            f"tokens_in={ctx.usage.input_tokens}",
            f"tokens_out={ctx.usage.output_tokens}",
        ]
        if elapsed is not None:
            fields.append(f"elapsed={elapsed:.1f}s")
        return f"{_STATUS_PREFIX} " + " | ".join(fields)

    def _parse(self, raw: bytes) -> tuple[list[ModelMessage] | None, str | None]:
        try:
            payload = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return None, f"invalid JSON: {exc}"
        if not isinstance(payload, dict) or not isinstance(payload.get("items"), list):
            return None, 'expected an object with an "items" list'
        try:
            return list(ModelMessagesTypeAdapter.validate_python(payload["items"])), None
        except (ValidationError, TypeError) as exc:
            return None, f"invalid messages: {exc}"

    async def _read_file(self) -> tuple[bytes, str] | None:
        path = shlex.quote(self.config.path)
        script = f"if [ -f {path} ]; then printf 'PRESENT\\n'; base64 < {path}; else printf 'MISSING\\n'; fi"
        result = await self._shell().run_remote_script_complete(script, timeout=30, max_output_bytes=_READ_LIMIT_BYTES)
        if result.exit_code not in (0, None):
            raise RuntimeError(f"read transcript failed: {result.output}")
        text = result.output
        if text.startswith("MISSING"):
            return None
        body = text.split("\n", 1)[1] if "\n" in text else ""
        raw = base64.b64decode(body.encode("utf-8"), validate=False) if body.strip() else b""
        return raw, hashlib.sha256(raw).hexdigest()

    async def _write_messages(self, messages: Sequence[ModelMessage]) -> None:
        payload = {"items": json.loads(ModelMessagesTypeAdapter.dump_json(list(messages)))}
        raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()
        await self._write_raw(raw)

    async def _write_raw(self, raw: bytes) -> None:
        encoded = base64.b64encode(raw).decode()
        path = shlex.quote(self.config.path)
        last_good = shlex.quote(self._last_good_path())
        script = f"printf '%s' {shlex.quote(encoded)} | base64 -d > {path} && cp {path} {last_good}"
        result = await self._shell().run_remote_script_complete(script, timeout=30)
        if result.exit_code not in (0, None):
            raise RuntimeError(f"write transcript failed: {result.output}")

    async def _restore_last_good(self, bad_raw: bytes) -> None:
        last_good = self._last_good_path()
        quoted = shlex.quote(last_good)
        script = f"if [ -f {quoted} ]; then cat {quoted}; else printf '\\n'; fi"
        result = await self._shell().run_remote_script_complete(script, timeout=30, max_output_bytes=_READ_LIMIT_BYTES)
        if result.exit_code in (0, None) and result.output.strip():
            # ``cat`` returns the raw last-good transcript, unlike the base64 read
            # path used for edit detection.
            await self._write_raw(result.output.encode("utf-8"))

    def _last_good_path(self) -> str:
        path = PurePosixPath(self.config.path)
        return str(path.with_name(f"{path.stem}.last_good{path.suffix}"))

    def _shell(self) -> ShellSession:
        shell = self.config.shell
        if shell is None:
            raise RuntimeError("transcript layer requires a shell reference")
        return self.deps.resources.shells[shell]

    def _hash_messages(self, messages: Sequence[ModelMessage]) -> str:
        payload = {"items": json.loads(ModelMessagesTypeAdapter.dump_json(list(messages)))}
        return hashlib.sha256(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
