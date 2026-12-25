# API Tests Agent Guide

Scoped rules for all tests under `api/tests/`. Supplements `api/AGENTS.md` and `api/README.md#testing`.

## What To Test (High Signal Only)

- Test observable behavior, domain invariants, validation/permission boundaries, state transitions, error paths, and external contracts.
- Do NOT add tests for:
  - Enum member values/distinctness, constant definitions, or default-only config/Pydantic fields without custom logic.
  - Plain ORM/Pydantic/dataclass field-assignment round-trips or trivial exception subclasses.
  - Pure delegation checks that only mirror implementation calls via mocks (e.g. asserting `repo.foo.assert_called_once_with(...)` on a pass-through method).
  - Large brittle JSON baseline snapshots coupled to incidental payload formatting.
- Prefer testing through real objects and real route/service boundaries rather than `unwrap(...)`, `SimpleNamespace`, or `MagicMock` chains.

## Structure And Readability

- Extract concise file-local builder helpers (e.g. `_make_account(...)`) with sensible defaults so each test only passes fields relevant to its assertion. Put shared fakes/builders under `api/tests/helpers/unit/`.
- Omit boilerplate module/class summary docstrings and `# Arrange` / `# Act` / `# Assert` comments. Write comments only for non-obvious invariants, edge cases, or external quirks.
- Use `@pytest.mark.parametrize` for lightweight in-memory variants, but do NOT stack multiple `@pytest.mark.parametrize` decorators into Cartesian products when pairwise combinations cover all branches.

## Fixture And Execution Performance

- **Avoid `parametrize` multiplication on heavy fixtures**: When a test uses `sqlite_engine`, `sqlite_session_factory`, or a file-level `autouse` DB fixture, loop over small validation/rejection matrices inside a single test function (clearing rows with `delete(...)` between iterations if needed) instead of duplicating DB setup per case.
- **Keep pure logic tests out of `autouse` DB fixtures**: Do not put `autouse=True` DB seeding on modules that also contain pure in-memory tests.
- **Respect the lazy SQLite harness in `api/tests/unit_tests/conftest.py`**:
  - Never call `TypeBase.metadata.create_all(...)` or `table.create(...)` in unit tests or nested `conftest.py`—the template database already has the full schema.
  - Do not request `sqlite_engine` / `sqlite_session` or read `session_factory.get_session_maker().kw["bind"]` in tests that do not access the database.
- **Reuse heavy app and filesystem setup at module scope**:
  - Cache `DifyApp` / `Flask` + blueprint/login setup via `@functools.cache` or `scope="module"` fixtures; isolate per-test state with `monkeypatch.setitem(app.extensions, ...)`. Never call `create_app()` or re-register blueprints inside every test.
  - For tests needing temporary git repositories (e.g. contract/guard tests), initialize a `scope="module"` template repo once and clone it per test via `shutil.copytree`.
- Avoid per-test full scans of global registries (e.g. `sys.modules`) inside `autouse` fixtures; cache incrementally if scanning is unavoidable.

## Isolation And Determinism

- Never `time.sleep` in unit tests, and never monkeypatch global stdlib functions like `time.sleep`; patch the binding on the module under test (e.g. `target_module.sleep`).
- Avoid strict equality on wall-clock or TTL assertions (e.g. Redis `PTTL`); assert explicit bounds or tolerances.
