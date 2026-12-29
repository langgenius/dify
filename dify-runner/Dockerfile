# syntax=docker/dockerfile:1

FROM golang:1.24-bookworm AS go-builder

WORKDIR /src
COPY dify-app-proto/go ./dify-app-proto/go
COPY dify-runner/go.mod dify-runner/go.sum ./dify-runner/
COPY dify-runner/cmd ./dify-runner/cmd
COPY dify-runner/internal ./dify-runner/internal

WORKDIR /src/dify-runner
RUN CGO_ENABLED=0 go build -trimpath -o /usr/local/bin/dify-runner ./cmd/dify-runner


FROM python:3.12-slim-bookworm AS python-builder

ENV UV_VERSION=0.11.7
RUN pip install --no-cache-dir uv==${UV_VERSION}

WORKDIR /app
COPY dify-app-proto/python ./dify-app-proto/python
COPY dify-runner/python ./dify-runner/python
COPY dify-runner/worker ./dify-runner/worker

RUN uv sync --project /app/dify-runner/worker --locked --no-dev


FROM python:3.12-slim-bookworm AS runtime

ARG dify_uid=1001
RUN groupadd -r -g ${dify_uid} dify \
    && useradd -r -u ${dify_uid} -g ${dify_uid} -s /bin/bash dify \
    && mkdir -p /app \
    && chown -R dify:dify /app

WORKDIR /app/dify-runner

COPY --from=go-builder /usr/local/bin/dify-runner /usr/local/bin/dify-runner
COPY --from=python-builder --chown=dify:dify /app/dify-app-proto/python /app/dify-app-proto/python
COPY --from=python-builder --chown=dify:dify /app/dify-runner/python /app/dify-runner/python
COPY --from=python-builder --chown=dify:dify /app/dify-runner/worker /app/dify-runner/worker

USER dify

ENTRYPOINT ["/usr/local/bin/dify-runner"]
CMD ["-port", "50051", "-runtime-port", "50052", "-runner-id", "docker-local", "-advertise", "127.0.0.1:50051", "-workers", "4", "-timeout", "2m", "-python", "/app/dify-runner/worker/.venv/bin/python"]
