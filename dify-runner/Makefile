.PHONY: test test-api test-diff test-integration
test:
	uv run --project worker --python 3.12 python -m unittest discover -s worker/tests
	uv run --project worker --python 3.12 go test -count=1 -tags interop ./...

test-api:
	uv sync --project worker --locked --python 3.12 --reinstall-package dify-runner-core --reinstall-package dify-runner-worker --reinstall-package dify-app-proto
	go build -o "$(CURDIR)/worker/.venv/bin/dify-runner" ./cmd/dify-runner
	cd .. && DIFY_RUNNER_TEST_BINARY="$(CURDIR)/worker/.venv/bin/dify-runner" uv run --project api --no-sync \
		pytest -q --no-cov api/tests/unit_tests/controllers/test_app_runtime.py api/tests/unit_tests/core/app/runner/test_differential_parity.py api/tests/unit_tests/core/tools/workflow_as_tool/test_tool.py

test-diff:
	uv sync --project worker --locked --python 3.12 --reinstall-package dify-runner-core --reinstall-package dify-runner-worker --reinstall-package dify-app-proto
	go build -o "$(CURDIR)/worker/.venv/bin/dify-runner" ./cmd/dify-runner
	cd .. && DIFY_RUNNER_TEST_BINARY="$(CURDIR)/worker/.venv/bin/dify-runner" uv run --project api --no-sync \
		pytest -q --no-cov api/tests/unit_tests/core/app/runner/test_differential_parity.py

test-integration:
	uv sync --project worker --locked --python 3.12 --reinstall-package dify-runner-core --reinstall-package dify-runner-worker --reinstall-package dify-app-proto
	go build -o "$(CURDIR)/worker/.venv/bin/dify-runner" ./cmd/dify-runner
	cd .. && DIFY_RUNNER_TEST_BINARY="$(CURDIR)/worker/.venv/bin/dify-runner" uv run --project api --no-sync \
		pytest -q --no-cov api/tests/e2e_tests/containers/controllers/service_api/app/test_workflow_runtime_modes.py
