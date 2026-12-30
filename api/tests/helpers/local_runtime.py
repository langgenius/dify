"""Controlled model provider for the in-process differential test oracle."""

import json
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from pydantic import TypeAdapter

from services.app_runtime import ChatModel, Message, Revision, Run

model_provider = None
model_runtime = ContextVar("oracle_model", default=None)


@dataclass(frozen=True)
class OracleModel:
    identity: rt.RunIdentity
    run_id: str

    def invoke(self, call):
        scope = self.identity.scope
        run = Run(Revision(scope.tenant_id, scope.app_id, scope.revision_id, 0), self.run_id, self.identity.end_user_id)
        model = ChatModel(provider=call.model.provider, name=call.model.model, mode="chat")
        messages = TypeAdapter(list[Message]).validate_json(call.input_json)
        for text in model_provider(run, model, messages):
            yield rt.ModelChunk(delta_json=json.dumps({"text": text}).encode())


@contextmanager
def bind_runtime(entity, *, published):
    config = entity.app_config
    identity = rt.RunIdentity(
        scope=rt.RuntimeScope(
            tenant_id=config.tenant_id,
            app_id=config.app_id,
            revision_id=config.workflow_id,
        ),
        end_user_id=entity.user_id,
    )
    token = model_runtime.set(
        OracleModel(identity, entity.workflow_execution_id) if published and model_provider else None
    )
    try:
        yield
    finally:
        model_runtime.reset(token)
