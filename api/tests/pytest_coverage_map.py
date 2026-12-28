"""Label recorded coverage with the test file that is running."""

import coverage
import pytest


class CoverageMapPlugin:
    """Switch the coverage context once per test file, which costs far less than once per test.

    Lines that run during collection keep the empty context, because no single test file owns them.
    """

    def __init__(self) -> None:
        self.current: str | None = None

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_logstart(self, nodeid: str) -> None:
        filename = nodeid.split("::", 1)[0]
        if not filename.startswith("api/"):
            filename = f"api/{filename}"
        active = coverage.Coverage.current()
        if active is not None and filename != self.current:
            active.switch_context(filename)
            self.current = filename
