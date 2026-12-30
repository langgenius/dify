"""Graphon adapter for tools executed on the API host (text, JSON, variables, and binary/image files)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.file import File
from graphon.model_runtime.entities.llm_entities import LLMUsage
from graphon.nodes.tool.entities import ToolNodeData
from graphon.nodes.tool.exc import ToolRuntimeInvocationError
from graphon.nodes.tool_runtime_entities import (
    ToolRuntimeHandle,
    ToolRuntimeMessage,
    ToolRuntimeParameter,
)

from .file_runtime import (
    FileGrantInfo,
    HostFileReferenceFactory,
    HostWorkflowFileRuntime,
)

type ToolStream = Callable[[rt.InvokeToolRequest], Iterable[rt.ToolEvent]]


def _encode_tool_param_value(val: object) -> object:
    if isinstance(val, File):
        tm = val.transfer_method.value if hasattr(val.transfer_method, "value") else str(val.transfer_method)
        ftype = val.type.value if hasattr(val.type, "value") else str(val.type)
        out: dict[str, Any] = {
            "dify_model_identity": "__dify__file__",
            "type": ftype,
            "transfer_method": tm,
            "filename": val.filename,
            "extension": val.extension,
            "mime_type": val.mime_type,
            "size": val.size,
        }
        if val.related_id:
            if tm == "tool_file":
                out["tool_file_id"] = val.related_id
            else:
                out["upload_file_id"] = val.related_id
            out["related_id"] = val.related_id
        if val.remote_url:
            out["url"] = val.remote_url
            out["remote_url"] = val.remote_url
        return out
    if isinstance(val, (list, tuple)):
        return [_encode_tool_param_value(item) for item in val]
    if isinstance(val, Mapping):
        return {str(k): _encode_tool_param_value(v) for k, v in val.items()}
    return val


@dataclass(frozen=True)
class HostTool:
    node_id: str
    data: ToolNodeData
    stream: ToolStream
    path: tuple[str, ...]
    file_runtime: HostWorkflowFileRuntime | None = None
    file_reference_factory: HostFileReferenceFactory | None = None

    def get_runtime(self, **kwargs):
        return ToolRuntimeHandle(raw=self.data)

    def get_runtime_parameters(self, *, tool_runtime):
        return [ToolRuntimeParameter(name, True) for name in self.data.tool_parameters]

    def get_usage(self, *, tool_runtime):
        return LLMUsage.empty_usage()

    def build_file_reference(self, *, mapping: Mapping[str, Any]) -> File:
        if self.file_reference_factory is not None:
            return self.file_reference_factory.build_from_mapping(mapping=mapping)
        runtime = self.file_runtime or HostWorkflowFileRuntime()
        return HostFileReferenceFactory(runtime).build_from_mapping(mapping=mapping)

    def _register_payload_file(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        meta: dict[str, Any] = {}
        file_info = payload.get("file_info")
        if isinstance(file_info, Mapping):
            tfid = str(file_info.get("tool_file_id") or "")
            if tfid:
                meta["tool_file_id"] = tfid
                if file_info.get("mime_type"):
                    meta["mime_type"] = file_info["mime_type"]
                if file_info.get("filename"):
                    meta["filename"] = file_info["filename"]
                if self.file_runtime is not None:
                    self.file_runtime.register_grant(
                        FileGrantInfo(
                            file_id=tfid,
                            size_bytes=int(file_info.get("size") or -1),
                            filename=str(file_info.get("filename") or tfid),
                            mime_type=str(file_info.get("mime_type") or "application/octet-stream"),
                            extension=str(file_info.get("extension") or ".bin"),
                            signed_url=str(file_info.get("signed_url") or ""),
                            transfer_method="tool_file",
                            file_type=str(file_info.get("type") or ""),
                        )
                    )
        raw_file = payload.get("file")
        if isinstance(raw_file, Mapping):
            meta["file"] = self.build_file_reference(mapping=raw_file)
        if isinstance(payload.get("tool_file_id"), str) and payload["tool_file_id"]:
            meta.setdefault("tool_file_id", payload["tool_file_id"])
        return meta

    def invoke(
        self, *, tool_runtime, tool_parameters, workflow_call_depth, provider_name
    ):
        """Stream text, JSON, variables, links, and host-transformed tool file references."""
        try:
            encoded_params = _encode_tool_param_value(tool_parameters)
            call = rt.InvokeToolRequest(
                node_id=self.node_id,
                workflow_tool_path=self.path,
                provider_type=self.data.provider_type.value,
                provider=self.data.provider_id,
                tool_name=self.data.tool_name,
                parameters_json=json.dumps(
                    encoded_params, ensure_ascii=False, allow_nan=False
                ).encode(),
            )
            for event in self.stream(call):
                payload: dict[str, Any] = (
                    json.loads(event.payload_json) if event.payload_json else {}
                )
                if event.event_type == "text" and not event.payload_json:
                    yield ToolRuntimeMessage(
                        type=ToolRuntimeMessage.MessageType.TEXT,
                        message=ToolRuntimeMessage.TextMessage(text=event.text),
                    )
                elif event.event_type == "json" and event.payload_json:
                    obj = payload.get("json_object") if isinstance(payload, dict) else payload
                    yield ToolRuntimeMessage(
                        type=ToolRuntimeMessage.MessageType.JSON,
                        message=ToolRuntimeMessage.JsonMessage(json_object=obj),
                    )
                elif event.event_type == "link":
                    meta = self._register_payload_file(payload) if payload else None
                    yield ToolRuntimeMessage(
                        type=ToolRuntimeMessage.MessageType.LINK,
                        message=ToolRuntimeMessage.TextMessage(text=event.text),
                        meta=meta,
                    )
                elif event.event_type == "image_link":
                    meta = self._register_payload_file(payload) if payload else None
                    yield ToolRuntimeMessage(
                        type=ToolRuntimeMessage.MessageType.IMAGE_LINK,
                        message=ToolRuntimeMessage.TextMessage(text=event.text),
                        meta=meta,
                    )
                elif event.event_type == "binary_link":
                    meta = self._register_payload_file(payload) if payload else None
                    yield ToolRuntimeMessage(
                        type=ToolRuntimeMessage.MessageType.BINARY_LINK,
                        message=ToolRuntimeMessage.TextMessage(text=event.text),
                        meta=meta,
                    )
                elif event.event_type == "file" and payload:
                    meta = self._register_payload_file(payload)
                    yield ToolRuntimeMessage(
                        type=ToolRuntimeMessage.MessageType.FILE,
                        message=ToolRuntimeMessage.FileMessage(
                            file_marker=str(payload.get("file_marker") or "file")
                        ),
                        meta=meta,
                    )
                elif event.event_type == "variable" and event.payload_json:
                    yield ToolRuntimeMessage(
                        type=ToolRuntimeMessage.MessageType.VARIABLE,
                        message=ToolRuntimeMessage.VariableMessage(
                            variable_name=str(payload["variable_name"]),
                            variable_value=payload.get("variable_value"),
                            stream=bool(payload.get("stream", False)),
                        ),
                    )
                else:
                    raise ValueError("Unexpected tool event")
        except Exception as exc:
            raise ToolRuntimeInvocationError("Hosted tool failed") from exc
