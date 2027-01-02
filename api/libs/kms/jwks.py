"""JWKS-backed ES256 RunToken verifier with TTL caching and singleflight unknown-kid refresh."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx
import jwt
from jwt import InvalidTokenError, PyJWK, PyJWKSet

APP_RUNTIME_AUDIENCE = "app-runtime"
RUN_EXECUTE_SCOPE = "run:execute"
_MIN_UNKNOWN_KID_REFRESH_INTERVAL_S = 2.0


class RunTokenVerificationError(ValueError):
    """Raised when a RunToken is missing, malformed, expired, or fails signature/claim verification."""


@dataclass(frozen=True, slots=True)
class RunTokenClaims:
    run_id: str
    tenant_id: str
    environment_id: str
    app_id: str
    revision_id: str
    generation: int
    user_id: str
    kid: str
    jti: str
    exp: int


class JWKSRunTokenVerifier:
    """Verifies KMS-issued ES256 RunTokens against /.well-known/jwks.json."""

    def __init__(
        self,
        jwks_url: str,
        *,
        issuer: str = "dify-kms",
        audience: str = APP_RUNTIME_AUDIENCE,
        expected_scope: str = RUN_EXECUTE_SCOPE,
        cache_ttl_seconds: float = 60.0,
        tls_ca: str | None = None,
        timeout: float = 5.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        cleaned = jwks_url.strip()
        if not cleaned:
            raise ValueError("jwks_url is required")
        self._jwks_url = cleaned
        self._issuer = issuer
        self._audience = audience
        self._expected_scope = expected_scope
        self._cache_ttl = max(float(cache_ttl_seconds), 1.0)
        self._http = http_client or httpx.Client(
            timeout=timeout,
            verify=tls_ca if tls_ca else True,
        )
        self._owns_http = http_client is None
        self._lock = threading.Lock()
        self._refresh_lock = threading.Lock()
        self._keys_by_kid: dict[str, PyJWK] = {}
        self._fetched_at: float = 0.0

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def _fetch_jwks(self) -> dict[str, PyJWK]:
        try:
            resp = self._http.get(self._jwks_url)
        except httpx.HTTPError as exc:
            raise RunTokenVerificationError(f"Failed to fetch JWKS: {exc}") from exc
        if resp.status_code != 200:
            raise RunTokenVerificationError(f"JWKS endpoint returned status {resp.status_code}")
        try:
            jwk_set = PyJWKSet.from_dict(resp.json())
        except Exception as exc:
            raise RunTokenVerificationError(f"Invalid JWKS payload: {exc}") from exc
        by_kid: dict[str, PyJWK] = {}
        for jwk in jwk_set.keys:
            if jwk.key_id:
                by_kid[jwk.key_id] = jwk
        return by_kid

    def _get_signing_key(self, kid: str) -> PyJWK:
        now = time.monotonic()
        with self._lock:
            cache_fresh = bool(self._keys_by_kid) and (now - self._fetched_at) < self._cache_ttl
            if cache_fresh and kid in self._keys_by_kid:
                return self._keys_by_kid[kid]

        # Singleflight refresh: only one thread fetches JWKS on cache miss or unknown kid.
        with self._refresh_lock:
            now = time.monotonic()
            with self._lock:
                cache_fresh = bool(self._keys_by_kid) and (now - self._fetched_at) < self._cache_ttl
                if cache_fresh and kid in self._keys_by_kid:
                    return self._keys_by_kid[kid]
                # Rate-limit unknown-kid refreshes to prevent JWKS hammering on forged kids.
                recently_fetched = bool(self._keys_by_kid) and (now - self._fetched_at) < _MIN_UNKNOWN_KID_REFRESH_INTERVAL_S
            if recently_fetched:
                raise RunTokenVerificationError("Unknown signing key id")
            by_kid = self._fetch_jwks()
            with self._lock:
                self._keys_by_kid = by_kid
                self._fetched_at = time.monotonic()
                key = self._keys_by_kid.get(kid)
            if key is None:
                raise RunTokenVerificationError("Unknown signing key id")
            return key

    def verify_run_token(self, token: str) -> RunTokenClaims:
        if not token or not token.isascii() or " " in token:
            raise RunTokenVerificationError("Malformed run token")
        try:
            header = jwt.get_unverified_header(token)
        except InvalidTokenError as exc:
            raise RunTokenVerificationError("Invalid JWT header") from exc
        if header.get("alg") != "ES256":
            raise RunTokenVerificationError("Unsupported JWT algorithm")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise RunTokenVerificationError("Missing JWT kid header")

        signing_key = self._get_signing_key(kid)
        try:
            payload: dict[str, Any] = jwt.decode(
                token,
                signing_key.key,
                algorithms=["ES256"],
                issuer=self._issuer,
                audience=self._audience,
                options={
                    "require": ["iss", "sub", "aud", "exp", "nbf", "iat", "jti"],
                },
            )
        except InvalidTokenError as exc:
            raise RunTokenVerificationError(f"JWT verification failed: {exc}") from exc

        if payload.get("scope") != self._expected_scope:
            raise RunTokenVerificationError("Invalid token scope")

        run_id = _require_str(payload, "run_id")
        if payload.get("sub") != f"run:{run_id}":
            raise RunTokenVerificationError("JWT subject does not match run_id")
        tenant_id = _require_str(payload, "tenant_id")
        environment_id = _require_str(payload, "environment_id")
        app_id = _require_str(payload, "app_id")
        revision_id = _require_str(payload, "revision_id")
        user_id = _require_str(payload, "user_id")
        generation = payload.get("generation")
        if isinstance(generation, bool) or not isinstance(generation, int) or generation < 0:
            raise RunTokenVerificationError("Invalid generation claim")

        return RunTokenClaims(
            run_id=run_id,
            tenant_id=tenant_id,
            environment_id=environment_id,
            app_id=app_id,
            revision_id=revision_id,
            generation=generation,
            user_id=user_id,
            kid=kid,
            jti=str(payload["jti"]),
            exp=int(payload["exp"]),
        )


def _require_str(payload: dict[str, Any], field: str) -> str:
    value = payload.get(field)
    if not isinstance(value, str) or not value:
        raise RunTokenVerificationError(f"Missing or invalid {field} claim")
    return value


_verifier_lock = threading.Lock()
_cached_verifier_key: tuple[str, str, float, str] | None = None
_cached_verifier: JWKSRunTokenVerifier | None = None


def get_run_token_verifier() -> JWKSRunTokenVerifier | None:
    """Return a shared JWKSRunTokenVerifier when KMS_ENDPOINT is configured, else None."""
    global _cached_verifier_key, _cached_verifier
    from configs import dify_config

    endpoint = (dify_config.KMS_ENDPOINT or "").strip().rstrip("/")
    if not endpoint:
        return None
    jwks_url = f"{endpoint}/.well-known/jwks.json"
    key = (
        jwks_url,
        dify_config.KMS_ISSUER,
        float(dify_config.KMS_JWKS_CACHE_TTL_SECONDS),
        (dify_config.KMS_TLS_CA or "").strip(),
    )
    with _verifier_lock:
        if _cached_verifier is not None and _cached_verifier_key == key:
            return _cached_verifier
        if _cached_verifier is not None:
            _cached_verifier.close()
        _cached_verifier = JWKSRunTokenVerifier(
            key[0],
            issuer=key[1],
            cache_ttl_seconds=key[2],
            tls_ca=key[3] or None,
        )
        _cached_verifier_key = key
        return _cached_verifier
