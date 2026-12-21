"""Only the trusted KnowledgeFS process can receive an encrypted tenant connection.

The Dify tenant binding is authoritative. Reads cannot allocate and a vector
batch is admitted before allocation regardless of the caller's cache state.
"""

import base64
import hmac
import json
import re
import secrets
import time
from typing import Self
from urllib.parse import urlsplit

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from pydantic import BaseModel, ConfigDict, Field, model_validator

from configs import dify_config
from extensions.ext_redis import redis_client
from services.knowledge.embedding.tidb import TidbBindingUnavailableError
from services.knowledge.embedding.vector import resolve_tidb_auth_binding
from services.knowledge_fs.text_store_tidb import resolve_tidb_sql_endpoint as _sql_endpoint
from services.vector_space_admission_service import VectorSpaceAdmissionService

_CLOCK_SKEW = 60


class InvalidBindingSignatureError(Exception):
    """Reject stale, unsigned or replayed requests without performing any cluster operations."""


class TidbVectorAdmission(BaseModel):
    """A deterministic batch fingerprint keeps existing quota reservations idempotent."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    batch_id: str = Field(pattern=r"^[a-f0-9]{64}$")
    point_count: int = Field(ge=1, le=64)
    dimension: int = Field(ge=1, le=16384)


class TidbBindingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    tenant_id: str = Field(pattern=r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
    allow_create: bool
    issued_at: int
    nonce: str = Field(pattern=r"^[0-9a-f]{32}$")
    admission: TidbVectorAdmission | None = None
    admission_only: bool = False

    @model_validator(mode="after")
    def validate_operation(self) -> Self:
        """Only vector writes can request admission. A cache hit must still describe the batch."""
        if self.admission is not None and not self.allow_create:
            raise ValueError("Only writes can request admission")
        if self.admission_only and self.admission is None:
            raise ValueError("Admission requires a batch")
        return self


def binding_key() -> bytes | None:
    """Return the dedicated key only for an explicitly configured TiDB endpoint."""
    secret = dify_config.KNOWLEDGE_TIDB_BINDING_KEY
    if dify_config.VECTOR_STORE != "tidb_on_qdrant" or not secret:
        return None
    value = secret.get_secret_value()
    return bytes.fromhex(value) if re.fullmatch(r"[0-9a-fA-F]{64}", value) else None


def authenticate_lookup(key: bytes, raw: bytes, signature: str) -> TidbBindingRequest:
    """Authenticate the exact bytes before parsing and consume each fresh nonce once across processes."""
    expected = hmac.digest(key, b"kfs-tidb-request-v1\n" + raw, "sha256").hex()
    if not signature.isascii() or not hmac.compare_digest(expected, signature):
        raise InvalidBindingSignatureError
    payload = TidbBindingRequest.model_validate_json(raw)
    if abs(int(time.time()) - payload.issued_at) > _CLOCK_SKEW:
        raise InvalidBindingSignatureError
    # A timestamp at the upper limit remains admissible for two skew windows.
    if not redis_client.set(f"knowledge_fs:tidb_nonce:v1:{payload.nonce}", "1", ex=2 * _CLOCK_SKEW + 1, nx=True):
        raise InvalidBindingSignatureError
    return payload


def _gateway(endpoint: str) -> str:
    """Only emit an HTTPS gateway origin, preserving the old Qdrant SDK's implicit port."""
    parts = urlsplit(endpoint)
    if (
        parts.scheme != "https"
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or parts.path not in ("", "/")
        or parts.port == 0
        or "\\" in endpoint
        or any(ch.isspace() for ch in endpoint)
    ):
        raise TidbBindingUnavailableError
    return f"https://{parts.hostname}:{parts.port or 6333}"


def _resolve(payload: TidbBindingRequest) -> dict[str, object]:
    """Resolve only this tenant's own binding after quota admission, with no cluster I/O for cached writes."""
    if batch := payload.admission:
        VectorSpaceAdmissionService().ensure_external_points_can_be_indexed(
            tenant_id=payload.tenant_id,
            batch_id=batch.batch_id,
            point_count=batch.point_count,
            dimension=batch.dimension,
        )
        if payload.admission_only:
            return {"tenantId": payload.tenant_id, "admitted": True}

    binding = resolve_tidb_auth_binding(payload.tenant_id, allow_create=payload.allow_create)
    if binding.tenant_id != payload.tenant_id or not binding.cluster_id:
        raise TidbBindingUnavailableError
    url = _gateway(binding.qdrant_endpoint or dify_config.TIDB_ON_QDRANT_URL or "")
    try:
        host, port = _sql_endpoint(binding.cluster_id)
    except Exception:
        # Existing vector access does not require the TiDB Cloud SQL metadata API.
        # Explicitly absent SQL coordinates must never fall back to a local server.
        host, port = "", 0
    return {
        "tenantId": payload.tenant_id,
        "clusterId": binding.cluster_id,
        "qdrantUrl": url,
        "account": binding.account,
        "password": binding.password,
        "sqlHost": host,
        "sqlPort": port,
    }


def sealed_lookup(key: bytes, payload: TidbBindingRequest) -> str:
    """Bind a successful response to the signed tenant and request nonce. Never return unsealed credentials."""
    aad = f"kfs-tidb-response-v1\n{payload.tenant_id}\n{payload.nonce}".encode()
    iv = secrets.token_bytes(12)
    plaintext = json.dumps(_resolve(payload), separators=(",", ":")).encode()
    response_key = hmac.digest(key, b"kfs-tidb-response-key-v1", "sha256")
    return base64.b64encode(iv + AESGCM(response_key).encrypt(iv, plaintext, aad)).decode("ascii")
