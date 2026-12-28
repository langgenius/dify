MODULE := github.com/langgenius/dify/dify-app-proto/go
TOOLS := $(CURDIR)/.tools
PROTO := $(wildcard proto/dify_app_proto/*/v1/*.proto)
UV := uv run --no-project --python 3.12

.PHONY: generate test
generate:
	GOBIN=$(TOOLS) go install google.golang.org/protobuf/cmd/protoc-gen-go@v1.36.11
	GOBIN=$(TOOLS) go install google.golang.org/grpc/cmd/protoc-gen-go-grpc@v1.5.1
	PATH="$(TOOLS):$$PATH" $(UV) --with grpcio-tools==1.71.0 --with mypy-protobuf==3.6.0 \
		python -m grpc_tools.protoc -I proto \
		--go_out=go --go_opt=module=$(MODULE) \
		--go-grpc_out=go --go-grpc_opt=module=$(MODULE) \
		--python_out=python/src --grpc_python_out=python/src \
		--mypy_out=python/src --mypy_grpc_out=python/src $(PROTO)

test:
	cd go && go test ./...
	$(UV) --refresh-package dify-app-proto --with ./python --with grpcio==1.76.0 --with protobuf==5.29.6 python tests/roundtrip.py
