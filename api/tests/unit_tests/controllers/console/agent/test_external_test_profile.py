from controllers.console.agent.external_tests import ExternalTestOutputField


def test_public_profile_converts_to_internal_ports_without_coercing_zero_or_false_defaults() -> None:
    value = ExternalTestOutputField(
        name="record",
        kind="object",
        children=(
            ExternalTestOutputField(name="valid", kind="boolean", has_default=True, default=False),
            ExternalTestOutputField(name="n", kind="number", has_default=True, default=0),
        ),
    )
    field = value.field()
    assert field.children[0].default is False
    assert field.children[1].default == 0
