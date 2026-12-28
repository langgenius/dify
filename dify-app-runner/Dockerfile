FROM golang:1.24.13-bookworm AS builder
WORKDIR /src/dify-app-runner/runner
COPY dify-app-proto/go /src/dify-app-proto/go
COPY dify-app-runner/runner/go.mod dify-app-runner/runner/go.sum ./
RUN go mod download
COPY dify-app-runner/runner/ ./
RUN CGO_ENABLED=0 go build -mod=readonly -trimpath -o /out/dify-app-runner ./cmd/dify-app-runner

FROM python:3.13-slim-bookworm AS packages
WORKDIR /src/dify-app-runner/worker
RUN pip install --no-cache-dir uv==0.12.9
COPY dify-app-proto/python /src/dify-app-proto/python
COPY dify-app-runner/worker/pyproject.toml dify-app-runner/worker/uv.lock ./
COPY dify-app-runner/worker/src ./src
RUN UV_PROJECT_ENVIRONMENT=/opt/venv uv sync --locked --no-dev --no-editable

FROM python:3.13-slim-bookworm AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends tini \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --gid 1001 dify && useradd --uid 1001 --gid dify --create-home dify
COPY --from=builder /out/dify-app-runner /usr/local/bin/dify-app-runner
COPY --from=packages /opt/venv /opt/venv
ENV PATH="/opt/venv/bin:${PATH}" PYTHONDONTWRITEBYTECODE=1
WORKDIR /home/dify
USER dify
EXPOSE 50051
ENTRYPOINT ["/usr/bin/tini", "-g", "--", "/usr/local/bin/dify-app-runner"]
CMD ["serve", "--listen", "0.0.0.0:50051"]
