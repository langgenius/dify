"""Internal host access. The shared service key travels only in gRPC metadata."""

import grpc
from dify_app_proto.runtime.v1 import runtime_pb2_grpc as runtime


class GrpcRuntimeClient:
    """One authenticated channel per run; never share this client across runs."""

    def __init__(
        self, target: str, credentials: grpc.ChannelCredentials, inner_key: str
    ) -> None:
        if not inner_key or not inner_key.isascii() or not inner_key.isprintable() or " " in inner_key:
            raise ValueError("INNER_API_KEY is required")

        def authenticate(_context, callback):
            callback((("x-inner-api-key", inner_key),), None)

        auth = grpc.composite_channel_credentials(
            credentials, grpc.metadata_call_credentials(authenticate)
        )
        self._channel = grpc.secure_channel(target, auth)
        self.discovery = runtime.RuntimeDiscoveryServiceStub(self._channel)
        self.revision = runtime.RevisionServiceStub(self._channel)
        self.state = runtime.ExecutionStateServiceStub(self._channel)
        self.pause = runtime.PauseServiceStub(self._channel)
        self.model = runtime.ModelServiceStub(self._channel)
        self.knowledge = runtime.KnowledgeServiceStub(self._channel)
        self.compute = runtime.ToolAndComputeServiceStub(self._channel)

    def close(self) -> None:
        """Release this run's channel and cancel outstanding callbacks."""
        self._channel.close()
