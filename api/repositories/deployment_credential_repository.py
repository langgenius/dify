"""Session-bound reads and conditional writes for the installation credential key."""

from dataclasses import dataclass
from uuid import UUID, uuid4

from pydantic import TypeAdapter, ValidationError
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from libs.credential_cipher import CredentialKeyUnavailableError
from models.model import DifySetup

_INSTANCE_ID = TypeAdapter(UUID)


@dataclass(frozen=True)
class DeploymentCredentialKey:
    instance_id: str
    reference: str | None


class DeploymentCredentialRepository:
    """Use an injected Session; the service owns every transaction."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self) -> DeploymentCredentialKey:
        """Require exactly one setup with stable identity; return its immutable key facts."""
        setup = self._find_setup()
        if setup is None:
            raise CredentialKeyUnavailableError("Deployment identity is unavailable")
        return self._credential_key(setup)

    def prepare_upgrade_provisioning(self) -> DeploymentCredentialKey | None:
        """Resolve the sole completed installation in a write transaction.

        Return None for no installation or an existing reference. For a legacy row
        with no identity or reference, assign an identity once. Reject inconsistent
        state. The caller must commit before using the returned identity for key I/O.
        """
        setup = self._find_setup()
        if setup is None:
            return None
        if setup.instance_id is None:
            if setup.deployment_credential_key_ref is not None:
                raise CredentialKeyUnavailableError("A deployment key reference exists without a deployment identity")
            version = setup.version
            self._session.execute(
                update(DifySetup)
                .where(
                    DifySetup.version == version,
                    DifySetup.instance_id.is_(None),
                    DifySetup.deployment_credential_key_ref.is_(None),
                )
                .values(instance_id=str(uuid4()))
                .execution_options(synchronize_session=False)
            )
            # Read the winner's identity even under MySQL's repeatable-read isolation.
            setup = self._find_setup(for_update=True)
            if setup is None or setup.version != version:
                raise CredentialKeyUnavailableError("Deployment installation record changed")

        key = self._credential_key(setup)
        if key.instance_id != setup.instance_id:
            # Reference persistence compares against the exact identity written by setup.
            raise CredentialKeyUnavailableError("Deployment identity is not a canonical UUID")
        return key if key.reference is None else None

    def _find_setup(self, *, for_update: bool = False) -> DifySetup | None:
        """Read the singleton installation marker; reject an ambiguous database."""
        statement = select(DifySetup).limit(2)
        if for_update:
            statement = statement.with_for_update().execution_options(populate_existing=True)
        rows = self._session.scalars(statement).all()
        if len(rows) > 1:
            raise CredentialKeyUnavailableError("Multiple deployment installation records exist")
        return rows[0] if rows else None

    @staticmethod
    def _credential_key(setup: DifySetup) -> DeploymentCredentialKey:
        """Require a stable UUID and return the normalized identity and stored reference."""
        if setup.instance_id is None:
            raise CredentialKeyUnavailableError("Deployment identity is unavailable")
        try:
            instance_id = str(_INSTANCE_ID.validate_python(setup.instance_id))
        except ValidationError:
            raise CredentialKeyUnavailableError("Deployment identity is unavailable") from None
        return DeploymentCredentialKey(instance_id, setup.deployment_credential_key_ref)

    def save_reference(self, instance_id: str, reference: str) -> None:
        """Require the same uninitialized setup; CAS prevents a changed identity/reference from being overwritten."""
        self._session.execute(
            update(DifySetup)
            .where(
                DifySetup.instance_id == instance_id,
                DifySetup.deployment_credential_key_ref.is_(None),
            )
            .values(deployment_credential_key_ref=reference)
        )
        current = self.get()
        if current.instance_id != instance_id or current.reference != reference:
            raise CredentialKeyUnavailableError("Deployment credential key reference changed")
