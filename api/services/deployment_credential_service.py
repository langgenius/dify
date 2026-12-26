"""Deployment key lifecycle: remote I/O never holds a database transaction open."""

from collections.abc import Callable
from contextlib import AbstractContextManager
from typing import Protocol

from sqlalchemy.orm import Session, sessionmaker

from libs.credential_cipher import BoundCredentialCipher, CredentialKeyUnavailableError
from repositories.deployment_credential_repository import DeploymentCredentialKey, DeploymentCredentialRepository


class DeploymentKeyBackend(Protocol):
    def provision(self, instance_id: str, reference: str | None) -> str: ...
    def bind(self, instance_id: str, reference: str) -> BoundCredentialCipher: ...


class DeploymentKeyLease(Protocol):
    def ensure_owned(self) -> None: ...


type DeploymentKeyLock = Callable[[str], AbstractContextManager[DeploymentKeyLease]]


class DeploymentCredentialService:
    def __init__(self, sessions: sessionmaker[Session], backend: DeploymentKeyBackend, lock: DeploymentKeyLock) -> None:
        self._sessions = sessions
        self._backend = backend
        self._lock = lock

    def provision(self) -> str:
        """Require stable setup; serialize, recover/create and persist the same key on retry.

        Failure leaves the identity and any externally created material available
        for explicit retry; no runtime operation calls this method.
        """
        return self._provision(self._read(), skip_initialized=False)

    def _provision(self, identity: DeploymentCredentialKey, *, skip_initialized: bool) -> str:
        """Under the identity's lease, return its reference or fail if it changed."""
        with self._lock(identity.instance_id) as lease:
            current = self._read()
            if current.instance_id != identity.instance_id:
                raise CredentialKeyUnavailableError("Deployment identity changed")
            if skip_initialized and current.reference is not None:
                return current.reference
            lease.ensure_owned()
            reference = self._backend.provision(current.instance_id, current.reference)
            lease.ensure_owned()
            with self._sessions() as session, session.begin():
                DeploymentCredentialRepository(session).save_reference(current.instance_id, reference)
            return reference

    def build_cipher(self) -> BoundCredentialCipher:
        """Require existing key reference/material; return bound capability without writes or provisioning."""
        current = self._read()
        if current.reference is None:
            raise CredentialKeyUnavailableError("Deployment credential key is not initialized")
        return self._backend.bind(current.instance_id, current.reference)

    def _read(self) -> DeploymentCredentialKey:
        with self._sessions() as session:
            return DeploymentCredentialRepository(session).get()


def provision_deployment_credential_key_after_upgrade(
    sessions: sessionmaker[Session],
    build_service: Callable[[], DeploymentCredentialService],
) -> bool:
    """After a successful Enterprise schema upgrade, initialize a missing key.

    The service builder must use the same database as the supplied sessions.
    Return False when no installation needs provisioning. Commit any legacy identity
    before building the provider or performing key I/O. A failure propagates and a
    retry uses the committed identity and any key material already created for it.
    """
    with sessions.begin() as session:
        identity = DeploymentCredentialRepository(session).prepare_upgrade_provisioning()
    if identity is None:
        return False
    build_service()._provision(identity, skip_initialized=True)
    return True
