# Go shellctl sandbox image — provides a sandboxed runtime environment
# with common dev tools (Node.js, Python, pnpm, uv) for agent-managed jobs.
#
# Build (from repository root):
#   docker build -f dify-agent-runtime/docker/Dockerfile -t dify-agent-local-sandbox:local .

# ── Go build stage ───────────────────────────────────────────────────────────
FROM golang:1.26 AS go-builder

WORKDIR /src
COPY dify-agent-runtime/go.mod dify-agent-runtime/go.sum ./
RUN go mod download
COPY dify-agent-runtime/ .
RUN CGO_ENABLED=0 go build -o /bin/shellctl ./cmd/shellctl && \
    CGO_ENABLED=0 go build -o /bin/shellctl-sanitize-pty ./cmd/sanitize-pty && \
    CGO_ENABLED=0 go build -o /bin/shellctl-runner-exit ./cmd/runner-exit && \
    CGO_ENABLED=0 go build -o /bin/shellctl-runner ./cmd/runner && \
    CGO_ENABLED=0 go build -o /bin/dify-agent ./cmd/dify-agent-cli

# ── difyctl build stage ──────────────────────────────────────────────────────
FROM oven/bun:1.4.2 AS difyctl-builder

ARG TARGETARCH
ARG COMMIT_SHA=unknown

WORKDIR /repo
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY patches ./patches
COPY cli/package.json ./cli/package.json

RUN set -eu; \
    case "${TARGETARCH}" in \
        amd64) pnpm_pkg="@pnpm/exe.linux-x64" ;; \
        arm64) pnpm_pkg="@pnpm/exe.linux-arm64" ;; \
        *) echo "Unsupported architecture for pnpm: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    pnpm_version="$(bun -e 'const pm = require("./package.json").packageManager || ""; const m = pm.match(/^pnpm@([^+]+)/); if (!m) process.exit(1); console.log(m[1])')"; \
    mkdir -p /tmp/pnpm-bin \
    && bun add --cwd /tmp/pnpm-bin "${pnpm_pkg}@${pnpm_version}" \
    && mv "/tmp/pnpm-bin/node_modules/${pnpm_pkg}/pnpm" /usr/local/bin/pnpm \
    && rm -rf /tmp/pnpm-bin \
    && pnpm --config.engine-strict=false install --frozen-lockfile --filter @langgenius/difyctl --prod --ignore-scripts

COPY cli/bin ./cli/bin
COPY cli/src ./cli/src
COPY cli/scripts ./cli/scripts
COPY cli/tsconfig.json ./cli/tsconfig.json
COPY skills/difyctl ./skills/difyctl

RUN set -eu; \
    case "${TARGETARCH}" in \
        amd64) bun_target="bun-linux-x64" ;; \
        arm64) bun_target="bun-linux-arm64" ;; \
        *) echo "Unsupported architecture for difyctl: ${TARGETARCH}" >&2; exit 1 ;; \
    esac; \
    bun cli/scripts/generate-command-tree.ts; \
    cli_version="$(bun -e 'console.log(require("./cli/package.json").version)')"; \
    cli_channel="$(bun -e 'console.log(require("./cli/package.json").difyctl.channel)')"; \
    build_date="$(date -u +%Y-%m-%dT%H:%M:%SZ)"; \
    bun build /repo/cli/bin/run.ts \
        --asset /repo/skills/difyctl \
        --target="${bun_target}" \
        --compile \
        --minify \
        --define "__DIFYCTL_VERSION__=\"${cli_version}\"" \
        --define "__DIFYCTL_CHANNEL__=\"${cli_channel}\"" \
        --define "__DIFYCTL_COMMIT__=\"${COMMIT_SHA}\"" \
        --define "__DIFYCTL_BUILD_DATE__=\"${build_date}\"" \
        --define "__DIFYCTL_COMPILED__=true" \
        --outfile=/tmp/difyctl-bin \
    && mv /tmp/difyctl-bin /bin/difyctl

# ── Runtime stage ────────────────────────────────────────────────────────────
FROM python:3.13-slim-bookworm AS production

ARG NODE_VERSION=24.24.0
ARG PNPM_VERSION=12.30.1
ARG UV_VERSION=0.13.4
# pip vendors urllib3 and msgpack; the version in the base image bundles outdated copies.
ARG PIP_VERSION=26.3.1

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        bash \
        ca-certificates \
        curl \
        file \
        git \
        iproute2 \
        jq \
        less \
        openssh-client \
        procps \
        ripgrep \
        tini \
        tmux \
        unzip \
        xz-utils \
        zip \
    && node_arch="$(dpkg --print-architecture)" \
    && case "${node_arch}" in \
        amd64) node_arch="x64" ;; \
        arm64) node_arch="arm64" ;; \
        *) echo "Unsupported Node.js architecture: ${node_arch}" >&2; exit 1 ;; \
    esac \
    && node_dist="node-v${NODE_VERSION}-linux-${node_arch}" \
    && curl -fsSLO "https://nodejs.org/dist/v${NODE_VERSION}/SHASUMS256.txt" \
    && curl -fsSLO "https://nodejs.org/dist/v${NODE_VERSION}/${node_dist}.tar.xz" \
    && grep " ${node_dist}.tar.xz\$" SHASUMS256.txt | sha256sum -c - \
    && tar -xJf "${node_dist}.tar.xz" -C /usr/local --strip-components=1 \
    && rm -f SHASUMS256.txt "${node_dist}.tar.xz" \
    && npm install --global "pnpm@${PNPM_VERSION}" \
    && npm cache clean --force \
    && rm -rf /var/lib/apt/lists/*

RUN python -m pip install --no-cache-dir --upgrade "pip==${PIP_VERSION}" "uv==${UV_VERSION}"

# Go binaries
COPY --from=go-builder /bin/shellctl /usr/local/bin/shellctl
COPY --from=go-builder /bin/shellctl-sanitize-pty /usr/local/bin/shellctl-sanitize-pty
COPY --from=go-builder /bin/shellctl-runner-exit /usr/local/bin/shellctl-runner-exit
COPY --from=go-builder /bin/shellctl-runner /usr/local/bin/shellctl-runner
COPY --from=go-builder /bin/dify-agent /usr/local/bin/dify-agent

# Bundled difyctl binary (outside PATH) and read-only skill references
COPY --from=difyctl-builder --chmod=0755 /bin/difyctl /usr/local/libexec/dify-agent/difyctl
COPY skills/difyctl /usr/local/share/dify-agent/skills/difyctl

RUN useradd --create-home --shell /bin/sh dify \
    && mkdir -p /workspace \
    && chown dify:dify /home \
    && chown -R dify:dify /home/dify /workspace

USER dify
WORKDIR /home/dify

EXPOSE 5004

ENTRYPOINT ["/usr/bin/tini", "-g", "--"]
CMD ["shellctl", "serve", "--listen", "0.0.0.0:5004"]
