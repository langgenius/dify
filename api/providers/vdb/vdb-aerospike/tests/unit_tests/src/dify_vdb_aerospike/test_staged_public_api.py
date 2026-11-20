"""Static guardrails for the staged public-SDK cutover."""

from pathlib import Path


def test_provider_uses_only_staged_public_import_surface():
    provider_src = Path(__file__).parents[4] / "src" / "dify_vdb_aerospike"
    combined = "\n".join(path.read_text() for path in sorted(provider_src.glob("*.py")))

    for forbidden in (
        "aerospike_async",
        "aerospike_native",
        "underlying_client",
        "batch_write_blocking",
        "with_op_projection",
        "ExpOperation",
        "OrderByType",
        "BatchWritePolicy",
        "RecordExistsAction",
        "with_tls_config_of",
        "to_batch_policy",
    ):
        assert forbidden not in combined


def test_package_metadata_uses_public_vector_sdk_release():
    pyproject = (Path(__file__).parents[4] / "pyproject.toml").read_text()

    assert "aerospike-sdk>=1.1.0,<2.0.0" in pyproject
    assert "RELEASE-GATE" not in pyproject
    assert "git+https://github.com/aerospike/aerospike-client-python-sdk" not in pyproject
    assert "2a7f45248d66d8904b4daf232207baa08345a0cd" not in pyproject
    assert "aerospike-async" not in pyproject
    assert "aie/vector" not in pyproject
