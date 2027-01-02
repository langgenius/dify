"""AppRole-authenticated KMS client for minting short-lived ES256 RunTokens."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

import httpx

from .jwks import APP_RUNTIME_AUDIENCE, RUN_EXECUTE_SCOPE

_RENEW_BEFORE_SECONDS = 600.0  # Renew 10 minutes before 1h KMS_ACCESS_TOKEN expiry


class KMSClientError(RuntimeError):
    """Raised when Dify KMS authentication or JWT signing fails."""


class KMSClient:
    """Thread-safe KMS client using AppRole login to mint run-scoped ES256 JWTs."""

    def __init__(
        self,
        endpoint: str,
        *,
        role_id: str | None = None,
        secret_id: str | None = None,
        approle_file: str | None = None,
        k8s_token_file: str | None = None,
        tls_ca: str | None = None,
        default_ttl_seconds: int = 900,
        timeout: float = 5.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        cleaned = endpoint.strip().rstrip("/")
        if not cleaned:
            raise ValueError("KMS endpoint is required")
        self._endpoint = cleaned
        self._role_id = (role_id or "").strip()
        self._secret_id = (secret_id or "").strip()
        self._approle_file = (approle_file or "").strip()
        self._k8s_token_file = (k8s_token_file or "").strip()
        self._default_ttl = default_ttl_seconds
        self._http = http_client or httpx.Client(
            timeout=timeout,
            verify=tls_ca if tls_ca else True,
        )
        self._owns_http = http_client is None
        self._lock = threading.Lock()
        self._access_token: str = ""
        self._token_expires_at: float = 0.0

    def close(self) -> None:
        if self._owns_http:
            self._http.close()

    def _load_approle_credentials(self) -> tuple[str, str]:
        if self._approle_file:
            path = Path(self._approle_file)
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError) as exc:
                raise KMSClientError(f"Failed to read KMS AppRole file: {exc}") from exc
            role_id = str(raw.get("role_id", "")).strip()
            secret_id = str(raw.get("secret_id", "")).strip()
            if role_id and secret_id:
                return role_id, secret_id
            raise KMSClientError("KMS AppRole file is missing role_id or secret_id")
        if self._role_id and self._secret_id:
            return self._role_id, self._secret_id
        raise KMSClientError("KMS AppRole credentials are not configured")

    def _login_session(self) -> tuple[str, float]:
        if self._k8s_token_file:
            path = Path(self._k8s_token_file)
            try:
                sa_jwt = path.read_text(encoding="utf-8").strip()
            except OSError as exc:
                raise KMSClientError(f"Failed to read K8s Projected SA Token file: {exc}") from exc
            if not sa_jwt:
                raise KMSClientError("K8s Projected SA Token file is empty")
            try:
                resp = self._http.post(
                    f"{self._endpoint}/v1/auth/k8s/login",
                    json={"jwt": sa_jwt},
                )
            except httpx.HTTPError as exc:
                raise KMSClientError(f"KMS K8s login request failed: {exc}") from exc
            if resp.status_code != 200:
                raise KMSClientError(f"KMS K8s login failed with status {resp.status_code}")
            data = resp.json()
            token = str(data.get("access_token", "")).strip()
            expires_in = float(data.get("expires_in", 3600))
            if not token:
                raise KMSClientError("KMS K8s login returned empty access_token")
            return token, expires_in

        role_id, secret_id = self._load_approle_credentials()
        try:
            resp = self._http.post(
                f"{self._endpoint}/v1/auth/approle/login",
                json={"role_id": role_id, "secret_id": secret_id},
            )
        except httpx.HTTPError as exc:
            raise KMSClientError(f"KMS AppRole login request failed: {exc}") from exc
        if resp.status_code != 200:
            raise KMSClientError(f"KMS AppRole login failed with status {resp.status_code}")
        data = resp.json()
        token = str(data.get("access_token", "")).strip()
        expires_in = float(data.get("expires_in", 3600))
        if not token:
            raise KMSClientError("KMS AppRole login returned empty access_token")
        return token, expires_in

    def _ensure_session_token(self, *, force_refresh: bool = False) -> str:
        now = time.monotonic()
        with self._lock:
            if not force_refresh and self._access_token and now < self._token_expires_at - _RENEW_BEFORE_SECONDS:
                return self._access_token
            token, expires_in = self._login_session()
            self._access_token = token
            self._token_expires_at = time.monotonic() + max(expires_in, 60.0)
            return self._access_token

    def sign_run_token(
        self,
        *,
        run_id: str,
        tenant_id: str,
        environment_id: str,
        app_id: str,
        revision_id: str,
        generation: int,
        user_id: str,
        ttl_seconds: int | None = None,
    ) -> str:
        """Mint a short-lived ES256 RunToken bound to the exact run identity."""
        payload = {
            "aud": APP_RUNTIME_AUDIENCE,
            "sub": f"run:{run_id}",
            "scope": RUN_EXECUTE_SCOPE,
            "ttl_seconds": ttl_seconds if ttl_seconds is not None else self._default_ttl,
            "claims": {
                "run_id": run_id,
                "tenant_id": tenant_id,
                "environment_id": environment_id or "default",
                "app_id": app_id,
                "revision_id": revision_id,
                "generation": int(generation),
                "user_id": user_id,
            },
        }

        for attempt in range(2):
            access_token = self._ensure_session_token(force_refresh=attempt > 0)
            try:
                resp = self._http.post(
                    f"{self._endpoint}/v1/jwt/sign",
                    headers={"Authorization": f"Bearer {access_token}"},
                    json=payload,
                )
            except httpx.HTTPError as exc:
                raise KMSClientError(f"KMS sign_run_token request failed: {exc}") from exc
            if resp.status_code == 401 and attempt == 0:
                continue
            if resp.status_code != 200:
                raise KMSClientError(f"KMS sign_run_token failed with status {resp.status_code}")
            token = str(resp.json().get("token", "")).strip()
            if not token:
                raise KMSClientError("KMS sign_run_token returned empty token")
            return token
        raise KMSClientError("KMS sign_run_token failed after session refresh")


_client_lock = threading.Lock()
_cached_key: tuple[str, str, str, str, str, str, int] | None = None
_cached_client: KMSClient | None = None


def get_kms_client() -> KMSClient | None:
    """Return a shared KMSClient when KMS_ENDPOINT is configured, else None."""
    global _cached_key, _cached_client
    from configs import dify_config

    endpoint = (dify_config.KMS_ENDPOINT or "").strip()
    if not endpoint:
        return None
    key = (
        endpoint,
        (dify_config.KMS_ROLE_ID or "").strip(),
        (dify_config.KMS_SECRET_ID or "").strip(),
        (dify_config.KMS_APPROLE_FILE or "").strip(),
        (dify_config.KMS_K8S_TOKEN_FILE or "").strip(),
        (dify_config.KMS_TLS_CA or "").strip(),
        int(dify_config.KMS_RUN_TOKEN_TTL_SECONDS),
    )
    with _client_lock:
        if _cached_client is not None and _cached_key == key:
            return _cached_client
        if _cached_client is not None:
            _cached_client.close()
        _cached_client = KMSClient(
            endpoint,
            role_id=key[1] or None,
            secret_id=key[2] or None,
            approle_file=key[3] or None,
            k8s_token_file=key[4] or None,
            tls_ca=key[5] or None,
            default_ttl_seconds=key[6],
        )
        _cached_key = key
        return _cached_client
