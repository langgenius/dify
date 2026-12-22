# base image
ARG NODE_VERSION=24.24.0
FROM node:${NODE_VERSION}-alpine AS base
LABEL maintainer="takatost@gmail.com"

# if you located in China, you can use aliyun mirror to speed up
# RUN sed -i 's/dl-cdn.alpinelinux.org/mirrors.aliyun.com/g' /etc/apk/repositories

# if you located in China, you can use taobao registry to speed up
# RUN npm config set registry https://registry.npmmirror.com

RUN apk add --no-cache tzdata
RUN corepack enable
ENV PNPM_HOME="/pnpm"
ENV PATH="$PNPM_HOME:$PATH"
ARG NEXT_PUBLIC_BASE_PATH=""
ENV NEXT_PUBLIC_BASE_PATH="$NEXT_PUBLIC_BASE_PATH"


# install packages
FROM base AS packages

WORKDIR /app

COPY package.json pnpm-lock.yaml pnpm-workspace.yaml /app/
COPY patches /app/patches
COPY web/package.json /app/web/
COPY e2e/package.json /app/e2e/
COPY sdks/nodejs-client/package.json /app/sdks/nodejs-client/
COPY packages /app/packages

RUN corepack install
RUN pnpm install --frozen-lockfile --ignore-scripts


# export the OpenAPI documents that the API contracts are rendered from
# The result is platform independent, so a multi-platform build runs this stage once.
FROM --platform=$BUILDPLATFORM python:3.13-slim-bookworm AS schemas
RUN pip install --no-cache-dir uv==0.13.4
RUN apt-get update \
    && apt-get install -y --no-install-recommends git g++ libmpfr-dev libmpc-dev
WORKDIR /app
COPY api/pyproject.toml api/uv.lock api/
COPY api/providers api/providers
COPY dify-agent/pyproject.toml dify-agent/README.md dify-agent/
COPY dify-agent/src dify-agent/src
RUN uv sync --project api --frozen --no-dev --group evaluation
COPY api api
RUN uv run --project api --frozen --no-sync python api/dev/export_contract_documents.py > /openapi-documents.json


# build resources
FROM base AS builder
WORKDIR /app
COPY --from=packages /app/ .
COPY . .
COPY --from=schemas /openapi-documents.json /openapi-documents.json
ENV DIFY_OPENAPI_DOCUMENTS=/openapi-documents.json

WORKDIR /app/web
ENV NODE_OPTIONS="--max-old-space-size=4096"
ENV pnpm_config_verify_deps_before_run=false
# The unused translations check runs in pull requests and the merge queue. It does not change the output.
RUN DIFY_SKIP_I18N_ANALYSIS=true pnpm build


# production stage
FROM base AS production

ENV NODE_ENV=production
ENV DEPLOY_ENV=PRODUCTION
ENV CONSOLE_API_URL=http://127.0.0.1:5001
ENV APP_API_URL=http://127.0.0.1:5001
ENV MARKETPLACE_API_URL=https://marketplace.dify.ai
ENV MARKETPLACE_URL=https://marketplace.dify.ai
ENV PORT=3000
ENV HOSTNAME=0.0.0.0

# set timezone
ENV TZ=UTC
RUN ln -s /usr/share/zoneinfo/${TZ} /etc/localtime \
    && echo ${TZ} > /etc/timezone

# Create non-root user
ARG dify_uid=1001
RUN addgroup -S -g ${dify_uid} dify && \
    adduser -S -u ${dify_uid} -G dify -s /bin/ash -h /home/dify dify && \
    mkdir /app && \
    chown -R dify:dify /app

WORKDIR /app

COPY --from=builder --chown=dify:dify /app/web/dist/client ./dist/client
COPY --from=builder --chown=dify:dify /app/web/dist/server ./dist/server
COPY --chown=dify:dify --chmod=755 web/docker/entrypoint.sh ./entrypoint.sh

ARG COMMIT_SHA
ENV COMMIT_SHA=${COMMIT_SHA}

USER dify
EXPOSE 3000
ENTRYPOINT ["/bin/sh", "./entrypoint.sh"]
