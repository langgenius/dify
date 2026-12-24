"""Unit coverage for ClickZetta initialization wiring, configuration, and volume SQL behavior.

The external ClickZetta SDK boundary is injected through the narrow
``ClickZettaConnectable`` Protocol that production accepts, so every test runs
the real constructor, the real ``VolumePermissionManager`` and the storage's
real SQL flow against deterministic in-memory fakes. No ``unittest.mock``,
``patch`` or ``monkeypatch`` is used and no live ClickZetta service is
contacted.
"""

import re

import pytest

from extensions.storage.clickzetta_volume.clickzetta_volume_storage import (
    ClickZettaVolumeConfig,
    ClickZettaVolumeStorage,
)
from extensions.storage.clickzetta_volume.volume_permissions import VolumePermissionManager


class FakeClickZettaVolume:
    """In-memory ClickZetta volume speaking the SQL dialect production emits.

    Deterministic and validating: a command must parse into a supported shape
    and must target the volume reference this fake was created with, otherwise
    it raises. Wrongly mapped config, wrong volume/table names or drifted
    command shapes therefore fail loudly instead of silently passing. Rows are
    volume-root-relative paths, matching the LIST semantics production relies
    on. ``REMOVE`` of an absent path raises, mirroring the strict backend the
    exists-then-remove flow is written against.
    """

    _LIST_SUBDIRECTORY = re.compile(r"^LIST (.+) SUBDIRECTORY '([^']*)'$")
    _LIST_REGEXP = re.compile(r"^LIST (.+) REGEXP = '\^([^']*)\$'$")
    _LIST_BARE = re.compile(r"^LIST (.+)$")
    _REMOVE_FILE = re.compile(r"^REMOVE (.+) FILE '([^']*)'$")

    def __init__(self, volume_ref: str, paths: set[str] | None = None) -> None:
        self.volume_ref = volume_ref
        self.paths: set[str] = set(paths or ())
        self.pending_error: Exception | None = None

    def execute(self, sql: str) -> list[tuple[str, ...]]:
        """Handle one SQL command and return the rows a fetch would read."""
        if self.pending_error is not None:
            error, self.pending_error = self.pending_error, None
            raise error

        subdirectory_match = self._LIST_SUBDIRECTORY.match(sql)
        if subdirectory_match:
            self._assert_volume(subdirectory_match.group(1))
            directory = subdirectory_match.group(2)
            return [(path,) for path in sorted(self.paths) if path.startswith(directory)]

        regexp_match = self._LIST_REGEXP.match(sql)
        if regexp_match:
            self._assert_volume(regexp_match.group(1))
            # Production wraps the path in ^...$ anchors; treat it as an exact lookup.
            path = regexp_match.group(2)
            return [(path,)] if path in self.paths else []

        remove_match = self._REMOVE_FILE.match(sql)
        if remove_match:
            self._assert_volume(remove_match.group(1))
            path = remove_match.group(2)
            if path not in self.paths:
                raise RuntimeError(f"REMOVE of absent volume path: {path}")
            self.paths.discard(path)
            return []

        bare_match = self._LIST_BARE.match(sql)
        if bare_match:
            self._assert_volume(bare_match.group(1))
            return [(path,) for path in sorted(self.paths)]

        raise ValueError(f"Command outside the supported volume dialect: {sql!r}")

    def _assert_volume(self, volume_ref: str) -> None:
        if volume_ref != self.volume_ref:
            raise ValueError(f"Command targets volume {volume_ref!r}, expected {self.volume_ref!r}")


class RecordingClickZettaCursor:
    """Cursor-shaped fake bound to a :class:`FakeClickZettaVolume`."""

    def __init__(self, volume: FakeClickZettaVolume) -> None:
        self._volume = volume
        self._rows: list[tuple[str, ...]] = []

    def __enter__(self) -> "RecordingClickZettaCursor":
        return self

    def __exit__(self, exc_type: object, exc_value: object, traceback: object) -> bool:
        return False

    def execute(self, sql: str) -> None:
        self._rows = self._volume.execute(sql)

    def fetchall(self) -> list[tuple[str, ...]]:
        return self._rows


class FakeClickZettaConnection:
    """Connection-shaped fake handing out cursors over one volume."""

    def __init__(self, volume: FakeClickZettaVolume) -> None:
        self._volume = volume

    def cursor(self) -> RecordingClickZettaCursor:
        return RecordingClickZettaCursor(self._volume)


class FakeClickZettaConnector:
    """Validating connector fake at the external SDK boundary.

    ``connect`` must receive exactly the config-derived connection parameters;
    any missing, extra or wrongly valued argument raises ``ValueError``, so a
    constructor test observes the config mapping through construction
    succeeding rather than through mock call assertions.
    """

    def __init__(self, connection: FakeClickZettaConnection, expected_kwargs: dict[str, str]) -> None:
        self._connection = connection
        self._expected_kwargs = expected_kwargs

    def connect(self, **kwargs: str) -> FakeClickZettaConnection:
        if kwargs != self._expected_kwargs:
            raise ValueError(
                f"connection opened with unexpected arguments: got {kwargs!r}, expected {self._expected_kwargs!r}"
            )
        return self._connection


class FailingClickZettaConnector:
    """Connector fake whose ``connect`` always fails with the configured error."""

    def __init__(self, error: Exception) -> None:
        self._error = error

    def connect(self, **_kwargs: str) -> FakeClickZettaConnection:
        raise self._error


def _table_config() -> ClickZettaVolumeConfig:
    """Build a table-volume config with placeholder credentials.

    Returns:
        A config whose values are test fakes; no real ClickZetta credential
        is ever used or echoed by the tests.
    """
    return ClickZettaVolumeConfig(
        username="test_user",
        password="test_pass",
        instance="test_instance",
        service="uat-api.clickzetta.com",
        workspace="quick_start",
        vcluster="default_ap",
        schema_name="dify",
        volume_type="table",
        table_prefix="test_dataset_",
    )


def _connect_kwargs(config: ClickZettaVolumeConfig) -> dict[str, str]:
    """Connection parameters the storage must forward to the SDK boundary."""
    return {
        "username": config.username,
        "password": config.password,
        "instance": config.instance,
        "service": config.service,
        "workspace": config.workspace,
        "vcluster": config.vcluster,
        "schema": config.schema_name,
    }


def _table_storage(volume: FakeClickZettaVolume) -> ClickZettaVolumeStorage:
    """Build table storage through the real constructor with the fake connector.

    Only the external ClickZetta connection boundary is faked, because opening
    a connection performs network I/O. The internal ``VolumePermissionManager``
    is constructed for real and the storage's own SQL flow executes against
    the in-memory volume.
    """
    connector = FakeClickZettaConnector(FakeClickZettaConnection(volume), _connect_kwargs(_table_config()))
    return ClickZettaVolumeStorage(_table_config(), connector=connector)


@pytest.mark.parametrize(
    ("volume_type", "volume_name"),
    [
        pytest.param("table", None, id="table"),
        pytest.param("user", None, id="user"),
        pytest.param("external", "my_external_volume", id="external"),
    ],
)
def test_constructor_wires_config_connection_and_manager(volume_type: str, volume_name: str | None) -> None:
    """The constructor must wire config, connection, and permission manager together.

    Preconditions: the connector fake accepts exactly the config-derived
    connection parameters, so any mis-mapped field fails construction.
    Postconditions: the storage keeps the passed config and the connection the
    boundary returned; the permission manager is the real class, holding that
    connection and the config's volume identity.
    """
    config = ClickZettaVolumeConfig(
        username="test_user",
        password="test_pass",
        instance="test_instance",
        volume_type=volume_type,
        volume_name=volume_name,
    )
    connection = FakeClickZettaConnection(FakeClickZettaVolume(volume_ref="USER VOLUME"))
    connector = FakeClickZettaConnector(connection, _connect_kwargs(config))
    storage = ClickZettaVolumeStorage(config, connector=connector)

    assert storage._config is config
    assert storage._connection is connection

    manager = storage._permission_manager
    assert isinstance(manager, VolumePermissionManager)
    assert manager.volume_type == volume_type
    assert manager._volume_name == volume_name
    assert manager._connection is connection


def test_constructor_propagates_connection_failure() -> None:
    """A failure at the connection boundary must fail construction, not pass silently."""
    config = _table_config()
    connector = FailingClickZettaConnector(RuntimeError("connection refused"))
    with pytest.raises(RuntimeError, match="connection refused"):
        ClickZettaVolumeStorage(config, connector=connector)


def test_config_validation() -> None:
    with pytest.raises(
        ValueError,
        match=(
            "1 validation error for ClickZettaVolumeConfig\\\n  Value error, "
            "CLICKZETTA_VOLUME_USERNAME or CLICKZETTA_USERNAME is required"
        ),
    ):
        ClickZettaVolumeConfig(username="", password="pass", instance="instance")

    with pytest.raises(
        ValueError,
        match=(
            "1 validation error for ClickZettaVolumeConfig\\\n  Value error, "
            "CLICKZETTA_VOLUME_TYPE must be one of: table, user, external"
        ),
    ):
        ClickZettaVolumeConfig(username="user", password="pass", instance="instance", volume_type="invalid_type")

    with pytest.raises(
        ValueError,
        match=(
            "1 validation error for ClickZettaVolumeConfig\\\n  Value error, "
            "CLICKZETTA_VOLUME_NAME is required for external volume type"
        ),
    ):
        ClickZettaVolumeConfig(
            username="user",
            password="pass",
            instance="instance",
            volume_type="external",
        )


def test_volume_path_generation() -> None:
    storage = _table_storage(FakeClickZettaVolume(volume_ref="TABLE VOLUME test_dataset_12345"))

    assert storage._get_volume_path("test.txt", "12345") == "test_dataset_12345/test.txt"
    assert storage._get_volume_path("12345/test.txt") == "12345/test.txt"

    storage._config.volume_type = "user"
    assert storage._get_volume_path("test.txt") == "dify_km/test.txt"


def test_sql_prefix_generation() -> None:
    storage = _table_storage(FakeClickZettaVolume(volume_ref="TABLE VOLUME test_dataset_12345"))

    assert storage._get_volume_sql_prefix("12345") == "TABLE VOLUME test_dataset_12345"

    storage._config.volume_type = "user"
    assert storage._get_volume_sql_prefix() == "USER VOLUME"

    storage._config.volume_type = "external"
    storage._config.volume_name = "my_external_volume"
    assert storage._get_volume_sql_prefix() == "VOLUME my_external_volume"


def test_scan_table_prefix_matches_file_storage_path() -> None:
    volume = FakeClickZettaVolume(
        volume_ref="TABLE VOLUME test_dataset_ops_trace",
        paths={"app/trace.json", "another-app/trace.json"},
    )
    storage = _table_storage(volume)

    assert storage.scan("ops_trace/app/") == ["ops_trace/app/trace.json"]


def test_scan_special_table_prefix_restores_logical_root() -> None:
    volume = FakeClickZettaVolume(volume_ref="USER VOLUME", paths={"dify_km/tenant/file.txt"})
    storage = _table_storage(volume)

    assert storage.scan("upload_files/tenant/") == ["upload_files/tenant/file.txt"]


def test_scan_preserves_bare_dataset_root_behavior() -> None:
    volume = FakeClickZettaVolume(volume_ref="TABLE VOLUME test_dataset_12345", paths={"file.txt"})
    storage = _table_storage(volume)

    assert storage.scan("12345") == ["file.txt"]


def test_scan_propagates_backend_failure() -> None:
    volume = FakeClickZettaVolume(volume_ref="TABLE VOLUME test_dataset_ops_trace")
    volume.pending_error = RuntimeError("backend unavailable")
    storage = _table_storage(volume)

    with pytest.raises(RuntimeError, match="backend unavailable"):
        storage.scan("ops_trace/app/")


def test_delete_propagates_failed_existence_check() -> None:
    volume = FakeClickZettaVolume(volume_ref="TABLE VOLUME test_dataset_ops_trace")
    volume.pending_error = RuntimeError("backend unavailable")
    storage = _table_storage(volume)

    with pytest.raises(RuntimeError, match="backend unavailable"):
        storage.delete("ops_trace/app/trace.json")
    assert volume.paths == set()


def test_delete_absent_file_remains_idempotent() -> None:
    volume = FakeClickZettaVolume(volume_ref="TABLE VOLUME test_dataset_ops_trace")
    storage = _table_storage(volume)

    storage.delete("ops_trace/app/trace.json")
    assert volume.paths == set()


def test_delete_removes_existing_file() -> None:
    volume = FakeClickZettaVolume(
        volume_ref="TABLE VOLUME test_dataset_ops_trace",
        paths={"app/trace.json"},
    )
    storage = _table_storage(volume)

    storage.delete("ops_trace/app/trace.json")
    assert volume.paths == set()
