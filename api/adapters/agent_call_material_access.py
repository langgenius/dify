"""Read-only material admission from trusted Parent-run UploadFile grants."""

import re
from dataclasses import dataclass

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session, sessionmaker

from core.workflow.file_reference import build_file_reference
from graphon.file import File, FileTransferMethod, get_file_type_by_mime_type
from models.model import UploadFile
from repositories.agent_calls.files import record_id, selected_materials
from services.agent_calls.contracts import CallNotFoundError, DispatchInput, ParentScope, Target, TargetKind
from services.agent_calls.files import CallFileError
from services.agent_calls.native_execution import NativeChildUnavailableError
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


class RuntimeCallMaterialAccess:
    """Validate file metadata against the selected target and exact Parent run grant.

    A selected reference is an address. Read grants and External egress policy
    are separate authorization gates.
    """

    def __init__(self, *, session_factory: sessionmaker[Session]) -> None:
        """Use bounded, read-only database sessions for stored file metadata."""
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
        inherited_modes = target.kind == TargetKind.TEMPORARY and input_modes is None
        if not inherited_modes and (not input_modes or any(not isinstance(mode, str) for mode in input_modes)):
            return "material_media_unavailable"
        modes = frozenset(normalize_media_type(mode) for mode in input_modes) if input_modes is not None else None
        try:
            with self._sessions() as session:
                resources = selected_materials(session, scope, material_ids, grants=granted_upload_ids)
                materials = [
                    _UploadMaterial(row.name, row.extension, row.size, row.mime_type)
                    if isinstance(row, UploadFile)
                    else _UploadMaterial(
                        row.name, row.name.rsplit(".", 1)[-1] if "." in row.name else "", row.size, row.mimetype
                    )
                    for row in resources
                ]
        except CallFileError as error:
            reason = str(error)
            return "material_not_available" if reason == "file_deleted" else reason
        except CallNotFoundError:
            return "material_scope_unavailable"
        except SQLAlchemyError:
            return "material_check_unavailable"
        return next((reason for item in materials if (reason := self._check_metadata(item, modes, target.kind))), None)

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


def material_files(session: Session, attempt: DispatchInput) -> tuple[File, ...]:
    """Convert reauthorized original references to ordinary Dify file inputs."""
    try:
        selected = selected_materials(session, attempt.scope, attempt.material_ids)
    except (CallFileError, CallNotFoundError) as exc:
        raise NativeChildUnavailableError("material_handoff_unavailable") from exc
    return tuple(
        File(
            file_type=get_file_type_by_mime_type(file.mime_type or "application/octet-stream"),
            transfer_method=FileTransferMethod.LOCAL_FILE,
            reference=build_file_reference(record_id=file.id),
            filename=file.name,
            extension=file.extension,
            mime_type=file.mime_type,
            size=file.size,
        )
        if isinstance(file, UploadFile)
        else File(
            file_type=get_file_type_by_mime_type(file.mimetype),
            transfer_method=FileTransferMethod.TOOL_FILE,
            reference=build_file_reference(record_id=file.id),
            filename=file.name,
            extension=file.name.rsplit(".", 1)[-1] if "." in file.name else "",
            mime_type=file.mimetype,
            size=file.size,
        )
        for file in selected
    )


def material_grants(files: tuple[File, ...], method: FileTransferMethod) -> frozenset[str]:
    """Expose exactly the already-resolved files under the selected file kind."""
    return frozenset(
        record_id(file.reference) for file in files if file.transfer_method == method and file.reference is not None
    )
