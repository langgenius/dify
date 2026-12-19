import pytest

from runtime_contracts.code_based_extension import ExtensionMetadata
from services.code_based_extension_service import CodeBasedExtensionService


def test_only_custom_extensions_in_registry_order() -> None:
    """The deployment-wide query excludes builtins and keeps optional metadata."""
    custom = ExtensionMetadata(name="custom", builtin=False, label={"en": "Custom"}, form_schema=[{"variable": "key"}])
    other = ExtensionMetadata(name="another", builtin=False)
    builtin = ExtensionMetadata(name="builtin", builtin=True)

    def lookup(module: str) -> tuple[ExtensionMetadata, ...]:
        assert module == "moderation"
        return custom, builtin, other

    assert CodeBasedExtensionService(lookup).list_extensions("moderation") == (custom, other)


def test_builtin_only_module_is_available_but_empty() -> None:
    """An installed module with only builtins returns no configurable extensions."""
    service = CodeBasedExtensionService(lambda _module: (ExtensionMetadata(name="api", builtin=True),))
    assert service.list_extensions("external_data_tool") == ()


def test_missing_module_error() -> None:
    """Missing or empty modules keep the Console validation message."""
    with pytest.raises(ValueError, match="^Extension Module unknown not found$"):
        CodeBasedExtensionService(lambda _module: ()).list_extensions("unknown")
