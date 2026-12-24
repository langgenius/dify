# Affected API test selection

A pull request runs only the API tests its change can reach. The merge queue runs every test,
so a test that selection misses fails there instead of reaching main.

## Recording

Merge queue runs pass `--record-coverage-map` to pytest. It labels coverage with the running
test file, and `select_affected_tests.py record` reduces each shard's data to the functions that
each test file executed. The shards upload `api-coverage-map-*` artifacts, kept for seven days.
A pull request downloads them from the latest successful merge queue run that has them.

## Selection

| Changed | Selected tests |
| --- | --- |
| Function body | Test files that executed the function |
| Constant, class, or import | Test files that executed code using the name, followed through imports |
| Decorator, condition, or statement that binds no name | Test files that executed the module or a direct importer |
| Method added to a class | Test files that use the class, narrowed to those that ran an inherited method of that name |
| Setting in `api/configs/` | Test files that executed code reading the setting, and the configuration tests |
| Body of a `conftest.py` function | Test files that request the fixture; all below if it applies implicitly or no test names it |
| Anything else in `conftest.py`, or a test package's `__init__.py` | Every test file below it |
| Other test support file or test module, also when deleted | Test files that import it |
| Data, scripts, `docker/` | `_PATH_RULES`, then code that names the file |

When other code that runs on import changes and none of these rules finds a test, the tests that executed
the module or a direct importer run, because the module may no longer load.

The record also holds a digest of every test file. Test files that changed on main after it was made
always run with a production change.

Coverage does not follow child processes. Tests that start one through `sys.executable` or
`multiprocessing` always run with a production change, except the ones that only run repository scripts.

Integration tests have no record. They are skipped only when the change touches neither
production code nor their own files.

Everything runs when dependencies or the test workflow change, when a data file has no
explanation, when a production change has no complete record, and when selection itself fails.
The job summary shows the reason. Partial runs upload neither coverage nor timings, because
Codecov and the timing baseline would read them as complete.

## Known gaps

- Work done once per process, such as a cached function or a session fixture, is credited only
  to the first test file that triggers it.
- Tests that scan the repository, such as generated-document checks, are not linked to the
  source files they read.
- Production code that changed on main after the record was made is not compared, so its new calls to the
  edited function are not seen.
- A changed method signature does not lead to tests that replace the method, and moving a statement
  counts as no change.
- A new subclass, abstract method, or property is not matched against what its base classes or existing
  subclasses expect.
- Code added to a production package's `__init__.py` leads to the initializer's importers, not to every
  module in the package.
- A module that a shared test helper names in a string, instead of importing it, is not linked to its tests.
- A new file that is discovered by scanning a package selects no test by itself.

These gaps are accepted: closing them costs more rules than the merge queue failures they prevent.
When the merge queue repeatedly fails on tests that pull requests skipped, extend `_PATH_RULES` or
the rule for that kind of change.

## Local use

Run from the repository root, with a clean checkout of the change:

```sh
gh run download <merge-queue-run-id> --pattern 'api-coverage-map-*' --dir /tmp/coverage-map
uv run --project api python api/dev/select_affected_tests.py select \
  --base origin/main --map-dir /tmp/coverage-map --output /tmp/selection.json
```
