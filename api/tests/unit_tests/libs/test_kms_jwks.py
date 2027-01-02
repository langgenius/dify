"""Unit and live Go dify-kms interop tests for KMSClient, JWKSRunTokenVerifier, and RuntimeHost enforce mode."""

from __future__ import annotations

import json
import os
import shutil
import socket
import subprocess
import time
from pathlib import Path
from unittest.mock import MagicMock
from uuid import uuid4

import grpc
import httpx
import pytest
from dify_app_proto.runtime.v1 import runtime_pb2 as rt

from controllers.app_runtime import RuntimeHost
from libs.kms import (
    JWKSRunTokenVerifier,
    KMSClient,
    RunTokenVerificationError,
)
from services.app_runtime import RuntimePolicy


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_healthz(url: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            resp = httpx.get(f"{url}/healthz", timeout=1.0)
            if resp.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        time.sleep(0.05)
    raise TimeoutError(f"dify-kms did not become healthy at {url}")


def _fake_context(metadata: tuple[tuple[str, str], ...]) -> MagicMock:
    ctx = MagicMock(spec=grpc.ServicerContext)
    ctx.invocation_metadata.return_value = metadata
    ctx.abort.side_effect = lambda code, detail: (_ for _ in ()).throw(
        RuntimeError(f"{code.name}:{detail}")
    )
    return ctx


def _minimal_host(*, verifier: JWKSRunTokenVerifier | None, auth_mode: str | None) -> RuntimeHost:
    return RuntimeHost(
        "test-inner-key",
        MagicMock(),
        MagicMock(),
        4,
        None,
        None,
        False,
        runs=MagicMock(),
        publications=MagicMock(),
        files=MagicMock(),
        drafts=MagicMock(),
        messages=MagicMock(),
        variables=MagicMock(),
        policy=RuntimePolicy(),
        nodes=MagicMock(),
        pauses=MagicMock(),
        run_token_verifier=verifier,
        auth_mode=auth_mode,  # type: ignore[arg-type]
    )


def test_runtime_host_enforce_requires_verifier() -> None:
    with pytest.raises(ValueError, match="run_token_verifier is required"):
        _minimal_host(verifier=None, auth_mode="enforce")


def test_kms_client_k8s_projected_sa_token_login(tmp_path: Path) -> None:
    token_file = tmp_path / "token"
    token_file.write_text("projected-sa-jwt-v1", encoding="utf-8")
    seen_calls: list[tuple[str, dict[str, object]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        seen_calls.append((request.url.path, body))
        if request.url.path == "/v1/auth/k8s/login":
            assert body == {"jwt": "projected-sa-jwt-v1"}
            return httpx.Response(200, json={"access_token": "kms-sess-1", "expires_in": 3600, "role": "dify-api"})
        if request.url.path == "/v1/jwt/sign":
            assert request.headers["Authorization"] == "Bearer kms-sess-1"
            return httpx.Response(200, json={"token": "signed.es256.jwt", "kid": "es256-1", "expires_at": 9999999999})
        return httpx.Response(404)

    http_client = httpx.Client(transport=httpx.MockTransport(handler))
    client = KMSClient("http://dify-kms-svc:8443", k8s_token_file=str(token_file), http_client=http_client)
    jwt_token = client.sign_run_token(
        run_id="run-1",
        tenant_id="tenant-1",
        environment_id="default",
        app_id="app-1",
        revision_id="rev-1",
        generation=1,
        user_id="user-1",
    )
    assert jwt_token == "signed.es256.jwt"
    assert [path for path, _ in seen_calls] == ["/v1/auth/k8s/login", "/v1/jwt/sign"]


@pytest.mark.skipif(shutil.which("go") is None, reason="Go toolchain required for live dify-kms interop test")
def test_live_go_kms_approle_sign_verify_rotation_and_runtime_host_enforce(tmp_path: Path) -> None:
    kms_dir = Path(__file__).resolve().parents[4] / "dify-kms"
    kms_bin = tmp_path / "dify-kms"
    init_bin = tmp_path / "kms-init"
    subprocess.run(["go", "build", "-o", str(kms_bin), "./cmd/dify-kms"], cwd=kms_dir, check=True)
    subprocess.run(["go", "build", "-o", str(init_bin), "./cmd/kms-init"], cwd=kms_dir, check=True)

    port = _free_port()
    base_url = f"http://127.0.0.1:{port}"
    bootstrap_token = "test-bootstrap-secret"
    proc = subprocess.Popen(
        [
            str(kms_bin),
            "-listen",
            "127.0.0.1",
            "-port",
            str(port),
            "-issuer",
            "dify-kms",
            "-rotate-interval",
            "0s",
            "-pre-publish-wait",
            "50ms",
            "-retire-wait",
            "200ms",
        ],
        env={**os.environ, "KMS_BOOTSTRAP_TOKEN": bootstrap_token},
    )
    try:
        _wait_healthz(base_url)

        # 1. Run kms-init to provision per-service AppRole files.
        secrets_dir = tmp_path / "kms-secrets"
        subprocess.run(
            [str(init_bin), "-endpoint", base_url, "-out-dir", str(secrets_dir)],
            env={**os.environ, "KMS_BOOTSTRAP_TOKEN": bootstrap_token},
            check=True,
        )
        approle_file = secrets_dir / "api-approle.json"
        creds = json.loads(approle_file.read_text(encoding="utf-8"))
        assert creds["role_id"] and creds["secret_id"]

        # 2. Mint a RunToken via Python KMSClient and verify via JWKSRunTokenVerifier.
        client = KMSClient(base_url, approle_file=str(approle_file))
        verifier = JWKSRunTokenVerifier(f"{base_url}/.well-known/jwks.json", issuer="dify-kms")
        try:
            run_id = str(uuid4())
            tenant_id = str(uuid4())
            app_id = str(uuid4())
            revision_id = str(uuid4())
            user_id = str(uuid4())

            v1_token = client.sign_run_token(
                run_id=run_id,
                tenant_id=tenant_id,
                environment_id="default",
                app_id=app_id,
                revision_id=revision_id,
                generation=3,
                user_id=user_id,
            )
            claims = verifier.verify_run_token(v1_token)
            assert claims.run_id == run_id
            assert claims.tenant_id == tenant_id
            assert claims.app_id == app_id
            assert claims.revision_id == revision_id
            assert claims.generation == 3
            assert claims.user_id == user_id
            assert claims.environment_id == "default"

            # 3. Verify RuntimeHost enforce mode semantics.
            host = _minimal_host(verifier=verifier, auth_mode="enforce")
            identity = rt.RunIdentity(
                scope=rt.RuntimeScope(
                    tenant_id=tenant_id,
                    environment_id="default",
                    app_id=app_id,
                    revision_id=revision_id,
                    generation=3,
                ),
                end_user_id=user_id,
            )

            # Valid Bearer token succeeds even without x-inner-api-key.
            run = host._run(_fake_context((("authorization", f"Bearer {v1_token}"),)), run_id, identity)
            assert run.run_id == run_id
            assert run.revision.tenant_id == tenant_id

            # Only x-inner-api-key (no Bearer) MUST fail in enforce mode.
            with pytest.raises(Exception):
                host._run(_fake_context((("x-inner-api-key", "test-inner-key"),)), run_id, identity)

            # Mismatched run_id MUST fail (prevents cross-run token replay).
            with pytest.raises(Exception):
                host._run(_fake_context((("authorization", f"Bearer {v1_token}"),)), str(uuid4()), identity)

            # Mismatched tenant_id MUST fail (prevents cross-tenant token replay).
            wrong_tenant = rt.RunIdentity(
                scope=rt.RuntimeScope(
                    tenant_id=str(uuid4()),
                    environment_id="default",
                    app_id=app_id,
                    revision_id=revision_id,
                    generation=3,
                ),
                end_user_id=user_id,
            )
            with pytest.raises(Exception):
                host._run(_fake_context((("authorization", f"Bearer {v1_token}"),)), run_id, wrong_tenant)

            # Service-level Describe still authenticates via x-inner-api-key.
            desc = host.Describe(rt.DescribeRuntimeRequest(), _fake_context((("x-inner-api-key", "test-inner-key"),)))
            assert desc.protocol_version == "dify.runtime.v1"

            # 4. Trigger 3-stage Zero-401 key rotation and confirm seamless verification.
            rot = httpx.post(
                f"{base_url}/v1/keys/rotate",
                headers={"X-KMS-Bootstrap-Token": bootstrap_token},
                json={},
                timeout=5.0,
            )
            assert rot.status_code == 202
            next_kid = rot.json()["next_kid"]

            # Wait past pre-publish window (50ms) so v2 becomes ACTIVE while v1 is VERIFY_ONLY.
            time.sleep(0.1)
            v2_token = client.sign_run_token(
                run_id=run_id,
                tenant_id=tenant_id,
                environment_id="default",
                app_id=app_id,
                revision_id=revision_id,
                generation=3,
                user_id=user_id,
            )
            # Bypass unknown-kid rate limit from initial fetch so singleflight refreshes immediately.
            verifier._fetched_at = 0.0
            v2_claims = verifier.verify_run_token(v2_token)
            assert v2_claims.kid == next_kid
            # v1 token STILL verifies during Stage 2!
            assert verifier.verify_run_token(v1_token).kid == claims.kid

            # Wait past retire window (200ms) so v1 is retired from JWKS.
            time.sleep(0.3)
            verifier._fetched_at = 0.0
            assert verifier.verify_run_token(v2_token).kid == next_kid
            with pytest.raises(RunTokenVerificationError):
                verifier.verify_run_token(v1_token)
        finally:
            client.close()
            verifier.close()
    finally:
        proc.terminate()
        proc.wait(timeout=5)
