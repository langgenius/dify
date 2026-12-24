from typing import Never

import httpx
import pytest

from services.version_service import VersionInfo, VersionService


def test_disabled_check_does_not_contact_update_server() -> None:
    """An empty URL must return the installed version without I/O."""

    def forbidden(_url: str, _current_version: str) -> Never:
        pytest.fail("disabled update check")

    assert VersionService("2.0", lambda: "", forbidden).check("1.0") == VersionInfo("2.0", "")


@pytest.mark.parametrize("failure", [httpx.ReadTimeout("timeout"), ValueError("bad JSON")])
def test_unavailable_server_returns_client_version(failure: Exception, caplog: pytest.LogCaptureFixture) -> None:
    """A failed request or decode must echo the client version and log a warning."""

    def unavailable(_url: str, _current_version: str) -> Never:
        raise failure

    assert VersionService("2.0", lambda: "https://example.org", unavailable).check("1.0") == VersionInfo("1.0", "")
    assert "Check update version error" in caplog.text


@pytest.mark.parametrize(("latest", "current"), [("invalid", "1.0"), ("3.0", "bad")])
def test_invalid_version_returns_installed_version(latest: str, current: str, caplog: pytest.LogCaptureFixture) -> None:
    """Malformed version strings suppress release notes and preserve the installed version."""
    service = VersionService(
        "2.0",
        lambda: "https://example.org",
        lambda _url, _current_version: {"version": latest, "release_notes": "notes"},
    )
    assert service.check(current) == VersionInfo("2.0", "")
    assert "Invalid version format" in caplog.text


@pytest.mark.parametrize(
    ("latest_version", "current_version", "expected"),
    [
        ("1.0.1", "1.0.0", True),
        ("1.1.0", "1.0.0", True),
        ("2.0.0", "1.9.9", True),
        ("1.0.0", "1.0.0", False),
        ("1.0.0", "1.0.1", False),
        ("1.0.0", "2.0.0", False),
        ("1.0.1", "1.0.0-beta", True),
        ("1.0.0", "1.0.0-alpha", True),
        ("1.0.0-beta", "1.0.0-alpha", True),
        ("1.0.0", "1.0.0-rc1", True),
        ("1.0.0", "0.9.9", True),
        ("1.0.0", "1.0.0-dev", True),
    ],
)
def test_version_selection(latest_version: str, current_version: str, expected: bool) -> None:
    """Only a newer release replaces the installed version and supplies notes."""
    service = VersionService(
        "0.5",
        lambda: "https://example.org",
        lambda _url, _current_version: {"version": latest_version, "release_notes": "notes"},
    )
    assert service.check(current_version) == (
        VersionInfo(latest_version, "notes") if expected else VersionInfo("0.5", "")
    )


def test_missing_version_uses_installed_version_for_comparison() -> None:
    """Missing version metadata still allows notes when the server is ahead of the client."""
    service = VersionService(
        "2.0", lambda: "https://example.org", lambda _url, _current_version: {"release_notes": "notes"}
    )
    assert service.check("1.0") == VersionInfo("2.0", "notes")
