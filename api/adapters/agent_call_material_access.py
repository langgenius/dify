"""Read-only material admission from trusted Parent-run UploadFile grants."""

import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from models.model import UploadFile
from services.agent_calls.contracts import ParentScope, Target, TargetKind
from services.errors.file import BlockedFileExtensionError, FileTooLargeError
from services.external_agents.file_profile import normalize_media_type
from services.file_upload_policy import configured_file_upload_policy

_MIME_TYPE_PATTERN = re.compile(r"[a-z0-9!#$%&'+.^_`|~-]+/[a-z0-9!#$%&'+.^_`|~-]+")


@dataclass(frozen=True, slots=True)
class _UploadMaterial:
    name: str
    extension: str
    size: int
    mime_type: str | None


def _upload_id(value: str) -> str | None:
    """Accept a file-record UUID only, never a URL, path or an inferred ToolFile identity."""
    try:
        return str(UUID(value))
    except (ValueError, AttributeError, TypeError):
        return None


class RuntimeCallMaterialAccess:
    """Check existing uploads without granting, copying, signing URLs or sending bytes.

    The trusted Parent config provider must derive ``granted_upload_ids`` from
    already-authorized inputs for this actual execution and refresh them at each
    policy gate. User ownership or a selected ID alone is not a run grant.
    Explicit grants retain existing shared/default-file authorization semantics;
    a different file creator does not invalidate a current trusted grant.
    ToolFile, workspace paths and External recipient approvals are not inferred.
    """

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        """Use bounded, read-only database sessions for current UploadFile metadata."""
        self._sessions = session_factory

    def check_materials(
        self,
        scope: ParentScope,
        target: Target,
        material_ids: tuple[str, ...],
        *,
        granted_upload_ids: frozenset[str],
        input_modes: tuple[str, ...] | None,
    ) -> str | None:
        """Validate an explicit run-granted upload set using current tenant metadata and limits.

        Empty input performs no I/O. Nonempty External input is refused until a
        trusted recipient-specific egress policy exists. Native/temporary files
        must have current run grants, exist in this tenant, fit deployment size
        and extension policy, and match the exact resolved target's file modes.
        Native octet-stream denotes a generic declared file slot; plain task
        text alone grants no file slot. Temporary targets with no separate Card
        inherit the trusted Parent's granted inputs and platform media limits.
        Failures return safe reason codes without minting or mutating anything.
        """
        if not material_ids:
            return None
        if target.kind == TargetKind.EXTERNAL:
            return "external_material_policy_unavailable"
        if target.kind not in {TargetKind.DIFY, TargetKind.TEMPORARY}:
            return "material_target_unsupported"
        selected = tuple(dict.fromkeys(_upload_id(value) for value in material_ids))
        if None in selected:
            return "invalid_material_reference"
        identifiers = tuple(value for value in selected if value is not None)
        grants = {_upload_id(value) for value in granted_upload_ids}
        if not set(identifiers).issubset(grants):
            return "material_scope_unavailable"
        inherited_modes = target.kind == TargetKind.TEMPORARY and input_modes is None
        if not inherited_modes and (not input_modes or any(not isinstance(mode, str) for mode in input_modes)):
            return "material_media_unavailable"
        modes = frozenset(normalize_media_type(mode) for mode in input_modes) if input_modes is not None else None
        try:
            with self._sessions() as session:
                rows = session.execute(
                    select(
                        UploadFile.id, UploadFile.name, UploadFile.extension, UploadFile.size, UploadFile.mime_type
                    ).where(UploadFile.tenant_id == scope.tenant_id, UploadFile.id.in_(identifiers))
                ).all()
                materials = {row.id: _UploadMaterial(row.name, row.extension, row.size, row.mime_type) for row in rows}
        except SQLAlchemyError:
            return "material_check_unavailable"
        if len(materials) != len(identifiers):
            return "material_not_available"
        return next(
            (
                reason
                for identifier in identifiers
                if (reason := self._check_metadata(materials[identifier], modes, target.kind))
            ),
            None,
        )

    @staticmethod
    def _check_metadata(material: _UploadMaterial, modes: frozenset[str] | None, target_kind: TargetKind) -> str | None:
        """Check trusted stored metadata without reading bytes or accepting caller MIME hints."""
        if material.size < 0 or not material.mime_type:
            return "material_metadata_unavailable"
        media_type = normalize_media_type(material.mime_type)
        if _MIME_TYPE_PATTERN.fullmatch(media_type) is None:
            return "material_metadata_unavailable"
        generic_file_slot = target_kind == TargetKind.DIFY and modes is not None and "application/octet-stream" in modes
        if target_kind == TargetKind.DIFY and modes == {"text/plain"}:
            return "material_media_not_supported"
        if (
            modes is not None
            and not generic_file_slot
            and media_type not in modes
            and f"{media_type.split('/')[0]}/*" not in modes
            and "*/*" not in modes
        ):
            return "material_media_not_supported"
        policy = configured_file_upload_policy()
        if material.extension.lower() in policy.blocked_extensions:
            return "material_type_not_supported"
        media_limit = (
            (
                policy.image_size_limit_mib
                if media_type.startswith("image/")
                else policy.audio_size_limit_mib
                if media_type.startswith("audio/")
                else policy.video_size_limit_mib
                if media_type.startswith("video/")
                else policy.file_size_limit_mib
            )
            * 1024
            * 1024
        )
        if material.size > min(media_limit, policy.size_limit(extension=material.extension.lower())):
            return "material_size_exceeded"
        try:
            policy.prepare_upload(
                filename=material.name,
                size=material.size,
                allowed_extensions=None,
                default_file_size_limit=None,
            )
        except FileTooLargeError:
            return "material_size_exceeded"
        except BlockedFileExtensionError:
            return "material_type_not_supported"
        except ValueError:
            return "material_metadata_unavailable"
        return None
