from typing import Any, Literal

import grpc
from dify_app_proto.application.v1 import application_pb2 as app
from dify_app_proto.runtime.v1 import runtime_pb2 as rt
from graphon.enums import BuiltinNodeTypes, WorkflowNodeExecutionStatus
from graphon.file import File, FileTransferMethod, FileType
from graphon.node_events import NodeRunResult
from graphon.nodes.base.node import Node
from graphon.nodes.document_extractor.entities import DocumentExtractorNodeData
from graphon.nodes.start.entities import StartNodeData
from graphon.runtime import RuntimeState
from graphon.runtime.init_params import InitParams
from pydantic import BaseModel, ConfigDict, Field

from .host import HOST_EXECUTION_TIMEOUT_SECONDS, HOST_RPC_TIMEOUT_SECONDS, Host

MAX_TEXT_BYTES = 1 << 20


class HostedFile(File):
    # A runtime grant permits scoped reads, not public URLs. Graphon calls this in File.to_dict().
    def generate_url(self, for_external: bool = True) -> None:
        return None


class Upload(BaseModel):
    model_config = ConfigDict(extra="forbid")
    type: FileType
    transfer_method: Literal["local_file"]
    upload_file_id: str = Field(min_length=1)


def authorize_files(host: Host, ids: list[str], node_id: str = "") -> dict[str, int]:
    request = rt.AuthorizeFilesRequest(
        run_id=host.run_id,
        identity=host.identity,
        file_ids=ids,
        node_id=node_id,
        workflow_tool_path=host.workflow_tool_path,
    )
    try:
        result = host.client.compute.AuthorizeFiles(request, timeout=HOST_RPC_TIMEOUT_SECONDS)
    except grpc.RpcError as error:
        raise ValueError(f"File authorization failed: {error.code().name}") from None
    sizes = {grant.file_id: grant.size_bytes for grant in result.grants}
    if not all(ids) or sizes.keys() != set(ids) or len(sizes) != len(result.grants):
        raise ValueError("File grant mismatch")
    return sizes


def resolve_files(
    host: Host, request: app.InvokeRequest, start: StartNodeData | None, inputs: dict[str, Any]
) -> list[HostedFile]:
    # StartRun grants cover named upload inputs. Separate sys.files need their own authorization.
    uploads_by_id = {grant.file_id: grant.size_bytes for grant in host.start.files.grants}
    file_ids = [ref.file_id for ref in request.files]
    sizes = authorize_files(host, file_ids) if file_ids else {}
    for variable in start.variables if start else ():
        if variable.type not in ("file", "file-list") or inputs.get(variable.variable) is None:
            continue
        value = inputs[variable.variable]
        uploads = value if variable.type == "file-list" else [value]
        files = []
        for item in uploads:
            upload = Upload.model_validate(item)
            if upload.upload_file_id not in uploads_by_id:
                raise ValueError("Unapproved file input")
            files.append(
                HostedFile(
                    type=upload.type,
                    transfer_method=FileTransferMethod.LOCAL_FILE,
                    reference=upload.upload_file_id,
                    size=uploads_by_id[upload.upload_file_id],
                )
            )
        inputs[variable.variable] = files if variable.type == "file-list" else files[0]
    files = []
    for ref in request.files:
        media = ref.mime_type.partition("/")[0]
        kind = FileType(media) if media in {"image", "video", "audio"} else FileType.DOCUMENT
        files.append(
            HostedFile(
                type=kind,
                transfer_method=FileTransferMethod.LOCAL_FILE,
                reference=ref.file_id,
                filename=ref.name,
                mime_type=ref.mime_type,
                size=sizes[ref.file_id],
            )
        )
    return files


class DocumentNode(Node[DocumentExtractorNodeData]):
    node_type = BuiltinNodeTypes.DOCUMENT_EXTRACTOR

    @classmethod
    def version(cls) -> str:
        return "1"

    def __init__(
        self,
        node_id: str,
        data: DocumentExtractorNodeData,
        *,
        init_params: InitParams,
        runtime_state: RuntimeState,
        host: Host,
    ) -> None:
        super().__init__(node_id, data, init_params=init_params, runtime_state=runtime_state)
        self.host = host

    def _read(self, file: File) -> str:
        if (
            not isinstance(file, File)
            or file.type != FileType.DOCUMENT
            or file.transfer_method != FileTransferMethod.LOCAL_FILE
            or not file.reference
        ):
            raise ValueError("Expected a local document")
        file_id = file.reference
        size = authorize_files(self.host, [file_id], self.id)[file_id]
        if size != file.size or size > MAX_TEXT_BYTES:
            raise ValueError("Invalid document size")
        request = rt.ReadFileRequest(
            run_id=self.host.run_id,
            identity=self.host.identity,
            node_id=self.id,
            file_id=file_id,
            workflow_tool_path=self.host.workflow_tool_path,
        )
        content = bytearray()
        try:
            stream = self.host.client.compute.ReadFileStream(request, timeout=HOST_EXECUTION_TIMEOUT_SECONDS)
            for chunk in self.host.track_stream(stream):
                if len(content) + len(chunk.data) > size:
                    raise ValueError("Document exceeds authorized size")
                content.extend(chunk.data)
        except grpc.RpcError as error:
            raise ValueError(f"Document read failed: {error.code().name}") from None
        if len(content) != size:
            raise ValueError("Incomplete document")
        return content.decode("utf-8")

    def _run(self) -> NodeRunResult:
        segment = self.runtime_state.variable_pool.get(self.node_data.variable_selector)
        if segment is None:
            raise ValueError("Missing document")
        value = segment.value
        text = [self._read(file) for file in value] if isinstance(value, list) else self._read(value)
        return NodeRunResult(status=WorkflowNodeExecutionStatus.SUCCEEDED, outputs={"text": text})
