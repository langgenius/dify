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
COPY packages/contracts/package.json /app/packages/contracts/
COPY packages/dev-proxy/package.json /app/packages/dev-proxy/
COPY packages/dify-ui/package.json /app/packages/dify-ui/
COPY packages/iconify-collections/package.json /app/packages/iconify-collections/
COPY packages/nuqs-jotai/package.json /app/packages/nuqs-jotai/
COPY packages/tooling/package.json /app/packages/tooling/
COPY packages/tsconfig/package.json /app/packages/tsconfig/

RUN corepack install
RUN pnpm install --frozen-lockfile --filter dify-web... --ignore-scripts


# build resources
FROM base AS builder
WORKDIR /app
COPY --from=packages /app/ .
COPY . .

WORKDIR /app/web
ENV NODE_OPTIONS="--max-old-space-size=4096"
ENV pnpm_config_verify_deps_before_run=false
# The unused translations check runs in pull requests and the merge queue. It does not change the output.
RUN DIFY_SKIP_I18N_ANALYSIS=true pnpm build && pnpm precompress


# production stage
FROM base AS production

# Pick up Alpine fixes newer than the node image, and drop npm: only node runs here.
RUN apk upgrade --no-cache \
    && rm -rf /usr/local/lib/node_modules/npm /usr/local/bin/npm /usr/local/bin/npx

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
