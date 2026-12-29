"""Router and internal route-sink protocols decoupled from CE deployment topology."""

from typing import Protocol

from dify_app_proto.routing.v1 import routing_pb2 as routing


class Router(Protocol):
    """Resolve runner endpoints and persisted run ownership independently of rollout policy."""

    def resolve_endpoint(self, request: routing.ResolveEndpointRequest) -> routing.RunnerEndpoint: ...
    def resolve_run(self, request: routing.ResolveRunRequest) -> routing.ResolveRunResponse: ...
    def resolve_resume(self, request: routing.ResolveResumeRequest) -> routing.ResolveResumeResponse: ...


class RouteSink(Protocol):
    """Publish and reconcile persisted run ownership transitions."""

    def upsert_run_route(self, request: routing.UpsertRunRouteRequest) -> routing.UpsertRunRouteResponse: ...
    def delete_run_route(self, request: routing.DeleteRunRouteRequest) -> routing.DeleteRunRouteResponse: ...
