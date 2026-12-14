import hmac

from fastapi import Depends, Header, HTTPException


def create_bearer_token_dependency(expected_token: str | None):
    """Return a FastAPI dependency that enforces Bearer token authentication.

    Authentication fails closed: when ``expected_token`` is ``None`` or blank,
    all protected requests are rejected with HTTP 503.
    """
    normalized_token = expected_token.strip() if expected_token is not None else ""

    async def require_bearer_token(
        authorization: str | None = Header(default=None, alias="Authorization"),
    ) -> None:
        if not normalized_token:
            raise HTTPException(
                status_code=503,
                detail="control-plane authentication is not configured",
            )
        if authorization is None:
            raise HTTPException(
                status_code=401,
                detail="missing authorization header",
                headers={"WWW-Authenticate": "Bearer"},
            )
        scheme, _, token = authorization.partition(" ")
        token = token.strip()
        if scheme.lower() != "bearer" or not token:
            raise HTTPException(
                status_code=401,
                detail="invalid authorization scheme",
                headers={"WWW-Authenticate": "Bearer"},
            )
        if not hmac.compare_digest(token.encode(), normalized_token.encode()):
            raise HTTPException(
                status_code=401,
                detail="invalid bearer token",
                headers={"WWW-Authenticate": "Bearer"},
            )

    return Depends(require_bearer_token)


__all__ = ["create_bearer_token_dependency"]
