.PHONY: build lint test unit e2e

build:
	go -C runner build -o ../dist/dify-app-runner ./cmd/dify-app-runner
	uv build --directory worker --wheel
	uv sync --directory worker --locked

lint:
	go -C runner vet ./...
	uv run --directory worker --locked ruff check src tests ../tests
	uv run --directory worker --locked ruff format --check src tests ../tests
	uv run --directory worker --locked pyrefly check src tests ../tests

test: unit e2e

unit:
	go -C runner test -race -count=1 ./...
	uv run --directory worker --locked pytest -q tests

e2e: build
	uv run --directory worker --locked pytest -q ../tests
