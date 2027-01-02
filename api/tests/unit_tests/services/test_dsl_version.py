import pytest

from services.entities.dsl_entities import OLDER_DSL_VERSION_WARNING_CODE, check_declared_version
from services.entities.dsl_import_status import ImportStatus

CURRENT = "0.7.0"


@pytest.mark.parametrize(
    ("declared", "current", "expected"),
    [
        ("not-a-version", CURRENT, ImportStatus.FAILED),
        ("99.0.0", CURRENT, ImportStatus.PENDING),
        ("0.9.0", "1.2.0", ImportStatus.PENDING),
        (CURRENT, CURRENT, ImportStatus.COMPLETED),
        (CURRENT, "0.7.3", ImportStatus.COMPLETED),
    ],
)
def test_check_declared_version_warns_only_for_an_older_minor_version(
    declared: str, current: str, expected: ImportStatus
) -> None:
    assert check_declared_version(declared, current) == (expected, [])


def test_check_declared_version_names_both_versions() -> None:
    status, [warning] = check_declared_version("0.4.0", CURRENT)

    assert status == ImportStatus.COMPLETED_WITH_WARNINGS
    assert warning.code == OLDER_DSL_VERSION_WARNING_CODE
    assert warning.path == "version"
    assert warning.message.startswith("The DSL is version 0.4.0, older than this server's 0.7.0.")
    assert "imported as is" in warning.message
    assert warning.details == {"imported_version": "0.4.0", "current_version": CURRENT}


@pytest.mark.parametrize("declared", [None, ""])
def test_check_declared_version_says_a_missing_version_is_missing(declared: str | None) -> None:
    status, [warning] = check_declared_version(declared, CURRENT)

    assert status == ImportStatus.COMPLETED_WITH_WARNINGS
    assert warning.message.startswith("The DSL has no version, so it was read as 0.1.0")
    assert warning.details == {"imported_version": None, "current_version": CURRENT}
