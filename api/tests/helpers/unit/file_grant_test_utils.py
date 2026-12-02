import time
from collections.abc import Sequence

import jwt

from configs import dify_config
from services.entities.file_grant_entities import FileGrantScope
from services.file_grant_gateways import (
    FILE_GRANT_AUDIENCE,
    GATEWAY_UPLOAD_GRANT_AUDIENCE,
    FileGrantTokenGateway,
)


def token_gateway() -> FileGrantTokenGateway:
    return FileGrantTokenGateway(
        secret_key=dify_config.SECRET_KEY,
        external_files_url=dify_config.FILES_URL,
        internal_files_url=dify_config.INTERNAL_FILES_URL or dify_config.FILES_URL,
        content_token_ttl_seconds=dify_config.FILES_ACCESS_TIMEOUT,
        now=lambda: int(time.time()),
    )


def issue_file_grant(
    *,
    subject: str,
    tenant_id: str,
    app_id: str,
    scopes: Sequence[FileGrantScope],
    ttl_seconds: int,
    is_anonymous: bool = False,
) -> tuple[str, int]:
    expires_at = int(time.time()) + ttl_seconds
    token = jwt.encode(
        {
            "aud": FILE_GRANT_AUDIENCE,
            "tenant_id": tenant_id,
            "app_id": app_id,
            "subject": subject,
            "is_anonymous": is_anonymous,
            "scopes": [str(scope) for scope in scopes],
            "exp": expires_at,
        },
        dify_config.SECRET_KEY,
        algorithm="HS256",
    )
    return token, expires_at


def issue_gateway_upload_grant(
    *,
    tenant_id: str,
    app_id: str,
    environment_id: str,
    ttl_seconds: int = 60,
    scopes: Sequence[FileGrantScope] = (FileGrantScope.UPLOAD,),
) -> tuple[str, int]:
    expires_at = int(time.time()) + ttl_seconds
    token = jwt.encode(
        {
            "aud": GATEWAY_UPLOAD_GRANT_AUDIENCE,
            "tenant_id": tenant_id,
            "app_id": app_id,
            "environment_id": environment_id,
            "scopes": [str(scope) for scope in scopes],
            "exp": expires_at,
        },
        dify_config.SECRET_KEY,
        algorithm="HS256",
    )
    return token, expires_at
