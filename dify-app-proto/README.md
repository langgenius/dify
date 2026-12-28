# Dify application and runtime contracts

The two proto3 files under `proto/dify_app_proto/` are the wire contract.
Both sides consume the checked-in Go module (`go/`) and installable Python
package (`python/`, including `.pyi` files). Neither depends on the API or runner.

| Contract | Caller | Server |
| --- | --- | --- |
| [ApplicationService](proto/dify_app_proto/application/v1/application.proto) | Host after endpoint resolution | Runner Go shell |
| [RevisionService](proto/dify_app_proto/runtime/v1/runtime.proto) | Go shell on cache miss or warmup | Host |
| Other runtime services | Python worker via `GrpcRuntimeClient` | Host |

The host is `dify-api` for CE and Cloud, or the enterprise runtime for managed
environments. Scheduling, routing and deployment readiness stay outside these
services.

## Development

From the repository root with Go 1.24+, Make and uv (Python 3.12):

```sh
make -C dify-app-proto generate
make -C dify-app-proto test
```

Generation installs pinned Go plugins locally and uses the compiler bundled
with `grpcio-tools`. Commit generated sources alongside schema changes. The
test compiles the Go bindings and exercises unary, server-streaming and
client-streaming calls over loopback using the installed Python package
with the API's gRPC/protobuf versions. No runner or database is required.

## Wire conventions

These v1 contracts are drafts. The application messages and RPC signatures
follow the design RFC. Runtime payloads beyond `RuntimeScope` and
`RuntimeDescriptor`, the file reference, stop response, warmup and health
messages are initial proposals for host/runner review.

- Keep field numbers stable. Reserve removed field numbers and names. Use a
  new package version for incompatible changes.
- `*_json` bytes carry UTF-8 JSON; absent bytes mean no payload. DSL, checkpoints
  and file data are binary. Do not include platform credentials in these fields.
- A run token is scoped to one run and sent as `authorization: Bearer …` on
  callbacks. The host must verify claims and authorize every resource ID.
  Neither `ActorContext` nor request selectors grant access.
- `Describe` advertises implemented capabilities. A generated method alone
  does not imply support. Unsupported RPCs return `UNIMPLEMENTED`.
