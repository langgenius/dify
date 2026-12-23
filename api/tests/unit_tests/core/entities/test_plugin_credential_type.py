"""Regression tests for ``core.entities.plugin_credential_type.PluginCredentialType``.

The numeric values of this enum are part of the plugin API contract (see the
inline comments in the source): ``MODEL`` must stay ``0`` and ``TOOL`` must
stay ``1``. Reordering members or switching to ``auto()`` would silently break
clients, so the contract is pinned here.
"""

from core.entities.plugin_credential_type import PluginCredentialType


def test_members_and_wire_values_by_api_contract() -> None:
    assert {member.name: member.value for member in PluginCredentialType} == {"MODEL": 0, "TOOL": 1}


def test_to_number_returns_the_wire_value_as_int() -> None:
    numbers = [PluginCredentialType.MODEL.to_number(), PluginCredentialType.TOOL.to_number()]
    assert numbers == [0, 1]
    assert [type(number) for number in numbers] == [int, int]


def test_members_are_not_equal_to_their_raw_values() -> None:
    # enum.Enum (not IntEnum): identity is distinct from the underlying int
    assert PluginCredentialType.MODEL != 0
    assert PluginCredentialType.TOOL != 1
