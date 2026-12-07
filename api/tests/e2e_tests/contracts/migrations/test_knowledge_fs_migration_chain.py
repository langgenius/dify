from __future__ import annotations

from pathlib import Path

from alembic.script import ScriptDirectory

from tests.helpers.builder_migration import (
    BUILDER_MAIN_REVISION,
    BUILDER_MERGE_REVISION,
    BUILDER_REVISION,
    END_USER_AUTH_MERGE_REVISION,
    END_USER_AUTH_REVISION,
    EXTERNAL_AGENT_REVISION,
    FILE_TRANSFER_REVISION,
    FINAL_MERGE_REVISION,
    KNOWLEDGE_AGENT_REVISION,
)

_VERSIONS = Path(__file__).resolve().parents[4] / "migrations/versions"
_MAIN_HEAD = "d6b9e2f1a407"
_CALL_CONFIG_REVISION = "e4b3084c1204"
_CALL_DELIVERY_REVISION = "b4087c1204ab"
_TEMPORARY_CHECKPOINT_REVISION = "c7086temp1204"
_CALL_SCHEDULING_REVISION = "d7089be81204"
_EXTERNAL_CALL_REVISION = "e3090ba12106"
_CALL_FILE_REVISION = "e3092fd61106"
_CALL_LOG_REVISION = "f3091ab12106"
_CALL_TRACE_REVISION = "a3093tr1207"
# KnowledgeFS revisions run in this order after main's head, without merge revisions.
_KNOWLEDGE_FS_CHAIN = [
    "a4e7c2f91b30",
    "b7f2a9d41c60",
    "c8e31b7d52a4",
    "d4f6e8a1c305",
    "e5a7c9b2d416",
    "7c1e9a4b2d60",
    "9d4e6f8a1b2c",
    "4f8b2c7d9e10",
    "f3a8c1d7e920",
    "e6b4a2c9d731",
    "9a4e7d1c2b60",
    "b6e2c4d8f1a0",
    "3edd6cd27f54",
    "a8c2e6f4b901",
    "b9d3f7a5c102",
]


def _scripts() -> ScriptDirectory:
    return ScriptDirectory(str(_VERSIONS.parent))


def test_knowledge_fs_chain_ends_in_the_single_head() -> None:
    scripts = _scripts()
    assert scripts.get_heads() == [_CALL_TRACE_REVISION]
    trace = scripts.get_revision(_CALL_TRACE_REVISION)
    assert trace is not None
    assert trace.down_revision == _CALL_LOG_REVISION
    logs = scripts.get_revision(_CALL_LOG_REVISION)
    assert logs is not None
    assert logs.down_revision == _CALL_FILE_REVISION
    files = scripts.get_revision(_CALL_FILE_REVISION)
    assert files is not None
    assert files.down_revision == _EXTERNAL_CALL_REVISION
    external_call = scripts.get_revision(_EXTERNAL_CALL_REVISION)
    assert external_call is not None
    assert external_call.down_revision == _CALL_SCHEDULING_REVISION
    scheduling = scripts.get_revision(_CALL_SCHEDULING_REVISION)
    assert scheduling is not None
    assert scheduling.down_revision == _TEMPORARY_CHECKPOINT_REVISION
    temporary = scripts.get_revision(_TEMPORARY_CHECKPOINT_REVISION)
    assert temporary is not None
    assert temporary.down_revision == _CALL_DELIVERY_REVISION
    delivery = scripts.get_revision(_CALL_DELIVERY_REVISION)
    assert delivery is not None
    assert delivery.down_revision == (_CALL_CONFIG_REVISION, FINAL_MERGE_REVISION)
    head = scripts.get_revision(FINAL_MERGE_REVISION)
    assert head is not None
    assert head.down_revision == (END_USER_AUTH_MERGE_REVISION, FILE_TRANSFER_REVISION)
    file_transfer = scripts.get_revision(FILE_TRANSFER_REVISION)
    assert file_transfer is not None
    assert file_transfer.down_revision == EXTERNAL_AGENT_REVISION
    auth_merge = scripts.get_revision(END_USER_AUTH_MERGE_REVISION)
    assert auth_merge is not None
    assert auth_merge.down_revision == (BUILDER_MERGE_REVISION, END_USER_AUTH_REVISION)
    builder_merge = scripts.get_revision(BUILDER_MERGE_REVISION)
    assert builder_merge is not None
    assert builder_merge.down_revision == (BUILDER_REVISION, KNOWLEDGE_AGENT_REVISION)
    builder = scripts.get_revision(BUILDER_REVISION)
    assert builder is not None
    assert builder.down_revision == BUILDER_MAIN_REVISION
    main_ancestors = {revision.revision for revision in scripts.iterate_revisions(BUILDER_MAIN_REVISION, "base")}
    assert set(_KNOWLEDGE_FS_CHAIN) <= main_ancestors


def test_call_scheduling_applies_the_missing_branch_from_either_previous_head() -> None:
    scripts = _scripts()
    for starting, pending in (
        (
            _CALL_CONFIG_REVISION,
            [BUILDER_REVISION, BUILDER_MERGE_REVISION, END_USER_AUTH_MERGE_REVISION, FINAL_MERGE_REVISION],
        ),
        (FINAL_MERGE_REVISION, ["a684d8c71f20", "c3082comp1202", _CALL_CONFIG_REVISION]),
    ):
        plan = scripts.iterate_revisions(_CALL_TRACE_REVISION, starting, implicit_base=True)
        assert [revision.revision for revision in reversed(list(plan))] == [
            *pending,
            _CALL_DELIVERY_REVISION,
            _TEMPORARY_CHECKPOINT_REVISION,
            _CALL_SCHEDULING_REVISION,
            _EXTERNAL_CALL_REVISION,
            _CALL_FILE_REVISION,
            _CALL_LOG_REVISION,
            _CALL_TRACE_REVISION,
        ]


def test_upgrade_from_main_head_applies_knowledge_fs_chain_linearly() -> None:
    scripts = _scripts()
    applied_on_main = {revision.revision for revision in scripts.iterate_revisions(_MAIN_HEAD, "base")}
    pending = [
        revision.revision
        for revision in reversed(list(scripts.iterate_revisions(_KNOWLEDGE_FS_CHAIN[-1], "base")))
        if revision.revision not in applied_on_main
    ]

    assert pending == _KNOWLEDGE_FS_CHAIN
    for parent, revision in zip([_MAIN_HEAD, *_KNOWLEDGE_FS_CHAIN[:-1]], _KNOWLEDGE_FS_CHAIN, strict=True):
        script = scripts.get_revision(revision)
        assert script is not None
        assert script.down_revision == parent


def test_clean_legacy_agent_soul_files_keeps_main_parent() -> None:
    current = _scripts().get_revision("fbdfcf5f5a6e")
    assert current is not None
    assert current.down_revision == "89919253ca7a"
