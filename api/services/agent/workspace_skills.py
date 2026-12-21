"""Resolve already-authorized Workspace Skill bindings to their published content."""

from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Protocol

from models.agent_config_entities import validate_config_skill_name
from services.agent.config_assets_store import (
    SkillIdentity,
    WorkspaceSkillSelection,
    WorkspaceSkillSource,
    WorkspaceSkillStore,
)


def validate_skill_name(name: str) -> str:
    """Return a normalized Workspace Skill name or raise ValueError before looking up any bindings."""
    normalized = validate_config_skill_name(name)
    if normalized.startswith("-") or normalized.endswith("-") or "--" in normalized:
        raise ValueError("skill name must not start/end with '-' or contain consecutive '-'")
    if "_" in normalized:
        raise ValueError("skill name must use '-' instead of '_'")
    return normalized


class WorkspaceSkillCodec(Protocol):
    """Share the Skill editor's ZIP limits and SKILL.md format without any persistence calls."""

    def read_legacy_identity(self, payload: bytes) -> SkillIdentity | None:
        """Read the published name from SKILL.md, returning None for unusable legacy metadata."""
        ...

    def normalize_published_archive(self, archive_bytes: bytes, identity: SkillIdentity) -> bytes:
        """Align SKILL.md with the published identity, preserving unrecognizable archive bytes."""
        ...


@dataclass(frozen=True, slots=True)
class WorkspaceSkill:
    """Published identity and the exact archive that supplied it."""

    source: WorkspaceSkillSource
    identity: SkillIdentity

    def as_config_item(self) -> dict[str, object]:
        """Project the selected version for an Agent config without exposing its storage key."""
        return {
            "id": self.source.skill_id,
            "name": self.identity.name,
            "file_id": self.source.tool_file_id,
            "description": self.identity.description,
            "size": self.source.archive_size,
            "hash": self.source.hash,
            "mime_type": "application/zip",
        }


class WorkspaceSkillUnavailableError(Exception):
    """The selected Agent configuration has no readable published archive for this name."""


def resolve_workspace_skills(
    sources: tuple[WorkspaceSkillSource, ...], *, load_archive: Callable[[str], bytes], codec: WorkspaceSkillCodec
) -> Iterator[tuple[WorkspaceSkill, bytes | None]]:
    """Yield each detached Skill and any bytes already read to recover its legacy identity.

    Modern manifests require no storage reads. For a legacy version, use the current
    identity only when its published metadata cannot be recovered. Keep bytes local
    to the current candidate so a lookup can stop at the first match.
    """
    for source in sources:
        identity = source.published
        payload = None
        if identity is None:
            try:
                payload = load_archive(source.archive.storage_key)
            except OSError:
                identity = source.current
            else:
                identity = codec.read_legacy_identity(payload) or source.current
        yield WorkspaceSkill(source, identity), payload


class WorkspaceSkillReader:
    """Read each selection once, releasing the query session before any archive I/O."""

    def __init__(
        self, *, store: WorkspaceSkillStore, load_archive: Callable[[str], bytes], codec: WorkspaceSkillCodec
    ) -> None:
        """Bind scoped version reads, archive storage and the shared Skill format for this reader."""
        self._store = store
        self._load_archive = load_archive
        self._codec = codec

    def _resolve(self, selection: WorkspaceSkillSelection) -> Iterator[tuple[WorkspaceSkill, bytes | None]]:
        """Select published versions in one read, then resolve legacy metadata on demand."""
        sources = self._store.read_workspace_skills(selection)
        return resolve_workspace_skills(sources, load_archive=self._load_archive, codec=self._codec)

    def list_skills(self, selection: WorkspaceSkillSelection) -> Iterator[WorkspaceSkill]:
        """Yield metadata in query order, resolving only the legacy archives reached by the caller."""
        for skill, _ in self._resolve(selection):
            yield skill

    def pull(self, selection: WorkspaceSkillSelection, *, name: str) -> tuple[WorkspaceSkill, bytes]:
        """Load only the selected archive and any preceding legacy metadata needed to find it.

        Raise ValueError for invalid names and WorkspaceSkillUnavailableError for a
        missing binding or unreadable payload. Never reselect the version by name.
        """
        normalized = validate_skill_name(name)
        match = next(
            ((skill, data) for skill, data in self._resolve(selection) if skill.identity.name == normalized), None
        )
        if match is None:
            raise WorkspaceSkillUnavailableError
        skill, payload = match
        if skill.source.published is not None:
            try:
                payload = self._load_archive(skill.source.archive.storage_key)
            except OSError as exc:
                raise WorkspaceSkillUnavailableError from exc
        if payload is None:
            # A legacy archive read failed. The fallback identity is only useful for listing.
            raise WorkspaceSkillUnavailableError
        return skill, self._codec.normalize_published_archive(payload, skill.identity)
