"""Track one turn's moderation, streamed answer, attachments and message persistence."""

import json

from dify_app_proto.application.v1.application_pb2 import (
    ApplicationEvent,
    MessageEvent,
    MessageFile,
)
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from dify_runner_core.constants import (
    KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE,
    WorkflowEventName,
)
from graphon.engine_events import (
    NodeRunVariableUpdatedEvent,
)
from graphon.enums import BuiltinNodeTypes
from graphon.file import File
from graphon.workflow_type_encoder import WorkflowRuntimeTypeConverter


def _extract_retriever_resources(
    raw_items: object, start_position: int
) -> list[dict[str, object]]:
    """Normalize citation dicts from HostKnowledgeNode outputs or NodeRunRetrieverResourceEvent."""
    if not isinstance(raw_items, list):
        return []
    extracted: list[dict[str, object]] = []
    pos = start_position
    for item in raw_items:
        if not isinstance(item, dict):
            continue
        meta = item.get("metadata") if isinstance(item.get("metadata"), dict) else item
        if not isinstance(meta, dict):
            continue
        dataset_id = meta.get("dataset_id")
        document_id = meta.get("document_id")
        if not dataset_id and not document_id and "content" not in item:
            continue
        pos += 1
        entry: dict[str, object] = {
            "position": meta.get("position") or pos,
            "dataset_id": dataset_id,
            "dataset_name": meta.get("dataset_name") or "",
            "document_id": document_id,
            "document_name": meta.get("document_name") or item.get("title") or "",
            "data_source_type": meta.get("data_source_type") or "",
            "segment_id": meta.get("segment_id") or "",
            "retriever_from": meta.get("retriever_from") or "workflow",
            "score": meta.get("score") if meta.get("score") is not None else 0.0,
            "content": item.get("content")
            if "content" in item
            else meta.get("content", ""),
        }
        if item.get("title") or meta.get("title"):
            entry["title"] = item.get("title") or meta.get("title")
        if item.get("summary") is not None or meta.get("summary") is not None:
            entry["summary"] = (
                item.get("summary")
                if item.get("summary") is not None
                else meta.get("summary")
            )
        if meta.get("doc_metadata") is not None:
            entry["doc_metadata"] = meta.get("doc_metadata")
        extracted.append(entry)
    return extracted


class ChatStream:
    def __init__(self, plan, context, emit, previous_answer, query):
        self.caps = plan.caps
        self.engine = plan.engine
        self.is_chatflow = plan.is_chatflow
        self.context = context
        self.emit = emit
        self.effective_query = query
        self.converter = WorkflowRuntimeTypeConverter()
        mod_policy = json.loads(context.moderation_policy_json or b"{}")
        self.mod_buffer_enabled = isinstance(mod_policy, dict) and bool(
            mod_policy.get("enabled")
        )
        self.mod_buffer_size = (
            max(1, int(mod_policy.get("buffer_size") or 300))
            if isinstance(mod_policy, dict)
            else 300
        )
        self.retriever_resources: list[dict[str, object]] = []
        self.seen_retrieval_nodes: set[str] = set()
        self.assistant_files: list[dict[str, object]] = []
        self.pending_mod_chunks: list[str] = []
        self.pending_mod_selector: list[str] = []
        self.mod_direct_halted = False
        self.emitted_any_answer = bool(previous_answer)
        self.answer_parts: list[str] = [previous_answer]

    def allow_input(self, inputs, graph, checkpoint, previous_steps):
        if not self.is_chatflow or self.caps.moderate_input is None or checkpoint:
            return True
        mod = self.caps.moderate_input(
            rt.ModerateRequest(
                text=self.effective_query,
                inputs_json=json.dumps(inputs, ensure_ascii=False).encode(),
            )
        )

        if mod.blocked:
            self._blocked(mod, previous_steps)
            return False
        if mod.reason == "overridden":
            self._override(mod, graph)
        return True

    def _blocked(self, mod, previous_steps):
        if mod.replacement:
            self.emit("workflow_started", previous_steps=previous_steps)
            self.emit(
                "app_event",
                event_pb=ApplicationEvent(
                    event_type=WorkflowEventName.MESSAGE,
                    message=MessageEvent(
                        id=self.context.message_id,
                        answer=mod.replacement,
                    ),
                ),
            )
            if (
                self.caps.save_chat_message is not None
                and self.context.conversation_id
                and self.context.message_id
            ):
                self.caps.save_chat_message(
                    rt.SaveChatMessageRequest(
                        conversation_id=self.context.conversation_id,
                        message=rt.ChatMessage(
                            message_id=self.context.message_id,
                            query=self.effective_query,
                            answer=mod.replacement,
                            metadata_json=b"{}",
                        ),
                    )
                )
            self.emit("workflow_finished", outputs={"answer": mod.replacement})
            return
        self.emit(
            "workflow_failed",
            error=mod.replacement or mod.reason or "Input blocked by moderation",
        )
        return

    def _override(self, mod, graph):
        pool = self.engine.runtime_state.variable_pool
        replacement_payload: object = None
        if mod.replacement and mod.replacement.startswith("{"):
            try:
                replacement_payload = json.loads(mod.replacement)
            except ValueError:
                replacement_payload = None
        if isinstance(replacement_payload, dict) and "query" in replacement_payload:
            self.effective_query = str(replacement_payload.get("query") or "")
            new_inputs = replacement_payload.get("inputs")
            if isinstance(new_inputs, dict):
                start_nodes = [
                    n["id"] for n in graph["nodes"] if n["data"]["type"] == "start"
                ]
                owner_nid = start_nodes[0] if start_nodes else ""
                if owner_nid:
                    for k, v in new_inputs.items():
                        pool.add((owner_nid, k), v)
        else:
            self.effective_query = mod.replacement
        pool.add(("sys", "query"), self.effective_query)

    def usage_payload(self) -> dict[str, object] | None:
        u = self.engine.runtime_state.llm_usage
        if u.total_tokens <= 0:
            return None
        return {
            "prompt_tokens": u.prompt_tokens,
            "prompt_unit_price": str(u.prompt_unit_price),
            "prompt_price_unit": str(u.prompt_price_unit),
            "prompt_price": str(u.prompt_price),
            "completion_tokens": u.completion_tokens,
            "completion_unit_price": str(u.completion_unit_price),
            "completion_price_unit": str(u.completion_price_unit),
            "completion_price": str(u.completion_price),
            "total_tokens": u.total_tokens,
            "total_price": str(u.total_price),
            "currency": u.currency,
            "latency": u.latency,
        }

    def chat_metadata(self) -> dict[str, object]:
        meta: dict[str, object] = {}
        if self.is_chatflow:
            if usage := self.usage_payload():
                meta["usage"] = usage
            if self.retriever_resources:
                meta["self.retriever_resources"] = list(self.retriever_resources)
        return meta

    def flush_pending_mod_chunks(self, *, force=False):
        if self.mod_direct_halted or not self.pending_mod_chunks:
            return
        buffered = "".join(self.pending_mod_chunks)
        if not force and len(buffered) < self.mod_buffer_size:
            return
        self.pending_mod_chunks.clear()
        if self.caps.moderate_output is not None:
            out_mod = self.caps.moderate_output(rt.ModerateRequest(text=buffered))
            if out_mod.blocked:
                self._replace_blocked(out_mod)
                return
            if out_mod.reason == "overridden":
                buffered = out_mod.replacement or ""
        if buffered:
            self.answer_parts.append(buffered)
            self.emitted_any_answer = True
            self.emit(
                "app_event",
                event_pb=ApplicationEvent(
                    event_type=WorkflowEventName.MESSAGE,
                    message=MessageEvent(
                        id=self.context.message_id,
                        answer=buffered,
                        from_variable_selector=list(self.pending_mod_selector),
                    ),
                ),
            )

    def _replace_blocked(self, out_mod):
        self.mod_direct_halted = True
        replacement_text = out_mod.replacement or ""
        self.answer_parts[:] = [replacement_text]
        if self.emitted_any_answer:
            self.emit(
                "app_event",
                event_pb=ApplicationEvent(
                    event_type=WorkflowEventName.MESSAGE_REPLACE,
                    message_replace=MessageEvent(
                        id=self.context.message_id,
                        answer=replacement_text,
                        reason="output_moderation",
                    ),
                ),
            )
        else:
            self.emitted_any_answer = True
            self.emit(
                "app_event",
                event_pb=ApplicationEvent(
                    event_type=WorkflowEventName.MESSAGE,
                    message=MessageEvent(
                        id=self.context.message_id,
                        answer=replacement_text,
                    ),
                ),
            )

    def finish(self):
        if self.mod_buffer_enabled:
            self.flush_pending_mod_chunks(force=True)
        final_answer = "".join(self.answer_parts)
        if (
            not self.mod_buffer_enabled
            and self.is_chatflow
            and self.caps.moderate_output is not None
            and final_answer
        ):
            out_mod = self.caps.moderate_output(rt.ModerateRequest(text=final_answer))
            if out_mod.blocked or out_mod.reason == "overridden":
                final_answer = out_mod.replacement
                self.emit(
                    "app_event",
                    event_pb=ApplicationEvent(
                        event_type=WorkflowEventName.MESSAGE_REPLACE,
                        message_replace=MessageEvent(
                            id=self.context.message_id,
                            answer=final_answer,
                        ),
                    ),
                )

        self._save(final_answer)

    def _save(self, final_answer):
        if (
            self.is_chatflow
            and self.caps.save_chat_message is not None
            and self.context.conversation_id
            and self.context.message_id
        ):
            save_meta = self.chat_metadata()
            if self.assistant_files:
                save_meta["__assistant_files__"] = list(self.assistant_files)
            meta_bytes = json.dumps(
                save_meta, ensure_ascii=False, allow_nan=False
            ).encode()
            self.caps.save_chat_message(
                rt.SaveChatMessageRequest(
                    conversation_id=self.context.conversation_id,
                    message=rt.ChatMessage(
                        message_id=self.context.message_id,
                        query=self.effective_query,
                        answer=final_answer,
                        metadata_json=meta_bytes,
                    ),
                )
            )

    def chunk(self, event):
        if event.chunk and not self.mod_direct_halted:
            if self.mod_buffer_enabled:
                self.pending_mod_selector[:] = list(event.selector)
                self.pending_mod_chunks.append(event.chunk)
                self.flush_pending_mod_chunks(force=False)
            else:
                self.answer_parts.append(event.chunk)
                self.emitted_any_answer = True
                self.emit(
                    "app_event",
                    event_pb=ApplicationEvent(
                        event_type=WorkflowEventName.MESSAGE,
                        message=MessageEvent(
                            id=self.context.message_id,
                            answer=event.chunk,
                            from_variable_selector=list(event.selector),
                        ),
                    ),
                )

    def variable(self, event):
        if (
            isinstance(event, NodeRunVariableUpdatedEvent)
            and self.is_chatflow
            and self.caps.update_conv_var is not None
            and self.context.conversation_id
            and len(event.variable.selector) >= 2
            and event.variable.selector[0] == "conversation"
        ):
            self.caps.update_conv_var(
                rt.UpdateConvVarRequest(
                    conversation_id=self.context.conversation_id,
                    variable_id=event.variable.name,
                    value_json=json.dumps(
                        event.variable.value, ensure_ascii=False, allow_nan=False
                    ).encode(),
                )
            )

    def resources(self, event):
        self.seen_retrieval_nodes.add(event.node_id)
        raw_res = self.converter.to_json_encodable(list(event.retriever_resources))
        self.retriever_resources.extend(
            _extract_retriever_resources(raw_res, len(self.retriever_resources))
        )

    def node_outputs(self, event):
        if (
            event.node_type
            in {BuiltinNodeTypes.KNOWLEDGE_RETRIEVAL, KNOWLEDGE_RETRIEVAL_V2_NODE_TYPE}
            and event.node_id not in self.seen_retrieval_nodes
        ):
            self.seen_retrieval_nodes.add(event.node_id)
            encoded_kr = self.converter.to_json_encodable(event.node_run_result.outputs)
            if isinstance(encoded_kr, dict):
                self.retriever_resources.extend(
                    _extract_retriever_resources(
                        encoded_kr.get("result"), len(self.retriever_resources)
                    )
                )

        if (
            self.is_chatflow
            and event.node_type == BuiltinNodeTypes.ANSWER
            and event.node_run_result.outputs
        ):
            self._files(event.node_run_result.outputs.get("files"))

    def _files(self, raw_ans_files):
        ans_files = (
            raw_ans_files.value if hasattr(raw_ans_files, "value") else raw_ans_files
        )
        if isinstance(ans_files, (list, tuple)):
            for f in ans_files:
                if not isinstance(f, File):
                    continue
                f_url = f.generate_url() or f.remote_url or ""
                f_type = f.type.value if hasattr(f.type, "value") else str(f.type)
                f_tm = (
                    f.transfer_method.value
                    if hasattr(f.transfer_method, "value")
                    else str(f.transfer_method)
                )
                msg_fid = (
                    f.id or f.related_id or f"file-{len(self.assistant_files) + 1}"
                )
                self.assistant_files.append(
                    {
                        "id": msg_fid,
                        "type": f_type,
                        "transfer_method": f_tm,
                        "related_id": f.related_id,
                        "remote_url": f.remote_url,
                        "url": f_url,
                    }
                )
                self.emit(
                    "app_event",
                    event_pb=ApplicationEvent(
                        event_type=WorkflowEventName.MESSAGE_FILE,
                        message_file=MessageFile(
                            id=msg_fid,
                            type=f_type,
                            belongs_to="assistant",
                            url=f_url,
                        ),
                    ),
                )
