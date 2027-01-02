# syntax=docker/dockerfile:1.7

FROM golang:1.26-alpine AS builder
WORKDIR /src/dify-kms

COPY dify-kms/go.mod dify-kms/go.sum ./
RUN go mod download

COPY dify-kms/cmd ./cmd
COPY dify-kms/internal ./internal
COPY dify-kms/migrations ./migrations

RUN CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/dify-kms ./cmd/dify-kms \
    && CGO_ENABLED=0 GOOS=linux go build -trimpath -ldflags="-s -w" -o /out/kms-init ./cmd/kms-init

FROM alpine:3.21
RUN apk add --no-cache ca-certificates wget \
    && adduser -D -H -u 10001 dify

COPY --from=builder /out/dify-kms /usr/local/bin/dify-kms
COPY --from=builder /out/kms-init /usr/local/bin/kms-init

USER 10001
EXPOSE 8443

ENTRYPOINT ["/usr/local/bin/dify-kms"]
