"""Unit coverage for ClickZetta initialization wiring, configuration, and path generation."""

from unittest.mock import MagicMock, patch

import clickzetta
import pytest

from extensions.storage.clickzetta_volume.clickzetta_volume_storage import (
    ClickZettaVolumeConfig,
    ClickZettaVolumeStorage,
)
from extensions.storage.clickzetta_volume.volume_permissions import VolumePermissionManager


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


def _table_storage() -> ClickZettaVolumeStorage:
    """Build a table storage through the real constructor.

    Only the external ClickZetta connection boundary (``clickzetta.connect``)
    is replaced, because opening a connection performs network I/O. The
    internal ``VolumePermissionManager`` is constructed for real: its
    initializer does no I/O when given a connection object, so every test
    exercises the genuine config -> connection -> manager wiring.

    Returns:
        A storage whose connection is a MagicMock standing in for the
        ClickZetta connection.
    """
    with patch.object(clickzetta, "connect", return_value=MagicMock(name="clickzetta_connection")):
        return ClickZettaVolumeStorage(_table_config())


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

    Preconditions: the ClickZetta connection boundary is patched out.
    Postconditions: the boundary is opened exactly once with every field
    sourced from the config; the storage keeps the passed config and the
    connection the boundary returned; the permission manager is the real
    class, holding that connection and the config's volume identity.
    """
    config = ClickZettaVolumeConfig(
        username="test_user",
        password="test_pass",
        instance="test_instance",
        volume_type=volume_type,
        volume_name=volume_name,
    )
    connection = MagicMock(name="clickzetta_connection")
    with patch.object(clickzetta, "connect", return_value=connection) as connect:
        storage = ClickZettaVolumeStorage(config)

    # The expected connect() keyword values are taken from the config object's
    # attributes rather than restated as separate literals.
    connect.assert_called_once_with(
        username=config.username,
        password=config.password,
        instance=config.instance,
        service=config.service,
        workspace=config.workspace,
        vcluster=config.vcluster,
        schema=config.schema_name,
    )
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
    with patch.object(clickzetta, "connect", side_effect=RuntimeError("connection refused")):
        with pytest.raises(RuntimeError, match="connection refused"):
            ClickZettaVolumeStorage(config)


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
    storage = _table_storage()

    assert storage._get_volume_path("test.txt", "12345") == "test_dataset_12345/test.txt"
    assert storage._get_volume_path("12345/test.txt") == "12345/test.txt"

    storage._config.volume_type = "user"
    assert storage._get_volume_path("test.txt") == "dify_km/test.txt"


def test_sql_prefix_generation() -> None:
    storage = _table_storage()

    assert storage._get_volume_sql_prefix("12345") == "TABLE VOLUME test_dataset_12345"

    storage._config.volume_type = "user"
    assert storage._get_volume_sql_prefix() == "USER VOLUME"

    storage._config.volume_type = "external"
    storage._config.volume_name = "my_external_volume"
    assert storage._get_volume_sql_prefix() == "VOLUME my_external_volume"


def test_scan_table_prefix_matches_file_storage_path(monkeypatch: pytest.MonkeyPatch) -> None:
    storage = _table_storage()
    execute = MagicMock(return_value=[("app/trace.json",), ("another-app/trace.json",)])
    monkeypatch.setattr(storage, "_execute_sql", execute)
    assert storage.scan("ops_trace/app/") == ["ops_trace/app/trace.json"]
    execute.assert_called_once_with("LIST TABLE VOLUME test_dataset_ops_trace SUBDIRECTORY 'app/'", fetch=True)


def test_scan_special_table_prefix_restores_logical_root(monkeypatch: pytest.MonkeyPatch) -> None:
    storage = _table_storage()
    execute = MagicMock(return_value=[("dify_km/tenant/file.txt",)])
    monkeypatch.setattr(storage, "_execute_sql", execute)
    assert storage.scan("upload_files/tenant/") == ["upload_files/tenant/file.txt"]
    execute.assert_called_once_with("LIST USER VOLUME SUBDIRECTORY 'dify_km/tenant/'", fetch=True)


def test_scan_preserves_bare_dataset_root_behavior(monkeypatch: pytest.MonkeyPatch) -> None:
    storage = _table_storage()
    execute = MagicMock(return_value=[("file.txt",)])
    monkeypatch.setattr(storage, "_execute_sql", execute)
    assert storage.scan("12345") == ["file.txt"]
    execute.assert_called_once_with("LIST TABLE VOLUME test_dataset_12345", fetch=True)


def test_scan_propagates_backend_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    storage = _table_storage()
    monkeypatch.setattr(storage, "_execute_sql", MagicMock(side_effect=RuntimeError("backend unavailable")))
    with pytest.raises(RuntimeError, match="backend unavailable"):
        storage.scan("ops_trace/app/")


def test_delete_propagates_failed_existence_check(monkeypatch: pytest.MonkeyPatch) -> None:
    storage = _table_storage()
    execute = MagicMock(side_effect=RuntimeError("backend unavailable"))
    monkeypatch.setattr(storage, "_execute_sql", execute)
    with pytest.raises(RuntimeError, match="backend unavailable"):
        storage.delete("ops_trace/app/trace.json")
    assert execute.call_count == 1


def test_delete_absent_file_remains_idempotent(monkeypatch: pytest.MonkeyPatch) -> None:
    storage = _table_storage()
    execute = MagicMock(return_value=[])
    monkeypatch.setattr(storage, "_execute_sql", execute)
    storage.delete("ops_trace/app/trace.json")
    assert execute.call_count == 1
