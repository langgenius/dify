"""Public version discovery never needs a workspace or an account."""

import logging
from collections.abc import Callable, Mapping
from dataclasses import dataclass

from packaging.version import InvalidVersion, Version

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class VersionInfo:
    version: str
    release_notes: str


@dataclass(frozen=True, slots=True)
class VersionService:
    """Use deployment settings and a single release lookup that raises on transport or decoding failure."""

    installed_version: str
    update_url: Callable[[], str]
    fetch: Callable[[str, str], Mapping[str, str]]

    def check(self, current_version: str) -> VersionInfo:
        """Compare a client version with the advertised release, without storing client state.

        Disabled checks, invalid versions and non-upgrades report the installed version.
        Only lookup failures echo the client version. Only upgrades carry notes.
        """
        installed = VersionInfo(self.installed_version, "")
        url = self.update_url()
        if not url:
            return installed

        try:
            release = self.fetch(url, current_version)
        except Exception as error:
            logger.warning("Check update version error: %s.", error)
            return VersionInfo(current_version, "")

        latest = release.get("version", self.installed_version)
        try:
            if Version(latest) > Version(current_version):
                return VersionInfo(latest, release.get("release_notes", ""))
        except InvalidVersion:
            logger.warning("Invalid version format: latest=%s, current=%s", latest, current_version)
        return installed
