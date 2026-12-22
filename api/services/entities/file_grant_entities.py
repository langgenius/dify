from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class FileKind(StrEnum):
    UPLOAD = "upload"
    TOOL = "tool"


class FileGrantScope(StrEnum):
    UPLOAD = "upload"
    RESOLVE = "resolve"
    PRODUCE = "produce"


class FileGrantClaims(BaseModel):
    tenant_id: str = Field(min_length=1)
    app_id: str = Field(min_length=1)
    subject: str = Field(min_length=1)
    is_anonymous: bool = False
    scopes: list[FileGrantScope]
    exp: int


class GatewayUploadGrantClaims(BaseModel):
    tenant_id: str = Field(min_length=1)
    app_id: str = Field(min_length=1)
    environment_id: str = Field(min_length=1)
    scopes: list[FileGrantScope]
    exp: int


class FileContentClaims(BaseModel):
    kind: FileKind
    file_id: str
    tenant_id: str = Field(min_length=1)
    app_id: str = Field(min_length=1)
    end_user_id: str = Field(min_length=1)
    exp: int


@dataclass(frozen=True, slots=True)
class FileGrantContext:
    tenant_id: str
    app_id: str
    end_user_id: str


@dataclass(frozen=True, slots=True)
class FileRef:
    id: str
    kind: FileKind


@dataclass(frozen=True, slots=True)
class ResolvedFile:
    id: str
    kind: FileKind
    name: str
    size: int
    extension: str
    mime_type: str | None


@dataclass(frozen=True, slots=True)
class ResolvedFileAccess:
    file: ResolvedFile
    external_url: str
    internal_url: str


@dataclass(frozen=True, slots=True)
class FileContentRecord:
    name: str
    size: int
    mime_type: str | None
    storage_key: str
    extension: str = ""


@dataclass(frozen=True, slots=True)
class FileContent:
    name: str
    size: int
    mime_type: str | None
    stream: Iterable[bytes]
    extension: str = ""


@dataclass(frozen=True, slots=True)
class StoredUpload:
    id: str
    name: str
    size: int
    extension: str | None
    mime_type: str | None
    created_by: str | None
    created_at: datetime | None
    tenant_id: str | None
    source_url: str


@dataclass(frozen=True, slots=True)
class StoredProducedFile:
    id: str
    name: str
    size: int
    mime_type: str | None


@dataclass(frozen=True, slots=True)
class RemoteFile:
    filename: str
    mimetype: str
    content: bytes


@dataclass(frozen=True, slots=True)
class FileGrantOwnerRequest:
    tenant_id: str
    app_id: str
    subject: str
    is_anonymous: bool = False


@dataclass(frozen=True, slots=True)
class FileGrantOwnerResult:
    end_user_id: str
