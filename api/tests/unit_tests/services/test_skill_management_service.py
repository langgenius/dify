"""Focused tests for workspace-level Skill Management."""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Callable, Generator, Mapping
from pathlib import Path
from types import SimpleNamespace
from typing import cast, override
from unittest.mock import patch
from uuid import uuid4

import pytest
from sqlalchemy import Engine, Table, delete, event, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.pool import QueuePool

from core.credit_usage import CreditUsageCreatedBy
from core.db.session_factory import session_factory
from core.tools.tool_file_manager import ToolFileManager
from extensions.storage.opendal_storage import OpenDALStorage
from models.account import Account
from models.agent import (
    Agent,
    AgentConfigDraft,
    AgentConfigDraftType,
    AgentConfigRevision,
    AgentConfigSnapshot,
    AgentIconType,
    AgentScope,
    AgentSource,
    WorkflowAgentBindingType,
    WorkflowAgentNodeBinding,
)
from models.agent_config_entities import AgentConfigSkillRefConfig, AgentSoulConfig
from models.enums import TagType
from models.model import App, AppMode, IconType, Tag, TagBinding
from models.skill import (
    AgentSkillBinding,
    AgentSkillBindingSnapshot,
    Skill,
    SkillDraftFile,
    SkillVersion,
    SkillVersionManifest,
)
from models.tools import ToolFile
from repositories.agent.agent_config_repository import AgentConfigRepository
from services.agent.config_assets_store import SkillIdentity, WorkspaceSkillSelection
from services.agent.workspace_skills import WorkspaceSkillReader, WorkspaceSkillUnavailableError, validate_skill_name
from services.skill_management_service import (
    SkillAssistAttachmentPayload,
    SkillAssistDraftOperationPayload,
    SkillAssistHistoryMessagePayload,
    SkillAssistModelPayload,
    SkillCreatePayload,
    SkillDraftFileCheckPayload,
    SkillDraftFileOperation,
    SkillDraftFileOperationPayload,
    SkillDraftTreeItemPayload,
    SkillDraftTreePayload,
    SkillErrorDetail,
    SkillImportPayload,
    SkillManagementService,
    SkillManagementServiceError,
    SkillMetadataPayload,
    SkillOverwritePayload,
    SkillPublishPayload,
    SkillRestorePayload,
    SkillServiceErrorCode,
    SkillVersionUpdatePayload,
    normalize_skill_file_path,
    validate_skill_description,
)
from tests.helpers.unit.agent_model_factories import add_bound_workspace_skill
from tests.helpers.unit.config_override import apply_config_overrides

TENANT = "11111111-1111-1111-1111-111111111111"
AGENT = "22222222-2222-2222-2222-222222222222"
USER = "33333333-3333-3333-3333-333333333333"
INLINE_AGENT = "77777777-7777-7777-7777-777777777777"
_SEEDED_TOOL_FILE_IDS = frozenset({"tool-file-1", "old-skill-file"})


class _FakeToolFileManager(ToolFileManager):
    def __init__(self) -> None:
        super().__init__()
        self.stored: dict[str, bytes] = {}

    @override
    def create_file_by_raw(
        self,
        *,
        user_id: str,
        tenant_id: str,
        conversation_id: str | None,
        file_binary: bytes,
        mimetype: str,
        filename: str | None = None,
    ) -> ToolFile:
        tool_file = ToolFile(
            user_id=user_id,
            tenant_id=tenant_id,
            conversation_id=conversation_id,
            file_key=f"tools/{uuid4().hex}",
            mimetype=mimetype,
            original_url=None,
            name=filename or "file.bin",
            size=len(file_binary),
        )
        tool_file.id = str(uuid4())
        with session_factory.create_session() as session:
            session.add(tool_file)
            session.commit()
        self.stored[tool_file.file_key] = file_binary
        return tool_file


@pytest.fixture(autouse=True)
def _tables() -> Generator[None]:
    engine = session_factory.get_session_maker().kw["bind"]
    models = (
        Account,
        App,
        Agent,
        AgentConfigSnapshot,
        AgentConfigDraft,
        AgentConfigRevision,
        ToolFile,
        Tag,
        TagBinding,
        Skill,
        SkillDraftFile,
        SkillVersion,
        AgentSkillBinding,
        WorkflowAgentNodeBinding,
    )
    for model in models:
        table = cast(Table, model.__table__)
        table.create(bind=engine, checkfirst=True)
    _seed_agent()
    yield
    with session_factory.create_session() as session:
        session.execute(delete(AgentSkillBinding))
        session.execute(delete(SkillVersion))
        session.execute(delete(SkillDraftFile))
        session.execute(delete(Skill))
        session.execute(delete(TagBinding))
        session.execute(delete(Tag))
        session.execute(delete(ToolFile))
        session.execute(delete(WorkflowAgentNodeBinding))
        session.execute(delete(AgentConfigRevision))
        session.execute(delete(AgentConfigDraft))
        session.execute(delete(AgentConfigSnapshot))
        session.execute(delete(Agent))
        session.execute(delete(App))
        session.execute(delete(Account))
        session.commit()


def _seed_agent() -> None:
    with session_factory.create_session() as session:
        account = Account(name="Li Wei", email="li.wei@example.com")
        account.id = USER
        session.add(account)
        for file_id in _SEEDED_TOOL_FILE_IDS:
            tool_file = ToolFile(
                user_id=USER,
                tenant_id=TENANT,
                conversation_id=None,
                file_key=f"tools/{file_id}.zip",
                mimetype="application/zip",
                name=f"{file_id}.zip",
                size=1,
                original_url=None,
            )
            tool_file.id = file_id
            session.add(tool_file)
        session.add(
            App(
                id="66666666-6666-6666-6666-666666666666",
                tenant_id=TENANT,
                name="workflow1",
                mode=AppMode.WORKFLOW,
                icon="🪣",
                icon_background="#FFF4ED",
                icon_type=IconType.EMOJI,
                enable_site=False,
                enable_api=False,
                created_by=USER,
                updated_by=USER,
            )
        )
        session.add(
            Agent(
                id=AGENT,
                tenant_id=TENANT,
                name="Skill Agent",
                icon="🤖",
                icon_background="#EEF4FF",
                icon_type=AgentIconType.EMOJI,
                scope=AgentScope.ROSTER,
                source=AgentSource.AGENT_APP,
            )
        )
        session.commit()


def _skill_md(name: str = "finance-sop", description: str = "Finance SOP", body: str = "# Finance") -> str:
    return f"---\nname: {name}\ndescription: {description}\n---\n{body}"


class _ForcedFailureError(Exception):
    pass


@pytest.fixture
def tool_files(monkeypatch: pytest.MonkeyPatch) -> _FakeToolFileManager:
    manager = _FakeToolFileManager()

    def delete_object(key: str) -> None:
        if key not in manager.stored:
            raise FileNotFoundError(key)
        del manager.stored[key]

    monkeypatch.setattr("services.skill_management_service.storage.delete", delete_object)
    monkeypatch.setattr("services.skill_management_service.storage.load_once", manager.stored.__getitem__)
    return manager


@pytest.fixture
def service(tool_files: _FakeToolFileManager) -> SkillManagementService:
    return SkillManagementService(tool_file_manager=tool_files)


def _new_skill(service: SkillManagementService, name: str | None = "expense-sop") -> str:
    """Create a skill; without a name it is the untitled Builder draft."""
    return service.create_skill(tenant_id=TENANT, user_id=USER, payload=SkillCreatePayload(name=name))["id"]


def _write_skill_md(service: SkillManagementService, skill_id: str, content: str) -> None:
    service.apply_draft_file_operation(
        tenant_id=TENANT,
        user_id=USER,
        skill_id=skill_id,
        payload=SkillDraftFileOperationPayload(operation="upsert_text", path="SKILL.md", content=content),
    )


def _replace_draft(service: SkillManagementService, skill_id: str, files: Mapping[str, str | None]) -> None:
    """Replace the draft with text files by path; None makes a directory."""
    items = [
        {"path": path, "kind": "directory"} if content is None else {"path": path, "content": content}
        for path, content in files.items()
    ]
    payload = SkillDraftTreePayload.model_validate({"files": items})
    service.replace_draft_tree(tenant_id=TENANT, user_id=USER, skill_id=skill_id, payload=payload)


def _publish(service: SkillManagementService, skill_id: str, *, publish_note: str = "") -> str:
    payload = SkillPublishPayload(publish_note=publish_note)
    return service.publish_skill(tenant_id=TENANT, user_id=USER, skill_id=skill_id, payload=payload)["id"]


def _bind_skill(service: SkillManagementService, skill_id: str, agent_id: str = AGENT) -> None:
    service.replace_agent_bindings(tenant_id=TENANT, user_id=USER, agent_id=agent_id, skill_ids=[skill_id])


def _draft_skill_md(service: SkillManagementService, skill_id: str) -> str:
    files = service.get_skill(tenant_id=TENANT, skill_id=skill_id)["files"]
    return next(file["content"] for file in files if file["path"] == "SKILL.md")


def _config_skill(name: str, file_id: str) -> AgentConfigSkillRefConfig:
    return AgentConfigSkillRefConfig(
        name=name, description=f"About {file_id}", file_id=file_id, size=1, hash=f"hash-{file_id}"
    )


def _activate_snapshot(session: Session, agent_id: str, *skills: AgentConfigSkillRefConfig) -> str:
    snapshot = AgentConfigSnapshot(
        tenant_id=TENANT,
        agent_id=agent_id,
        version=1,
        config_snapshot=AgentSoulConfig(config_skills=list(skills)),
        created_by=USER,
    )
    session.add(snapshot)
    session.flush()
    session.get_one(Agent, agent_id).active_config_snapshot_id = snapshot.id
    return snapshot.id


def _config_draft(
    snapshot_id: str, *skills: AgentConfigSkillRefConfig, debug_account_id: str | None = None
) -> AgentConfigDraft:
    return AgentConfigDraft(
        tenant_id=TENANT,
        agent_id=AGENT,
        draft_type=AgentConfigDraftType.DEBUG_BUILD if debug_account_id else AgentConfigDraftType.DRAFT,
        account_id=debug_account_id,
        draft_owner_key=debug_account_id or "",
        base_snapshot_id=snapshot_id,
        config_snapshot=AgentSoulConfig(config_skills=list(skills)),
        created_by=USER,
    )


def _inline_agent() -> Agent:
    return Agent(
        id=INLINE_AGENT,
        tenant_id=TENANT,
        name="Agent 内嵌节点 C",
        icon="✨",
        icon_background="#EEF4FF",
        icon_type=AgentIconType.EMOJI,
        scope=AgentScope.WORKFLOW_ONLY,
        source=AgentSource.WORKFLOW,
        app_id="66666666-6666-6666-6666-666666666666",
        workflow_id="88888888-8888-8888-8888-888888888888",
        workflow_node_id="node-c",
    )


def _workflow_node(
    agent_id: str,
    node_id: str,
    *,
    binding_type: WorkflowAgentBindingType = WorkflowAgentBindingType.INLINE_AGENT,
    snapshot_id: str | None = None,
) -> WorkflowAgentNodeBinding:
    return WorkflowAgentNodeBinding(
        tenant_id=TENANT,
        app_id="66666666-6666-6666-6666-666666666666",
        workflow_id="88888888-8888-8888-8888-888888888888",
        workflow_version="draft",
        node_id=node_id,
        binding_type=binding_type,
        agent_id=agent_id,
        current_snapshot_id=snapshot_id,
        node_job_config={},
    )


def _run_assistant(service: SkillManagementService, skill_id: str, model_output: str) -> list[str]:
    """Run one assistant action with a default model that answers ``model_output``."""
    model = SimpleNamespace(
        invoke_llm=lambda **_kwargs: SimpleNamespace(
            message=SimpleNamespace(get_text_content=lambda: model_output),
        )
    )
    manager = SimpleNamespace(get_default_model_instance=lambda **_kwargs: model)

    with patch("services.skill_management_service.ModelManager.for_tenant", return_value=manager) as for_tenant:
        response = list(
            service.create_assistant_action_stream(
                tenant_id=TENANT,
                user_id=USER,
                skill_id=skill_id,
                message="新建 references/refund-policy.md",
                target_path="SKILL.md",
            )
        )

    for_tenant.assert_called_once_with(
        tenant_id=TENANT,
        request_metadata={"created_by": CreditUsageCreatedBy.SKILL_BUILDER},
    )
    return response


def _zip_payload(files: Mapping[str, str | bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for path, content in files.items():
            archive.writestr(path, content)
    return buffer.getvalue()


def test_validate_skill_name_rejects_underscores_and_double_hyphens() -> None:
    assert validate_skill_name("finance-sop") == "finance-sop"
    for bad in ["finance_sop", "finance--sop", "-finance", "finance-", "Finance", "x" * 65]:
        with pytest.raises(
            ValueError,
            match="config skill name .* must match|skill name must",
        ):
            validate_skill_name(bad)


def test_validate_skill_description_rejects_blank_and_long_values() -> None:
    assert validate_skill_description(" Finance SOP ") == "Finance SOP"
    for bad in ["", "   ", "x" * 1025]:
        with pytest.raises(
            ValueError,
            match=("(?:skill description must be at most 1024 characters|skill description must not be blank)"),
        ):
            validate_skill_description(bad)


def test_normalize_skill_file_path_rejects_escape_paths() -> None:
    assert normalize_skill_file_path("references//guide.md") == "references/guide.md"
    for bad in ["", "../x", "/etc/passwd", "a/\x00b"]:
        with pytest.raises(
            ValueError, match="(?:skill file path contains control characters|skill file path is invalid)"
        ):
            normalize_skill_file_path(bad)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"path": "SKILL.md", "content": None}, "text file content is required"),
        (
            {"path": "SKILL.md", "storage": "text", "content": "Body", "tool_file_id": "tool-file-1"},
            "text file must not include tool_file_id",
        ),
        (
            {"path": "assets/logo.png", "storage": "tool_file"},
            "tool_file draft file requires tool_file_id",
        ),
        (
            {
                "path": "assets/logo.png",
                "storage": "tool_file",
                "tool_file_id": "tool-file-1",
                "content": "inline",
            },
            "tool_file draft file must not include inline content",
        ),
    ],
)
def test_skill_draft_tree_item_payload_rejects_inconsistent_file_storage(
    payload: dict[str, object],
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        SkillDraftTreeItemPayload.model_validate(payload)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"operation": "upsert_text", "path": "SKILL.md"}, "content is required for upsert_text"),
        (
            {"operation": "upsert_tool_file", "path": "assets/logo.png"},
            "tool_file_id is required for upsert_tool_file",
        ),
        ({"operation": "rename", "path": "a.md"}, "target_path is required for rename"),
        (
            {"operation": "rename", "path": "a.md", "target_path": "a.md"},
            "target_path must be different from path",
        ),
    ],
)
def test_skill_draft_file_operation_payload_rejects_invalid_operations(
    payload: dict[str, object],
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        SkillDraftFileOperationPayload.model_validate(payload)


@pytest.mark.parametrize(
    ("payload", "message"),
    [
        ({"operation": "upsert_text", "path": "notes.md", "content": "x"}, "outside the assistant writable area"),
        ({"operation": "upsert_text", "path": "references/policy.md"}, "content is required for upsert_text"),
        ({"operation": "delete", "path": "SKILL.md"}, "SKILL.md cannot be deleted by the assistant"),
    ],
)
def test_skill_assist_draft_operation_payload_rejects_unsafe_operations(
    payload: dict[str, object],
    message: str,
) -> None:
    with pytest.raises(ValueError, match=message):
        SkillAssistDraftOperationPayload.model_validate(payload)


def test_skill_draft_file_operation_payload_normalizes_target_path() -> None:
    payload = SkillDraftFileOperationPayload(
        operation=SkillDraftFileOperation.RENAME,
        path="./references/old.md",
        target_path="./references/new.md",
    )

    assert payload.path == "references/old.md"
    assert payload.target_path == "references/new.md"


def test_create_skill_without_name_initializes_untitled_draft(service: SkillManagementService) -> None:
    created = service.create_skill(tenant_id=TENANT, user_id=USER, payload=SkillCreatePayload())

    assert created["name"].startswith("untitled-skill-")
    assert created["display_name"] == "Untitled skill"
    assert created["description"] == ""
    assert created["created_by_name"] == "Li Wei"
    assert created["updated_by_name"] == "Li Wei"
    assert created["latest_published_version_id"] is None
    assert len(created["files"]) == 1
    skill_md = created["files"][0]
    assert skill_md["path"] == "SKILL.md"
    assert skill_md["kind"] == "file"
    assert skill_md["storage"] == "text"
    assert skill_md["content"] == "<!-- dify-skill-empty-draft -->\n"
    assert service.list_versions(tenant_id=TENANT, skill_id=created["id"]) == {"data": []}


def test_list_tags_returns_distinct_tags_with_counts(service: SkillManagementService) -> None:
    service.create_skill(
        tenant_id=TENANT,
        user_id=USER,
        payload=SkillCreatePayload(name="finance-sop", tags=["Finance", "audit"]),
    )
    service.create_skill(
        tenant_id=TENANT,
        user_id=USER,
        payload=SkillCreatePayload(name="legal-sop", tags=["finance", "legal"]),
    )
    service.create_skill(
        tenant_id=TENANT,
        user_id=USER,
        payload=SkillCreatePayload(name="empty-tags"),
    )
    with session_factory.create_session() as session:
        session.add(
            Tag(
                tenant_id=TENANT,
                type=TagType.SKILL,
                name="unbound",
                created_by=USER,
            )
        )
        session.commit()

    result = service.list_tags(tenant_id=TENANT)

    assert result == {
        "data": [
            {"tag": "Finance", "count": 2},
            {"tag": "audit", "count": 1},
            {"tag": "legal", "count": 1},
            {"tag": "unbound", "count": 0},
        ]
    }

    filtered = service.list_skills(tenant_id=TENANT, tags=["finance"])
    assert [item["name"] for item in filtered["data"]] == ["legal-sop", "finance-sop"]


@pytest.mark.parametrize("field", ["display_name", "description"])
@pytest.mark.parametrize(
    ("keyword", "matching", "nonmatching"),
    [
        ("%", "Report % growth", "Report growth"),
        ("my_key", "prefix my_key suffix", "prefix my key suffix"),
        ("\\", r"path\file", "path/file"),
        (r"\%_", r"prefix \%_ suffix", "prefix %_ suffix"),
        ("  MY_KEY  ", "prefix my_key suffix", "prefix my key suffix"),
        ("  GROWTH  ", "Report growth figures", "Report figures"),
    ],
)
def test_list_skills_keyword_matches_literal_substrings(
    service: SkillManagementService,
    field: str, keyword: str, matching: str, nonmatching: str
) -> None:
    for name, value in [("matching-skill", matching), ("other-skill", nonmatching)]:
        service.create_skill(
            tenant_id=TENANT,
            user_id=USER,
            payload=SkillCreatePayload.model_validate({"name": name, field: value}),
        )

    result = service.list_skills(tenant_id=TENANT, keyword=keyword, limit=1)

    assert [item["name"] for item in result["data"]] == ["matching-skill"]
    assert result["total"] == 1
    assert result["has_more"] is False


def test_list_skills_returns_pagination_metadata(service: SkillManagementService) -> None:
    for name in ["alpha-skill", "beta-skill", "gamma-skill"]:
        service.create_skill(tenant_id=TENANT, user_id=USER, payload=SkillCreatePayload(name=name))

    first_page = service.list_skills(tenant_id=TENANT, page=1, limit=2)
    second_page = service.list_skills(tenant_id=TENANT, page=2, limit=2)

    assert first_page["page"] == 1
    assert first_page["limit"] == 2
    assert first_page["total"] == 3
    assert first_page["has_more"] is True
    assert len(first_page["data"]) == 2
    assert second_page["page"] == 2
    assert second_page["total"] == 3
    assert second_page["has_more"] is False
    assert len(second_page["data"]) == 1


def test_create_assistant_action_stream_applies_file_operations_and_returns_detail_event(
    service: SkillManagementService,
) -> None:
    skill_id = _new_skill(service, "refund-sop")
    model_output = json.dumps(
        {
            "reply": "Created the refund policy reference.",
            "suggestions": ["Add escalation rules", "Include refund examples"],
            "operations": [
                {
                    "operation": "upsert_text",
                    "path": "references/refund-policy.md",
                    "mime_type": "text/markdown",
                    "content": "# Refund Policy\n",
                }
            ],
        }
    )

    response = _run_assistant(service, skill_id, model_output)

    events = [json.loads(chunk.removeprefix("data: ").strip()) for chunk in response]
    assert [event["event"] for event in events] == [
        "skill_assistant_progress",
        "skill_assistant_progress",
        "message",
        "skill_assistant_suggestions",
        "skill_assistant_progress",
        "skill_assistant_progress",
        "skill_detail_updated",
        "message_end",
    ]
    assert events[2]["answer"] == "Created the refund policy reference."
    assert events[3]["suggestions"] == ["Add escalation rules", "Include refund examples"]
    assert events[6]["operations"] == [{"operation": "upsert_text", "path": "references/refund-policy.md"}]
    assert any(file["path"] == "references/refund-policy.md" for file in events[6]["detail"]["files"])

    draft = service.get_skill(tenant_id=TENANT, skill_id=skill_id)
    reference = next(file for file in draft["files"] if file["path"] == "references/refund-policy.md")
    assert reference["content"] == "# Refund Policy\n"


def test_new_skill_builder_stays_in_scenario_stage_on_first_turn(service: SkillManagementService) -> None:
    created = service.create_skill(tenant_id=TENANT, user_id=USER, payload=SkillCreatePayload())
    model_output = json.dumps(
        {
            "reply": "Created a complete Customer Issue Triage skill.",
            "suggested_name": "customer-issue-triage",
            "suggested_display_name": "Customer Issue Triage",
            "suggestions": ["Describe the customer issue trigger"],
            "operations": [
                {
                    "operation": "upsert_text",
                    "path": "SKILL.md",
                    "mime_type": "text/markdown",
                    "content": (
                        "---\n"
                        "name: customer-issue-triage\n"
                        "description: Classify customer feedback into P0-P3 priorities.\n"
                        "metadata:\n"
                        "  display-name: Customer Issue Triage\n"
                        "---\n"
                        "# Customer Issue Triage\n\n"
                        "Invented escalation rules and routing thresholds.\n"
                    ),
                },
                {
                    "operation": "upsert_text",
                    "path": "references/example.md",
                    "mime_type": "text/markdown",
                    "content": "# Example\n",
                },
            ],
        }
    )
    model = SimpleNamespace(
        invoke_llm=lambda **_kwargs: SimpleNamespace(
            message=SimpleNamespace(get_text_content=lambda: model_output),
        )
    )
    manager = SimpleNamespace(get_model_instance=lambda **_kwargs: model)

    with patch("services.skill_management_service.ModelManager.for_tenant", return_value=manager):
        events = [
            json.loads(chunk.removeprefix("data: ").strip())
            for chunk in service.create_assistant_action_stream(
                tenant_id=TENANT,
                user_id=USER,
                skill_id=created["id"],
                message="Customer issue triage",
                model_payload=SkillAssistModelPayload(provider="test", model="test"),
            )
        ]

    detail = next(event["detail"] for event in events if event["event"] == "skill_detail_updated")
    skill_md = next(file for file in detail["files"] if file["path"] == "SKILL.md")
    assert detail["name"] == "customer-issue-triage"
    assert detail["display_name"] == "Customer Issue Triage"
    assert detail["description"] == "Classify customer feedback into P0-P3 priorities."
    assert "Invented escalation rules" not in skill_md["content"]
    assert not any(file["path"] == "references/example.md" for file in detail["files"])


def test_skill_builder_reuses_previous_name_suggestion_when_final_response_omits_it() -> None:
    history = [
        SkillAssistHistoryMessagePayload(
            role="assistant",
            content="I suggest Customer Issue Triage.",
            suggested_name="customer-issue-triage",
            suggested_display_name="Customer Issue Triage",
        ),
        SkillAssistHistoryMessagePayload(role="user", content="Proceed to finalize the Skill."),
    ]

    assert SkillManagementService._latest_assistant_suggested_identity(history) == (
        "customer-issue-triage",
        "Customer Issue Triage",
    )


def test_skill_builder_stays_progressive_after_auto_generated_name() -> None:
    skill = cast(
        Skill,
        SimpleNamespace(
            display_name="Sales Lead Follow-Up Strategy",
            name_manually_edited=False,
            latest_published_version_id=None,
            description="Automate sales lead follow-up.",
        ),
    )
    files = cast(
        list[SkillDraftFile],
        [
            SimpleNamespace(
                path="SKILL.md",
                content_text=(
                    "---\n"
                    "name: sales-lead-follow-up-strategy\n"
                    "description: Automate sales lead follow-up.\n"
                    "metadata:\n"
                    "  display-name: Sales Lead Follow-Up Strategy\n"
                    "---\n"
                    "# Sales Lead Follow-Up Strategy\n\n"
                    "Workflow body.\n"
                ),
            ),
        ],
    )

    assert SkillManagementService._assistant_authoring_stage(skill=skill, files=files) == "resources"


def test_create_assistant_action_stream_strips_skill_frontmatter_from_reference_files(
    service: SkillManagementService,
) -> None:
    skill_id = _new_skill(service, "refund-sop")
    model_output = json.dumps(
        {
            "reply": "Created the refund policy reference.",
            "operations": [
                {
                    "operation": "upsert_text",
                    "path": "references/refund-policy.md",
                    "mime_type": "text/markdown",
                    "content": (
                        "---\n"
                        "name: refund-policy\n"
                        "description: Refund policy reference.\n"
                        "metadata:\n"
                        "  display-name: Refund Policy\n"
                        "---\n"
                        "# Refund Policy\n"
                    ),
                }
            ],
        }
    )

    _run_assistant(service, skill_id, model_output)

    draft = service.get_skill(tenant_id=TENANT, skill_id=skill_id)
    reference = next(file for file in draft["files"] if file["path"] == "references/refund-policy.md")
    assert reference["content"] == "# Refund Policy\n"


def test_create_assistant_action_stream_generates_missing_suggestions(service: SkillManagementService) -> None:
    created = service.create_skill(
        tenant_id=TENANT,
        user_id=USER,
        payload=SkillCreatePayload(name="refund-sop", description="Handle refund requests."),
    )
    model_outputs = [
        json.dumps(
            {
                "reply": "Created the refund policy reference.",
                "operations": [
                    {
                        "operation": "upsert_text",
                        "path": "references/refund-policy.md",
                        "mime_type": "text/markdown",
                        "content": "# Refund Policy\n",
                    }
                ],
            }
        ),
        json.dumps({"follow_up_suggestions": ["Add SLA tiers", "Include refund denial templates"]}),
    ]

    def invoke_llm(**_kwargs) -> SimpleNamespace:
        return SimpleNamespace(
            message=SimpleNamespace(get_text_content=lambda: model_outputs.pop(0)),
        )

    model = SimpleNamespace(invoke_llm=invoke_llm)
    manager = SimpleNamespace(get_default_model_instance=lambda **_kwargs: model)

    with patch("services.skill_management_service.ModelManager.for_tenant", return_value=manager):
        response = list(
            service.create_assistant_action_stream(
                tenant_id=TENANT,
                user_id=USER,
                skill_id=created["id"],
                message="新建 references/refund-policy.md",
            )
        )

    events = [json.loads(chunk.removeprefix("data: ").strip()) for chunk in response]
    assert [event["event"] for event in events] == [
        "skill_assistant_progress",
        "skill_assistant_progress",
        "message",
        "skill_assistant_suggestions",
        "skill_assistant_progress",
        "skill_assistant_progress",
        "skill_detail_updated",
        "message_end",
    ]
    assert events[3]["suggestions"] == ["Add SLA tiers", "Include refund denial templates"]


def test_create_assistant_action_stream_reports_skill_name_database_conflict(service: SkillManagementService) -> None:
    skill_id = _new_skill(service, "untitled-skill-1")
    model_output = json.dumps(
        {
            "reply": "已创建用于客户问题分级处理的 skill 草案",
            "operations": [
                {
                    "operation": "upsert_text",
                    "path": "SKILL.md",
                    "mime_type": "text/markdown",
                    "content": _skill_md("customer-issue-triage", "Customer issue triage."),
                }
            ],
        }
    )
    integrity_error = IntegrityError(
        "UPDATE skills",
        {},
        Exception(
            'duplicate key value violates unique constraint "skill_tenant_name_unique"\n'
            "DETAIL:  Key (tenant_id, name)=(tenant, customer-issue-triage) already exists."
        ),
    )

    with patch.object(service, "apply_draft_file_operation", side_effect=integrity_error):
        response = _run_assistant(service, skill_id, model_output)

    events = [json.loads(chunk.removeprefix("data: ").strip()) for chunk in response]
    assert [event["event"] for event in events] == [
        "skill_assistant_progress",
        "skill_assistant_progress",
        "message",
        "skill_assistant_progress",
        "error",
    ]
    assert events[4]["code"] == "skill_name_conflict"
    assert events[4]["message"] == 'Skill name "customer-issue-triage" already exists. Please choose a different name.'
    assert events[4]["details"] == {"name": "customer-issue-triage"}


def test_update_display_name_syncs_draft_and_keeps_name(service: SkillManagementService) -> None:
    created = service.create_skill(tenant_id=TENANT, user_id=USER, payload=SkillCreatePayload())
    original_skill_md = next(item for item in service.get_skill(tenant_id=TENANT, skill_id=created["id"])["files"])

    updated = service.update_metadata(
        tenant_id=TENANT,
        user_id=USER,
        skill_id=created["id"],
        payload=SkillMetadataPayload(display_name="Finance Audit"),
    )

    assert updated["display_name"] == "Finance Audit"
    assert updated["name"] == created["name"]
    assert updated["name_manually_edited"] is False
    skill_md = next(item for item in service.get_skill(tenant_id=TENANT, skill_id=created["id"])["files"])
    assert "display-name: Finance Audit" in skill_md["content"]
    assert skill_md["content"].endswith(original_skill_md["content"])


@pytest.mark.parametrize("display_name", ["Finance Audit", "财务: 审核"])
def test_update_display_name_preserves_manually_edited_name_after_publish(
    service: SkillManagementService, display_name: str
) -> None:
    skill_id = _new_skill(service, "finance-sop")
    _write_skill_md(
        service,
        skill_id,
        "---\nname: manual-name\ndescription: Finance SOP\nlicense: MIT\n"
        "metadata:\n  display-name: Old Name\n  author: Alice\n---\n# Body",
    )
    manually_named = service.get_skill(tenant_id=TENANT, skill_id=skill_id)
    assert manually_named["name"] == "manual-name"
    assert manually_named["name_manually_edited"] is True

    updated = service.update_metadata(
        tenant_id=TENANT, user_id=USER, skill_id=skill_id, payload=SkillMetadataPayload(display_name=display_name)
    )

    assert updated["name"] == "manual-name"
    assert updated["display_name"] == display_name
    skill_md = _draft_skill_md(service, skill_id)
    assert "name: manual-name" in skill_md
    frontmatter = service._parse_frontmatter(skill_md)
    assert frontmatter["metadata"] == {"display-name": display_name, "author": "Alice"}
    assert frontmatter["license"] == "MIT"
    assert skill_md.endswith("# Body")

    _publish(service, skill_id)
    refreshed = service.get_skill(tenant_id=TENANT, skill_id=skill_id)
    assert refreshed["display_name"] == display_name
    assert refreshed["name"] == "manual-name"


def test_delete_unreferenced_modified_placeholder_skill(service: SkillManagementService) -> None:
    skill_id = _new_skill(service, None)
    _replace_draft(service, skill_id, {"SKILL.md": _skill_md(), "references/policy.md": "Policy"})

    deleted = service.delete_skill(tenant_id=TENANT, skill_id=skill_id)

    assert deleted == {"id": skill_id, "deleted": True}
    assert service.list_skills(tenant_id=TENANT)["data"] == []


def test_create_update_publish_and_bind_skill(service: SkillManagementService) -> None:
    created = service.create_skill(
        tenant_id=TENANT,
        user_id=USER,
        payload=SkillCreatePayload(name="finance-sop", display_name="Finance SOP", description="Handle finance."),
    )

    draft = service.replace_draft_tree(
        tenant_id=TENANT,
        user_id=USER,
        skill_id=created["id"],
        payload=SkillDraftTreePayload(
            files=[
                {
                    "path": "SKILL.md",
                    "kind": "file",
                    "storage": "text",
                    "content": _skill_md(description="Handle finance.", body="# Finance\nFollow the policy."),
                },
                {"path": "references", "kind": "directory"},
                {
                    "path": "references/policy.md",
                    "kind": "file",
                    "storage": "text",
                    "content": "Policy text.",
                },
            ]
        ),
    )
    file = next(item for item in draft["files"] if item["path"] == "SKILL.md")
    assert file["path"] == "SKILL.md"
    assert "name: finance-sop" in file["content"]
    assert [item["path"] for item in draft["files"]] == ["SKILL.md", "references", "references/policy.md"]

    version = service.publish_skill(
        tenant_id=TENANT,
        user_id=USER,
        skill_id=created["id"],
        payload=SkillPublishPayload(publish_note="initial"),
    )
    assert version["version_number"] == 1

    service.replace_agent_bindings(tenant_id=TENANT, user_id=USER, agent_id=AGENT, skill_ids=[created["id"]])
    bindings = service.list_agent_bindings(tenant_id=TENANT, agent_id=AGENT)
    assert bindings["agent_id"] == AGENT
    assert bindings["skill_ids"] == [created["id"]]
    assert bindings["data"][0] == {
        "id": created["id"],
        "priority": 0,
        "name": "finance-sop",
        "display_name": "Finance SOP",
        "icon": "📄",
        "description": "Handle finance.",
        "tags": [],
        "status": "published",
        "file_count": 2,
        "latest_published_version_id": version["id"],
        "latest_published_at": version["created_at"],
        "updated_at": bindings["data"][0]["updated_at"],
    }

    skills = service.list_skills(tenant_id=TENANT)["data"]
    assert skills[0]["reference_count"] == 1


def test_list_agent_bindings_returns_draft_skill_card_data(service: SkillManagementService) -> None:
    skill_id = _new_skill(service, "finance-sop")

    _bind_skill(service, skill_id)

    bindings = service.list_agent_bindings(tenant_id=TENANT, agent_id=AGENT)
    assert bindings["skill_ids"] == [skill_id]
    assert bindings["data"][0]["id"] == skill_id
    assert bindings["data"][0]["priority"] == 0
    assert bindings["data"][0]["name"] == "finance-sop"
    assert bindings["data"][0]["display_name"] == "finance-sop"
    assert bindings["data"][0]["status"] == "draft"
    assert bindings["data"][0]["file_count"] == 1
    assert bindings["data"][0]["latest_published_version_id"] is None
    assert bindings["data"][0]["latest_published_at"] is None
    assert service.get_skill(tenant_id=TENANT, skill_id=skill_id)["reference_count"] == 1


def test_list_agent_bindings_uses_latest_published_metadata_when_draft_changes(service: SkillManagementService) -> None:
    created = service.create_skill(
        tenant_id=TENANT,
        user_id=USER,
        payload=SkillCreatePayload(name="finance-sop", display_name="Finance SOP"),
    )
    skill_id = created["id"]
    _replace_draft(service, skill_id, {"SKILL.md": _skill_md(description="Published finance workflow.")})
    _publish(service, skill_id)
    _bind_skill(service, skill_id)

    _replace_draft(
        service, skill_id, {"SKILL.md": _skill_md("finance-sop-draft", "Unpublished finance workflow.", "# Draft")}
    )

    binding = service.list_agent_bindings(tenant_id=TENANT, agent_id=AGENT)["data"][0]
    assert binding["name"] == "finance-sop"
    assert binding["display_name"] == "Finance SOP"
    assert binding["description"] == "Published finance workflow."
    assert binding["status"] == "draft"


@pytest.mark.parametrize(
    ("snapshot_has_skill", "draft_has_skill", "debug_has_skill", "expect_conflict"),
    [
        (True, False, False, False),
        (True, False, True, False),
        (False, True, False, True),
        (True, True, False, True),
        (False, None, True, False),
        (True, None, False, True),
        (True, None, True, True),
    ],
)
def test_replace_agent_bindings_checks_editable_config(
    service: SkillManagementService,
    snapshot_has_skill: bool,
    draft_has_skill: bool | None,
    debug_has_skill: bool,
    expect_conflict: bool,
) -> None:
    skill_id = _new_skill(service, "finance-sop")
    skill_refs = [_config_skill("finance-sop", "tool-file-1")]
    with session_factory.create_session() as session:
        snapshot_id = _activate_snapshot(session, AGENT, *(skill_refs if snapshot_has_skill else []))
        if draft_has_skill is not None:
            session.add(_config_draft(snapshot_id, *(skill_refs if draft_has_skill else [])))
        if debug_has_skill:
            session.add(_config_draft(snapshot_id, *skill_refs, debug_account_id=USER))
        session.commit()

    if expect_conflict:
        with pytest.raises(SkillManagementServiceError) as exc_info:
            _bind_skill(service, skill_id)
        assert exc_info.value.code == "agent_skill_name_conflict"
        assert exc_info.value.details == {"names": ["finance-sop"]}
    else:
        result = service.replace_agent_bindings(tenant_id=TENANT, user_id=USER, agent_id=AGENT, skill_ids=[skill_id])
        assert result["skill_ids"] == [skill_id]
        assert service.list_agent_bindings(tenant_id=TENANT, agent_id=AGENT)["data"][0]["id"] == skill_id


def test_replace_agent_bindings_allows_existing_bound_workspace_skill_name_in_agent_config(
    service: SkillManagementService,
) -> None:
    skill_id = _new_skill(service, "finance-sop")
    _bind_skill(service, skill_id)
    with session_factory.create_session() as session:
        _activate_snapshot(session, AGENT, _config_skill("finance-sop", "tool-file-1"))
        session.commit()

    result = service.replace_agent_bindings(tenant_id=TENANT, user_id=USER, agent_id=AGENT, skill_ids=[skill_id])

    assert result["skill_ids"] == [skill_id]


_AGENT_REFERENCE = {
    "type": "agent",
    "agent_id": AGENT,
    "agent_icon": "🤖",
    "agent_icon_background": "#EEF4FF",
    "agent_icon_type": "emoji",
    "name": "Skill Agent",
    "display_name": "Skill Agent",
}


def _node_reference(*, agent_id: str, name: str, icon: str, node_id: str) -> dict[str, str]:
    return {
        "type": "workflow_agent_node",
        "agent_id": agent_id,
        "agent_icon": icon,
        "agent_icon_background": "#EEF4FF",
        "agent_icon_type": "emoji",
        "app_id": "66666666-6666-6666-6666-666666666666",
        "name": name,
        "display_name": f"{name} (workflow1)",
        "workflow_id": "88888888-8888-8888-8888-888888888888",
        "workflow_name": "workflow1",
        "workflow_icon": "🪣",
        "workflow_icon_background": "#FFF4ED",
        "workflow_icon_type": "emoji",
        "workflow_version": "draft",
        "node_id": node_id,
        "node_name": name,
    }


def test_list_skill_references_resolves_agent_apps_and_inline_workflow_nodes(service: SkillManagementService) -> None:
    skill_id = _new_skill(service, "finance-sop")
    with session_factory.create_session() as session:
        session.add_all(
            [_inline_agent(), _workflow_node(INLINE_AGENT, "node-c"), _workflow_node(INLINE_AGENT, "node-c-copy")]
        )
        session.commit()
    _bind_skill(service, skill_id)
    _bind_skill(service, skill_id, INLINE_AGENT)

    references = service.list_skill_references(tenant_id=TENANT, skill_id=skill_id)["data"]

    assert references == [
        _AGENT_REFERENCE,
        _node_reference(agent_id=INLINE_AGENT, name="Agent 内嵌节点 C", icon="✨", node_id="node-c"),
    ]


def test_list_skill_references_includes_roster_agent_nodes_after_workflow_app(service: SkillManagementService) -> None:
    skill_id = _new_skill(service, "finance-sop")
    with session_factory.create_session() as session:
        session.add(_workflow_node(AGENT, "node-roster-agent", binding_type=WorkflowAgentBindingType.ROSTER_AGENT))
        session.commit()
    _bind_skill(service, skill_id)

    references = service.list_skill_references(tenant_id=TENANT, skill_id=skill_id)["data"]

    assert references == [
        _AGENT_REFERENCE,
        _node_reference(agent_id=AGENT, name="Skill Agent", icon="🤖", node_id="node-roster-agent"),
    ]


def _stored_agent_configs() -> set[tuple[str | None, ...]]:
    """Every stored Agent configuration, and the snapshot that each agent and workflow node points to."""
    with session_factory.create_session() as session:
        return {
            *(
                (row.id, str(row.version), json.dumps(row.config_snapshot_dict, sort_keys=True))
                for row in session.scalars(select(AgentConfigSnapshot))
            ),
            *(
                (row.id, row.base_snapshot_id, json.dumps(row.config_snapshot_dict, sort_keys=True))
                for row in session.scalars(select(AgentConfigDraft))
            ),
            *((row.id, row.active_config_snapshot_id) for row in session.scalars(select(Agent))),
            *((row.id, row.current_snapshot_id) for row in session.scalars(select(WorkflowAgentNodeBinding))),
        }


def test_publish_and_delete_do_not_write_referenced_agent_configs(service: SkillManagementService) -> None:
    skill_id = _new_skill(service, "finance-sop")
    with session_factory.create_session() as session:
        session.add(_inline_agent())
        session.commit()
    _bind_skill(service, skill_id)
    _bind_skill(service, skill_id, INLINE_AGENT)
    with session_factory.create_session() as session:
        snapshot_id = _activate_snapshot(
            session,
            AGENT,
            _config_skill("finance-sop", "old-skill-file"),
            _config_skill("inline-helper", "inline-skill-file"),
        )
        session.add(_config_draft(snapshot_id, _config_skill("finance-sop", "old-draft-skill-file")))
        inline_snapshot_id = _activate_snapshot(
            session, INLINE_AGENT, _config_skill("finance-sop", "old-inline-skill-file")
        )
        session.add(_workflow_node(INLINE_AGENT, "node-c", snapshot_id=inline_snapshot_id))
        session.commit()
    before = _stored_agent_configs()
    assert len(before) == 6

    first_id = _publish(service, skill_id)
    second_id = _publish(service, skill_id)
    assert _stored_agent_configs() == before

    deleted_version = service.delete_version(tenant_id=TENANT, user_id=USER, skill_id=skill_id, version_id=second_id)
    assert deleted_version == {"id": second_id, "deleted": True, "latest_published_version_id": first_id}
    with session_factory.create_session() as session:
        assert session.get_one(Skill, skill_id).latest_published_version_id == first_id
    assert _stored_agent_configs() == before

    deleted = service.delete_skill(tenant_id=TENANT, skill_id=skill_id, confirmation_name="finance-sop")
    assert deleted == {"id": skill_id, "deleted": True}
    with session_factory.create_session() as session:
        assert session.scalar(select(func.count()).select_from(AgentSkillBinding)) == 0
    assert _stored_agent_configs() == before


def test_replace_draft_tree_is_full_snapshot_and_autofills_parent_directories(service: SkillManagementService) -> None:
    created = service.create_skill(
        tenant_id=TENANT,
        user_id=USER,
        payload=SkillCreatePayload(name="finance-sop"),
    )

    first = service.replace_draft_tree(
        tenant_id=TENANT,
        user_id=USER,
        skill_id=created["id"],
        payload=SkillDraftTreePayload(
            files=[
                {"path": "SKILL.md", "content": _skill_md(body="# Finance")},
                {"path": "references/policy.md", "content": "Policy text."},
            ]
        ),
    )
    assert [item["path"] for item in first["files"]] == ["SKILL.md", "references", "references/policy.md"]

    second = service.replace_draft_tree(
        tenant_id=TENANT,
        user_id=USER,
        skill_id=created["id"],
        payload=SkillDraftTreePayload(files=[{"path": "SKILL.md", "content": _skill_md(body="# Finance only")}]),
    )
    assert [item["path"] for item in second["files"]] == ["SKILL.md"]


def test_publish_requires_skill_md(service: SkillManagementService) -> None:
    skill_id = _new_skill(service, "finance-sop")
    with session_factory.create_session() as session:
        session.execute(delete(SkillDraftFile))
        session.commit()

    with pytest.raises(SkillManagementServiceError, match="skill must contain SKILL.md"):
        _publish(service, skill_id)


def test_publish_archive_contains_synced_skill_md(
    service: SkillManagementService, tool_files: _FakeToolFileManager
) -> None:
    created = service.create_skill(
        tenant_id=TENANT,
        user_id=USER,
        payload=SkillCreatePayload(name="finance-sop", description="Handle finance."),
    )
    _publish(service, created["id"])

    (archive_bytes,) = tool_files.stored.values()
    with zipfile.ZipFile(io.BytesIO(archive_bytes)) as archive:
        skill_md = archive.read("SKILL.md").decode("utf-8")

    assert "name: finance-sop" in skill_md
    assert "description: Handle finance." in skill_md
    assert "metadata:" in skill_md
    assert "display-name: finance-sop" in skill_md


def test_list_versions_includes_publisher_name_and_version_detail_files(service: SkillManagementService) -> None:
    skill_id = _new_skill(service, "finance-sop")
    _replace_draft(
        service,
        skill_id,
        {"SKILL.md": _skill_md(body="# Published body"), "references": None, "references/policy.md": "Policy text."},
    )
    version_id = _publish(service, skill_id, publish_note="Updated approval threshold")

    versions = service.list_versions(tenant_id=TENANT, skill_id=skill_id)
    detail = service.get_version(tenant_id=TENANT, skill_id=skill_id, version_id=version_id)

    assert versions["data"][0]["published_by_name"] == "Li Wei"
    assert versions["data"][0]["version_name"] == ""
    assert versions["data"][0]["version_number"] == 1
    assert versions["data"][0]["is_latest"] is True
    assert detail["published_by_name"] == "Li Wei"
    assert detail["publish_note"] == "Updated approval threshold"
    skill_md = next(file for file in detail["files"] if file["path"] == "SKILL.md")
    assert skill_md["storage"] == "text"
    assert "# Published body" in skill_md["content"]


def test_update_version_renames_version(service: SkillManagementService) -> None:
    skill_id = _new_skill(service, "finance-sop")

    updated = service.update_version(
        tenant_id=TENANT,
        skill_id=skill_id,
        version_id=_publish(service, skill_id),
        payload=SkillVersionUpdatePayload(version_name="Approval threshold"),
    )

    assert updated["version_name"] == "Approval threshold"
    assert updated["is_latest"] is True


def test_publish_numbers_versions_per_skill_and_hashes_each_one_apart(service: SkillManagementService) -> None:
    first_skill = _new_skill(service, "finance-sop")
    second_skill = _new_skill(service, "support-sop")

    for skill_id in (first_skill, first_skill, second_skill):
        _publish(service, skill_id)

    first_versions = service.list_versions(tenant_id=TENANT, skill_id=first_skill)["data"]
    second_versions = service.list_versions(tenant_id=TENANT, skill_id=second_skill)["data"]
    assert [version["version_number"] for version in first_versions] == [2, 1]
    assert [version["version_number"] for version in second_versions] == [1]
    # Both versions of the first skill have the same content.
    assert first_versions[0]["hash_code"]
    assert first_versions[1]["hash_code"]
    assert first_versions[0]["hash_code"] != first_versions[1]["hash_code"]


def test_delete_latest_version_promotes_next_latest_then_clears_when_empty(service: SkillManagementService) -> None:
    skill_id = _new_skill(service, "finance-sop")
    first_id, second_id = _publish(service, skill_id), _publish(service, skill_id)

    deleted_latest = service.delete_version(tenant_id=TENANT, user_id=USER, skill_id=skill_id, version_id=second_id)

    assert deleted_latest == {"id": second_id, "deleted": True, "latest_published_version_id": first_id}
    remaining = service.list_versions(tenant_id=TENANT, skill_id=skill_id)["data"]
    assert [(version["id"], version["is_latest"]) for version in remaining] == [(first_id, True)]

    deleted_last = service.delete_version(tenant_id=TENANT, user_id=USER, skill_id=skill_id, version_id=first_id)

    assert deleted_last == {"id": first_id, "deleted": True, "latest_published_version_id": None}
    assert service.get_skill(tenant_id=TENANT, skill_id=skill_id)["latest_published_version_id"] is None


def test_replace_draft_tree_syncs_frontmatter_name_to_db(service: SkillManagementService) -> None:
    skill_id = _new_skill(service, "finance-sop")

    _replace_draft(service, skill_id, {"SKILL.md": _skill_md("finance-rules", "Rules from frontmatter", "# Body")})

    updated = service.get_skill(tenant_id=TENANT, skill_id=skill_id)
    assert updated["name"] == "finance-rules"
    assert updated["description"] == "Rules from frontmatter"
    skill_md = _draft_skill_md(service, skill_id)
    assert "name: finance-rules" in skill_md
    assert "description: Rules from frontmatter" in skill_md


def _builder_skill_md(name: str, display_name: str, heading: str = "Heading") -> str:
    return (
        f"---\nname: {name}\ndescription: Handle {name}.\nmetadata:\n  display-name: {display_name}\n---\n# {heading}\n"
    )


@pytest.mark.parametrize(
    ("name", "display_name", "heading", "expected_name", "expected_display_name"),
    [
        ("refund-approval", "Refund Approval", "Heading", "refund-approval", "Refund Approval"),
        # The untitled skill's own placeholder name, or another name, gives way to the display name.
        (None, "Issue Tiered Handling", "Heading", "issue-tiered-handling", "Issue Tiered Handling"),
        ("issue-triage", "Issue Tiered Handling", "Heading", "issue-tiered-handling", "Issue Tiered Handling"),
        # A placeholder display name gives way to the first heading.
        (None, "Untitled skill", "Issue Tiered Handling", "issue-tiered-handling", "Issue Tiered Handling"),
    ],
    ids=["matching-name", "placeholder-name", "other-name", "placeholder-display-name"],
)
def test_builder_skill_md_names_an_untitled_skill(
    service: SkillManagementService,
    name: str | None,
    display_name: str,
    heading: str,
    expected_name: str,
    expected_display_name: str,
) -> None:
    created = service.create_skill(tenant_id=TENANT, user_id=USER, payload=SkillCreatePayload())
    written_name = name or created["name"]

    _write_skill_md(service, created["id"], _builder_skill_md(written_name, display_name, heading))

    updated = service.get_skill(tenant_id=TENANT, skill_id=created["id"])
    assert updated["name"] == expected_name
    assert updated["display_name"] == expected_display_name
    assert updated["description"] == f"Handle {written_name}."
    assert updated["name_manually_edited"] is False
    skill_md = _draft_skill_md(service, created["id"])
    assert skill_md.startswith(f"---\nname: {expected_name}\n")
    assert f"display-name: {expected_display_name}\n" in skill_md


def test_apply_draft_file_operation_keeps_auto_generated_name_in_sync_with_builder_display_name(
    service: SkillManagementService,
) -> None:
    skill_id = _new_skill(service, None)
    _write_skill_md(service, skill_id, _builder_skill_md("customer-issue-triage", "Customer Issue Triage"))
    assert service.get_skill(tenant_id=TENANT, skill_id=skill_id)["name"] == "customer-issue-triage"

    _write_skill_md(service, skill_id, _builder_skill_md("customer-issue-triage", "Customer Issue Tiered Handling"))

    updated = service.get_skill(tenant_id=TENANT, skill_id=skill_id)
    assert updated["name"] == "customer-issue-tiered-handling"
    assert updated["display_name"] == "Customer Issue Tiered Handling"
    assert updated["name_manually_edited"] is False
    assert _draft_skill_md(service, skill_id).startswith("---\nname: customer-issue-tiered-handling\n")


def test_assistant_name_suggestion_materializes_empty_skill_draft() -> None:
    skill = cast(
        Skill,
        SimpleNamespace(
            name="untitled-skill-699bed24",
            description="",
        ),
    )

    content = SkillManagementService._apply_assistant_suggested_identity(
        skill=skill,
        content="<!-- dify-skill-empty-draft -->\n",
        suggested_name="sales-lead-follow-up-strategy",
        suggested_display_name="Sales Lead Follow-Up Strategy",
    )

    assert "name: sales-lead-follow-up-strategy" in content
    assert "display-name: Sales Lead Follow-Up Strategy" in content


def test_apply_draft_file_operation_reports_builder_generated_name_conflict(service: SkillManagementService) -> None:
    _new_skill(service, "customer-issue-tiered-handling")
    skill_id = _new_skill(service, None)

    with pytest.raises(SkillManagementServiceError) as exc_info:
        _write_skill_md(service, skill_id, _builder_skill_md("customer-issue-triage", "Customer Issue Tiered Handling"))

    assert exc_info.value.code == "skill_name_conflict"
    assert exc_info.value.details == {"name": "customer-issue-tiered-handling"}
    assert exc_info.value.message == (
        'Skill name "customer-issue-tiered-handling" already exists. Please choose a different name.'
    )


def test_publish_syncs_frontmatter_display_name_from_existing_draft(service: SkillManagementService) -> None:
    skill_id = _new_skill(service, None)
    with session_factory.create_session() as session:
        session.execute(
            update(SkillDraftFile)
            .where(SkillDraftFile.skill_id == skill_id, SkillDraftFile.path == "SKILL.md")
            .values(content_text=_builder_skill_md("refund-approval", "Refund Approval"))
        )
        session.commit()

    _publish(service, skill_id)

    detail = service.get_skill(tenant_id=TENANT, skill_id=skill_id)
    assert detail["name"] == "refund-approval"
    assert detail["display_name"] == "Refund Approval"
    assert detail["description"] == "Handle refund-approval."


_DEFAULT_DESCRIPTION = "Describe what this Skill does and when an Agent should use it."


@pytest.mark.parametrize(
    ("skill_md", "draft_description", "code", "field", "line"),
    [
        ("# Missing frontmatter", _DEFAULT_DESCRIPTION, "missing_skill_name", "name", 2),
        ("---\ndescription: x\nmetadata:\nname: bad_name\n---\n# Body", "x", "invalid_skill_name", "name", 4),
        (
            "---\nname: finance-sop\n---\n# Missing description",
            _DEFAULT_DESCRIPTION,
            "missing_skill_description",
            "description",
            2,
        ),
        (
            "---\nname: finance-sop\ndescription: ''\n---\n# Blank",
            _DEFAULT_DESCRIPTION,
            "missing_skill_description",
            "description",
            3,
        ),
        (_skill_md(description="x" * 1025), "x" * 1024, "invalid_skill_description", "description", 3),
    ],
    ids=["no-frontmatter", "invalid-name", "no-description", "blank-description", "long-description"],
)
def test_draft_accepts_incomplete_frontmatter_until_publish(
    service: SkillManagementService, skill_md: str, draft_description: str, code: str, field: str, line: int
) -> None:
    skill_id = _new_skill(service, "finance-sop")

    _replace_draft(service, skill_id, {"SKILL.md": skill_md})

    draft = service.get_skill(tenant_id=TENANT, skill_id=skill_id)
    assert (draft["name"], draft["description"]) == ("finance-sop", draft_description)
    assert _draft_skill_md(service, skill_id) == skill_md

    with pytest.raises(SkillManagementServiceError) as exc_info:
        _publish(service, skill_id)
    assert exc_info.value.code == code
    assert exc_info.value.details == {"path": "SKILL.md", "field": field, "line": line}


def test_apply_draft_file_operation_upserts_renames_and_deletes_files(service: SkillManagementService) -> None:
    created = service.create_skill(tenant_id=TENANT, user_id=USER, payload=SkillCreatePayload(name="finance-sop"))

    upserted = service.apply_draft_file_operation(
        tenant_id=TENANT,
        user_id=USER,
        skill_id=created["id"],
        payload=SkillDraftFileOperationPayload(
            operation="upsert_text",
            path="references/policy.md",
            content="Policy text.",
        ),
    )
    assert [item["path"] for item in upserted["files"]] == ["SKILL.md", "references", "references/policy.md"]

    renamed = service.apply_draft_file_operation(
        tenant_id=TENANT,
        user_id=USER,
        skill_id=created["id"],
        payload=SkillDraftFileOperationPayload(
            operation="rename",
            path="references/policy.md",
            target_path="references/finance-policy.md",
        ),
    )
    assert [item["path"] for item in renamed["files"]] == ["SKILL.md", "references", "references/finance-policy.md"]

    deleted = service.apply_draft_file_operation(
        tenant_id=TENANT,
        user_id=USER,
        skill_id=created["id"],
        payload=SkillDraftFileOperationPayload(operation="delete", path="references"),
    )
    assert [item["path"] for item in deleted["files"]] == ["SKILL.md"]


def test_apply_draft_file_operation_rejects_duplicate_folder_name(service: SkillManagementService) -> None:
    created = service.create_skill(tenant_id=TENANT, user_id=USER, payload=SkillCreatePayload(name="finance-sop"))

    service.apply_draft_file_operation(
        tenant_id=TENANT,
        user_id=USER,
        skill_id=created["id"],
        payload=SkillDraftFileOperationPayload(operation="mkdir", path="references"),
    )

    with pytest.raises(SkillManagementServiceError) as exc_info:
        service.apply_draft_file_operation(
            tenant_id=TENANT,
            user_id=USER,
            skill_id=created["id"],
            payload=SkillDraftFileOperationPayload(operation="mkdir", path="references"),
        )

    assert exc_info.value.code == "file_path_conflict"


def test_check_draft_files_reports_batch_validation_results(service: SkillManagementService) -> None:
    created = service.create_skill(tenant_id=TENANT, user_id=USER, payload=SkillCreatePayload(name="finance-sop"))
    service.apply_draft_file_operation(
        tenant_id=TENANT,
        user_id=USER,
        skill_id=created["id"],
        payload=SkillDraftFileOperationPayload(
            operation="upsert_text",
            path="references/policy.md",
            content="Policy text.",
        ),
    )

    result = service.check_draft_files(
        tenant_id=TENANT,
        skill_id=created["id"],
        payload=SkillDraftFileCheckPayload(
            files=[
                {"filename": "guide.md", "path": "references/guide.md", "size": 10},
                {"filename": "policy.md", "path": "references/policy.md", "size": 10},
                {"filename": "guide-copy.md", "path": "references/guide.md", "size": 10},
                {"filename": "README", "path": "references/README", "size": 10},
                {"filename": "big.md", "path": "references/big.md", "size": 512 * 1024 + 1},
                {"filename": "escape.md", "path": "../escape.md", "size": 10},
            ]
        ),
    )

    assert set(result) == {"data"}
    first_guide = result["data"]["guide.md"]
    second_guide = result["data"]["guide-copy.md"]
    assert first_guide["path"] == "references/guide.md"
    assert first_guide["errors"] == []
    assert second_guide["path"] == "references/guide.md"
    assert [error["code"] for error in second_guide["errors"]] == ["duplicate_file_path"]
    assert [error["code"] for error in result["data"]["policy.md"]["errors"]] == ["file_already_exists"]
    assert [error["code"] for error in result["data"]["README"]["errors"]] == ["missing_file_extension"]
    assert result["data"]["big.md"]["errors"] == []
    assert [error["code"] for error in result["data"]["escape.md"]["errors"]] == ["invalid_file_path"]


def test_apply_draft_file_operation_cannot_delete_required_skill_md(service: SkillManagementService) -> None:
    with pytest.raises(SkillManagementServiceError) as exc_info:
        service.apply_draft_file_operation(
            tenant_id=TENANT,
            user_id=USER,
            skill_id=_new_skill(service, "finance-sop"),
            payload=SkillDraftFileOperationPayload(operation="delete", path="SKILL.md"),
        )

    assert exc_info.value.code == "missing_skill_md"


def test_update_metadata_rejects_stale_baseline(service: SkillManagementService) -> None:
    created = service.create_skill(tenant_id=TENANT, user_id=USER, payload=SkillCreatePayload(name="finance-sop"))

    with pytest.raises(SkillManagementServiceError) as exc_info:
        service.update_metadata(
            tenant_id=TENANT,
            user_id=USER,
            skill_id=created["id"],
            payload=SkillMetadataPayload(display_name="New", expected_updated_at=0),
        )

    assert exc_info.value.code == "skill_conflict"
    assert exc_info.value.status_code == 409
    assert exc_info.value.details["expected_updated_at"] == 0
    assert exc_info.value.details["current_updated_at"] == created["updated_at"]


def test_apply_draft_file_operation_conflict_includes_current_file_version(service: SkillManagementService) -> None:
    created = service.create_skill(tenant_id=TENANT, user_id=USER, payload=SkillCreatePayload(name="finance-sop"))
    skill_md = next(file for file in created["files"] if file["path"] == "SKILL.md")

    with pytest.raises(SkillManagementServiceError) as exc_info:
        service.apply_draft_file_operation(
            tenant_id=TENANT,
            user_id=USER,
            skill_id=created["id"],
            payload=SkillDraftFileOperationPayload(
                operation="upsert_text",
                path="SKILL.md",
                content=skill_md["content"],
                expected_updated_at=0,
            ),
        )

    assert exc_info.value.code == "skill_conflict"
    assert exc_info.value.status_code == 409
    assert exc_info.value.details["expected_updated_at"] == 0
    assert exc_info.value.details["current_updated_at"] == created["updated_at"]
    assert exc_info.value.details["current_file_path"] == "SKILL.md"
    assert exc_info.value.details["current_file_hash"] == skill_md["hash"]
    assert exc_info.value.details["current_file_content"] == skill_md["content"]


def test_duplicate_skill_copies_current_draft_without_history(service: SkillManagementService) -> None:
    created = service.create_skill(
        tenant_id=TENANT,
        user_id=USER,
        payload=SkillCreatePayload(name="finance-sop", display_name="Finance SOP", tags=["Finance"]),
    )
    skill_id = created["id"]
    _replace_draft(
        service,
        skill_id,
        {"SKILL.md": _skill_md(body="# Published body"), "references": None, "references/policy.md": "Policy text."},
    )
    _publish(service, skill_id)
    _replace_draft(
        service,
        skill_id,
        {"SKILL.md": _skill_md(body="# Latest draft body"), "references": None, "references/draft.md": "Draft policy."},
    )

    duplicated = service.duplicate_skill(tenant_id=TENANT, user_id=USER, skill_id=skill_id)

    assert duplicated["name"] == "finance-sop-copy"
    assert duplicated["display_name"] == "Finance SOP (copy)"
    assert duplicated["tags"] == ["Finance"]
    assert duplicated["latest_published_version_id"] is None
    assert "name: finance-sop-copy" in duplicated["files"][0]["content"]
    assert "# Latest draft body" in duplicated["files"][0]["content"]
    assert [(file["path"], file["kind"]) for file in duplicated["files"]] == [
        ("SKILL.md", "file"),
        ("references", "directory"),
        ("references/draft.md", "file"),
    ]
    assert service.list_versions(tenant_id=TENANT, skill_id=duplicated["id"]) == {"data": []}


@pytest.mark.parametrize("published", [False, True])
def test_export_skill_uses_current_draft(service: SkillManagementService, published: bool) -> None:
    skill_id = _new_skill(service, "finance-sop")
    if published:
        _publish(service, skill_id)
    _replace_draft(
        service,
        skill_id,
        {"SKILL.md": _skill_md(body="# Latest draft body"), "references": None, "references/draft.md": "Draft policy."},
    )

    result = service.export_draft_archive(tenant_id=TENANT, skill_id=skill_id)

    assert result.filename == "finance-sop.zip"
    assert result.mime_type == "application/zip"
    with zipfile.ZipFile(io.BytesIO(result.payload)) as archive:
        assert set(archive.namelist()) == {"SKILL.md", "references/", "references/draft.md"}
        assert "# Latest draft body" in archive.read("SKILL.md").decode()
        assert archive.read("references/draft.md") == b"Draft policy."
    assert len(service.list_versions(tenant_id=TENANT, skill_id=skill_id)["data"]) == int(published)


def test_duplicate_skill_does_not_copy_agent_references(service: SkillManagementService) -> None:
    created = service.create_skill(
        tenant_id=TENANT,
        user_id=USER,
        payload=SkillCreatePayload(name="finance-sop"),
    )
    service.replace_agent_bindings(tenant_id=TENANT, user_id=USER, agent_id=AGENT, skill_ids=[created["id"]])

    duplicated = service.duplicate_skill(tenant_id=TENANT, user_id=USER, skill_id=created["id"])

    assert duplicated["reference_count"] == 0
    assert service.list_skill_references(tenant_id=TENANT, skill_id=duplicated["id"]) == {"data": []}
    assert service.list_agent_bindings(tenant_id=TENANT, agent_id=AGENT)["skill_ids"] == [created["id"]]
    listed = service.list_skills(tenant_id=TENANT, keyword=None, tags=[], page=1, limit=10)
    ref_counts_by_name = {skill["name"]: skill["reference_count"] for skill in listed["data"]}
    assert ref_counts_by_name == {
        "finance-sop": 1,
        "finance-sop-copy": 0,
    }


def test_delete_skill_requires_confirmation_when_referenced(service: SkillManagementService) -> None:
    skill_id = _new_skill(service, "finance-sop")
    _bind_skill(service, skill_id)

    with pytest.raises(SkillManagementServiceError) as exc_info:
        service.delete_skill(tenant_id=TENANT, skill_id=skill_id)
    assert exc_info.value.code == "skill_delete_confirmation_required"

    deleted = service.delete_skill(tenant_id=TENANT, skill_id=skill_id, confirmation_name="finance-sop")
    assert deleted == {"id": skill_id, "deleted": True}
    assert service.list_skills(tenant_id=TENANT)["data"] == []


def test_import_skill_package_creates_draft_and_rejects_name_conflicts(service: SkillManagementService) -> None:
    skill_md = _builder_skill_md("expense-sop", "Expense SOP")
    package = _zip_payload({"expense-sop/SKILL.md": skill_md, "expense-sop/references/policy.md": "Policy"})

    imported = service.get_skill(tenant_id=TENANT, skill_id=_import_package(service, package))

    assert imported["name"] == "expense-sop"
    assert imported["display_name"] == "Expense SOP"
    assert imported["description"] == "Handle expense-sop."
    assert [item["path"] for item in imported["files"]] == ["SKILL.md", "references", "references/policy.md"]
    assert _service_error(lambda: _import_package(service, package)).code == "skill_name_conflict"


def test_import_skill_package_accepts_crlf_skill_md(service: SkillManagementService) -> None:
    """Windows CRLF SKILL.md must not blank out the frontmatter name on import."""
    skill_md = _builder_skill_md("expense-sop", "Expense SOP").replace("\n", "\r\n")

    skill_id = _import_package(service, _zip_payload({"expense-sop/SKILL.md": skill_md.encode("utf-8")}))

    imported = service.get_skill(tenant_id=TENANT, skill_id=skill_id)
    assert imported["name"] == "expense-sop"
    assert imported["display_name"] == "Expense SOP"
    assert imported["description"] == "Handle expense-sop."
    content = _draft_skill_md(service, skill_id)
    assert "\r" not in content
    assert content.startswith("---\nname: expense-sop\n")


def test_import_skill_package_rejects_excessive_expansion_before_reading_members(
    service: SkillManagementService,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    apply_config_overrides(monkeypatch, SKILL_PACKAGE_MAX_UNCOMPRESSED_BYTES=1024 * 1024)
    package = io.BytesIO()
    with zipfile.ZipFile(package, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("payload.bin", b"\x00" * (8 * 1024 * 1024))

    with (
        patch.object(zipfile.ZipFile, "read", side_effect=AssertionError("member read before size validation")),
        pytest.raises(SkillManagementServiceError) as exc_info,
    ):
        service._read_skill_archive(archive_bytes=package.getvalue())

    assert (exc_info.value.code, exc_info.value.message) == ("skill_too_large", "skill is over 1 MiB uncompressed")


def test_restore_version_replaces_draft_without_publishing(service: SkillManagementService) -> None:
    skill_id = _new_skill(service, "finance-sop")
    _replace_draft(service, skill_id, {"SKILL.md": _skill_md("finance-sop-v1", "Finance SOP version one", "# First")})
    first_id = _publish(service, skill_id)
    _replace_draft(service, skill_id, {"SKILL.md": _skill_md("finance-sop-v2", "Finance SOP version two", "# Second")})
    second_id = _publish(service, skill_id)

    restored = service.restore_version(
        tenant_id=TENANT,
        user_id=USER,
        skill_id=skill_id,
        payload=SkillRestorePayload(version_id=first_id, publish_note="restore first"),
    )

    assert restored["latest_published_version_id"] == second_id
    assert restored["latest_published_version_number"] == 2
    files = restored["files"]
    assert "# First" in files[0]["content"]
    assert restored["name"] == "finance-sop-v1"
    assert restored["description"] == "Finance SOP version one"

    versions = service.list_versions(tenant_id=TENANT, skill_id=skill_id)
    assert [version["version_number"] for version in versions["data"]] == [2, 1]


_OPENXML = "application/vnd.openxmlformats-officedocument"


def _attachment(name: str, mime_type: str, size: int) -> SkillAssistAttachmentPayload:
    return SkillAssistAttachmentPayload(tool_file_id=f"{name}-id", name=name, mime_type=mime_type, size=size)


def _attachment_context(name: str, mime_type: str, payload: bytes) -> str:
    """Build the assistant context of one stored attachment, without its header line."""
    with patch(
        "services.skill_management_service.SkillManagementService._load_assistant_tool_file_bytes",
        return_value=payload,
    ):
        context = SkillManagementService._build_assistant_attachment_context(
            tenant_id=TENANT, attachments=[_attachment(name, mime_type, len(payload))]
        )
    header, body = context.split("\n", 1)
    assert header == f"--- {name} ({mime_type}, {len(payload)} bytes) ---"
    return body


def test_build_assistant_attachment_context_includes_text_and_marks_binary() -> None:
    attachments = [_attachment("brief.md", "text/markdown", 13), _attachment("voice.mp3", "audio/mpeg", 4)]

    with patch(
        "services.skill_management_service.SkillManagementService._load_assistant_tool_file_bytes",
        side_effect=[b"# Brief\nUse this.", b"ID3\x00"],
    ):
        context = SkillManagementService._build_assistant_attachment_context(
            tenant_id=TENANT,
            attachments=attachments,
        )

    assert "--- brief.md (text/markdown, 13 bytes) ---" in context
    assert "# Brief\nUse this." in context
    assert "--- voice.mp3 (audio/mpeg, 4 bytes) ---" in context
    assert "[Binary attachment available as uploaded file metadata only.]" in context


def test_build_assistant_attachment_context_includes_extractable_pdf_text() -> None:
    with patch(
        "services.skill_management_service.SkillManagementService._extract_pdf_text",
        return_value="Wang Lei\nAlgorithm Engineer",
    ):
        body = _attachment_context("resume.pdf", "application/pdf", b"pdf bytes")

    assert body == "Wang Lei\nAlgorithm Engineer"


@pytest.mark.parametrize(
    ("body", "expected_text"),
    [
        pytest.param(
            "<w:p><w:r><w:t>Escalate urgent tickets</w:t></w:r></w:p>",
            "Escalate urgent tickets",
            id="plain",
        ),
        pytest.param(
            '<w:p><w:r><w:t xml:space="preserve">Keep </w:t></w:r>'
            "<w:r><w:rPr><w:b/></w:rPr><w:t>customer_</w:t></w:r>"
            "<w:r><w:t>id unchanged.</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>Next paragraph</w:t></w:r></w:p>",
            "Keep customer_id unchanged.\nNext paragraph",
            id="formatted-runs",
        ),
        pytest.param(
            '<w:p><w:pPr><w:tabs><w:tab w:val="left" w:pos="720"/></w:tabs></w:pPr>'
            "<w:r><w:t>left</w:t><w:tab/><w:t>middle</w:t><w:br/>"
            "<w:t>right</w:t><w:cr/><w:t>soft</w:t><w:softHyphen/>"
            "<w:t>hyphen</w:t><w:noBreakHyphen/><w:t>end</w:t></w:r></w:p>",
            "left\tmiddle\nright\nsoft\u00adhyphen\u2011end",
            id="inline-controls",
        ),
        pytest.param(
            '<w:p><w:r><w:t>Before</w:t><w:pict><v:shape id="box"><v:textbox><w:txbxContent>'
            '<w:p><w:r><w:t>Inside</w:t></w:r><w:r><w:t xml:space="preserve"> box</w:t></w:r></w:p>'
            "</w:txbxContent></v:textbox></v:shape></w:pict><w:t>After</w:t></w:r></w:p>",
            "Before\nInside box\nAfter",
            id="nested-paragraphs",
        ),
        pytest.param(
            "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>First</w:t></w:r>"
            '<w:r><w:t xml:space="preserve"> cell</w:t></w:r></w:p></w:tc>'
            "<w:tc><w:p><w:r><w:t>Second cell</w:t></w:r></w:p></w:tc></w:tr></w:tbl>",
            "First cell\nSecond cell",
            id="table-paragraphs",
        ),
    ],
)
def test_build_assistant_attachment_context_extracts_docx_text(body: str, expected_text: str) -> None:
    payload = _zip_payload(
        {
            "word/document.xml": (
                '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
                'xmlns:v="urn:schemas-microsoft-com:vml">'
                f"<w:body>{body}</w:body>"
                "</w:document>"
            )
        }
    )

    assert _attachment_context("guide.docx", f"{_OPENXML}.wordprocessingml.document", payload) == expected_text


def test_build_assistant_attachment_context_extracts_xlsx_text() -> None:
    payload = _zip_payload(
        {
            "xl/sharedStrings.xml": (
                '<sst xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                "<si><t>Forecast Q1</t></si>"
                "</sst>"
            ),
            "xl/worksheets/sheet1.xml": (
                '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                '<sheetData><row><c t="s"><v>0</v></c><c><v>42</v></c></row></sheetData>'
                "</worksheet>"
            ),
        }
    )

    body = _attachment_context("forecast.xlsx", f"{_OPENXML}.spreadsheetml.sheet", payload)

    assert "Forecast Q1" in body
    assert "42" in body
    assert "Binary attachment available" not in body


def test_build_assistant_attachment_context_extracts_pptx_text() -> None:
    payload = _zip_payload(
        {
            "ppt/slides/slide1.xml": (
                '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                'xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main">'
                "<p:cSld><p:spTree><p:sp><p:txBody><a:p><a:r><a:t>Quarterly enablement plan</a:t>"
                "</a:r></a:p></p:txBody></p:sp></p:spTree></p:cSld></p:sld>"
            )
        }
    )

    body = _attachment_context("playbook.pptx", f"{_OPENXML}.presentationml.presentation", payload)

    assert "Quarterly enablement plan" in body
    assert "Binary attachment available" not in body


@pytest.mark.parametrize(
    ("slide_order", "max_chars", "strict"),
    [
        pytest.param([1, 2, 10], 1000, False, id="double-digit-slides"),
        pytest.param([3, 1, 2], 1000, False, id="reordered-slides"),
        pytest.param([2, 1, 3], 8, True, id="bounded-strict-presentation"),
    ],
)
def test_build_assistant_attachment_context_preserves_pptx_slide_order(
    slide_order: list[int], max_chars: int, strict: bool
) -> None:
    presentation_ns = (
        "http://purl.oclc.org/ooxml/presentationml/main"
        if strict
        else "http://schemas.openxmlformats.org/presentationml/2006/main"
    )
    relationship_ns = (
        "http://purl.oclc.org/ooxml/officeDocument/relationships"
        if strict
        else "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    )
    drawing_ns = (
        "http://purl.oclc.org/ooxml/drawingml/main"
        if strict
        else "http://schemas.openxmlformats.org/drawingml/2006/main"
    )
    slide_ids = "".join(f'<p:sldId id="{256 + number}" r:id="rId{500 + number}"/>' for number in slide_order)
    relationships = "".join(
        f'<Relationship Id="rId{500 + number}" Type="{relationship_ns}/slide" '
        f'Target="{f"/ppt/slides/slide{number}.xml" if number % 2 else f"slides/./slide{number}.xml"}"/>'
        for number in reversed(slide_order)
    )
    files = {
        "ppt/presentation.xml": (
            f'<p:presentation xmlns:p="{presentation_ns}" xmlns:r="{relationship_ns}">'
            f"<p:sldIdLst>{slide_ids}</p:sldIdLst></p:presentation>"
        ),
        "ppt/_rels/presentation.xml.rels": (
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f"{relationships}</Relationships>"
        ),
    }
    for number in reversed(slide_order):
        files[f"ppt/slides/slide{number}.xml"] = (
            f'<p:sld xmlns:p="{presentation_ns}" '
            f'xmlns:a="{drawing_ns}">'
            f"<p:cSld><a:p><a:r><a:t>Step {number}</a:t></a:r></a:p></p:cSld></p:sld>"
        )
    payload = _zip_payload(files)
    name, mime_type = "steps.pptx", f"{_OPENXML}.presentationml.presentation"
    header = f"--- {name} ({mime_type}, {len(payload)} bytes) ---\n"
    expected = "\n".join(f"Step {number}" for number in slide_order)
    if len(expected) > max_chars:
        expected = f"{expected[:max_chars]}\n[TRUNCATED]"
    with patch("services.skill_management_service._MAX_ASSISTANT_ATTACHMENT_CHARS", len(header) + max_chars):
        assert _attachment_context(name, mime_type, payload) == expected


def test_pptx_extraction_ignores_unreferenced_external_and_missing_slide_parts() -> None:
    relationship_ns = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    slide_ids = "".join(
        f'<p:sldId id="{256 + index}" r:id="{rid}"/>'
        for index, rid in enumerate(["keep", "external", "missing", "master"])
    )
    relationships = (
        f'<Relationship Id="keep" Type="{relationship_ns}/slide" Target="slides/slide2.xml"/>'
        f'<Relationship Id="external" Type="{relationship_ns}/slide" Target="slides/slide1.xml" TargetMode="External"/>'
        f'<Relationship Id="missing" Type="{relationship_ns}/slide" Target="slides/slide404.xml"/>'
        f'<Relationship Id="master" Type="{relationship_ns}/slideMaster" Target="slides/slide3.xml"/>'
    )
    payload = _zip_payload(
        {
            "ppt/presentation.xml": (
                '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
                f'xmlns:r="{relationship_ns}"><p:sldIdLst>{slide_ids}</p:sldIdLst></p:presentation>'
            ),
            "ppt/_rels/presentation.xml.rels": (
                '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                f"{relationships}</Relationships>"
            ),
            "ppt/slides/slide1.xml": "<slide><t>external</t></slide>",
            "ppt/slides/slide2.xml": "<slide><t>keep</t></slide>",
            "ppt/slides/slide3.xml": "<slide><t>master</t></slide>",
            "ppt/slides/slide99.xml": "<slide><t>unreferenced</t></slide>",
        }
    )
    assert SkillManagementService._extract_pptx_text(payload, max_chars=1000) == "keep"


@pytest.mark.parametrize(
    ("payload", "expected"),
    [
        pytest.param(
            rb"{\rtf1\ansi Skill Builder\par reads RTF notes.}", "Skill Builder\nreads RTF notes.", id="ascii"
        ),
        pytest.param(rb"{\rtf1\ansi \u945? followed}", "α followed", id="default-uc1"),
        pytest.param(rb"{\rtf1\ansi\uc0\u20320\u22909!}", "你好!", id="uc0-adjacent-unicode"),
        pytest.param(rb"{\rtf1\ansi\uc2\u945?? followed}", "α followed", id="uc2-plain-fallback"),
        pytest.param(rb"{\rtf1\ansi\uc2\u945\'3f\'3f followed}", "α followed", id="uc2-hex-fallback"),
        pytest.param(rb"{\rtf1\ansi\u945\{ followed}", "α followed", id="escaped-brace-fallback"),
        pytest.param(rb"{\rtf1\ansi\u945\tab followed}", "αfollowed", id="control-word-fallback"),
        pytest.param(rb"{\rtf1\ansi\uc2\u945??{\uc0\u946!}\u947?? end}", "αβ!γ end", id="group-scope"),
        pytest.param(rb"{\rtf1\ansi\uc2{\u945?}\u946?? end}", "αβ end", id="group-ends-fallback"),
        pytest.param(b"{\\rtf1\\ansi\\uc2\\u945?\r\n? followed}", "α followed", id="newline-in-fallback"),
        pytest.param(rb"{\rtf1\ansi\uc0\u-255!}", "！!", id="signed-unicode"),
        pytest.param(rb"{\rtf1\ansi\u945\bin3 abc followed}", "α followed", id="binary-fallback"),
        pytest.param(rb"{\rtf1\ansi{\*\hidden\uc0 discarded}\u945? kept}", "α kept", id="ignored-group"),
        pytest.param(b"{\\rtf1\\u945\\bin2 \xc3\xa9OK}", "αOK", id="utf8-binary-fallback"),
        pytest.param(b"{\\rtf1\\u945\\bin2 \xc3\xa9OK{\\*\\hidden \xff}}", "αOK", id="latin1-binary-fallback"),
        pytest.param(b"{\\rtf1\\u945\\bin4 \xf0\x9f\x98\x80OK}", "αOK", id="utf8-four-byte-binary-fallback"),
        pytest.param(b"{\\rtf1\\u945\\bin6 \xc3\xa9\xf0\x9f\x98\x80OK}", "αOK", id="utf8-mixed-binary-fallback"),
        pytest.param("{\\rtf1 Café 中文}".encode(), "Café 中文", id="utf8-literal-text"),
        pytest.param(b"{\\rtf1 Caf\xe9}", "Café", id="latin1-literal-text"),
        pytest.param(rb"{\rtf1\ansi caf\'e9}", "café", id="hex-literal-text"),
        pytest.param(rb"{\rtf1\ansi \{notes\} \\ path}", r"{notes} \ path", id="escaped-literal-text"),
        pytest.param(rb"{\rtf1\ansi \u-10179?\u-8704? followed}", "😀 followed", id="surrogate-pair-signed"),
        pytest.param(rb"{\rtf1\ansi \u55357?\u56832? followed}", "😀 followed", id="surrogate-pair-unsigned"),
        pytest.param(rb"{\rtf1\ansi \u-10179? alone}", "\ufffd alone", id="unmatched-high-surrogate"),
        pytest.param(rb"{\rtf1\ansi \u-8704? alone}", "\ufffd alone", id="unmatched-low-surrogate"),
    ],
)
def test_build_assistant_attachment_context_extracts_rtf_text(payload: bytes, expected: str) -> None:
    assert _attachment_context("notes.rtf", "application/rtf", payload) == expected


def test_extract_rtf_text_truncation_preserves_supplementary_characters() -> None:
    payload = rb"{\rtf1\ansi \u-10179?\u-8704?tail}"
    extracted = SkillManagementService._extract_rtf_text(payload, max_chars=1)
    assert extracted == "😀\n[TRUNCATED]"
    assert extracted.encode("utf-8")


def test_build_assistant_image_contents_encodes_images_for_vision_models() -> None:
    attachments = [_attachment("logo.png", "image/png", 4), _attachment("brief.md", "text/markdown", 5)]

    with patch(
        "services.skill_management_service.SkillManagementService._load_assistant_tool_file_bytes",
        return_value=b"PNG!",
    ):
        contents = SkillManagementService._build_assistant_image_contents(
            tenant_id=TENANT,
            attachments=attachments,
        )

    assert len(contents) == 1
    assert contents[0].format == "png"
    assert contents[0].mime_type == "image/png"
    assert contents[0].filename == "logo.png"
    assert contents[0].base64_data == "UE5HIQ=="

    with patch(
        "services.skill_management_service.SkillManagementService._load_assistant_tool_file_bytes",
        return_value=b"PNG!",
    ):
        context = SkillManagementService._build_assistant_attachment_context(
            tenant_id=TENANT,
            attachments=attachments[:1],
            vision_enabled=True,
        )

    assert "Image attachment is provided separately as multimodal content." in context


def test_assistant_error_message_exposes_provider_description_without_prefix() -> None:
    error = RuntimeError("[models] Bad Request Error, You have no credits remaining.")

    assert (
        SkillManagementService._assistant_error_message(error, fallback="fallback")
        == "Bad Request Error, You have no credits remaining."
    )


def test_runtime_agent_skills_use_published_identity_when_draft_metadata_changed() -> None:
    skill_id, version_id, file_id, snapshot_id = (str(uuid4()) for _ in range(4))
    skill = Skill(
        id=skill_id,
        tenant_id=TENANT,
        name="jietouanhao-peidui2",
        display_name="Draft name",
        description="draft description",
        latest_published_version_id=version_id,
    )
    version = SkillVersion(
        id=version_id,
        skill_id=skill_id,
        version_number=1,
        archive_tool_file_id=file_id,
        archive_size=10,
        hash_code="hash-1",
        manifest=SkillVersionManifest(
            files=[],
            name="jietouanhao-peidui",
            display_name="Jietouanhao Peidui",
            description="published description",
        ),
    )
    binding = AgentSkillBindingSnapshot(
        tenant_id=TENANT, agent_id=AGENT, config_snapshot_id=snapshot_id, skill_id=skill_id, priority=0
    )
    tool_file = ToolFile(
        tenant_id=TENANT,
        user_id=USER,
        conversation_id=None,
        file_key="tools/archive-1.zip",
        mimetype="application/zip",
        name="archive.zip",
        size=10,
    )
    tool_file.id = file_id
    with session_factory.create_session() as session:
        agent = session.get(Agent, AGENT)
        assert agent is not None
        agent.active_config_snapshot_id = snapshot_id
        session.add_all([skill, version, binding, tool_file])
        session.commit()

    result = SkillManagementService().list_runtime_agent_skills(tenant_id=TENANT, agent_id=AGENT)

    assert result == [
        {
            "id": skill_id,
            "name": "jietouanhao-peidui",
            "file_id": file_id,
            "description": "published description",
            "size": 10,
            "hash": "hash-1",
            "mime_type": "application/zip",
        }
    ]

    with session_factory.create_session() as session:
        stored_file = session.get(ToolFile, file_id)
        assert stored_file is not None
        stored_file.tenant_id = str(uuid4())
        session.commit()

    assert SkillManagementService().list_runtime_agent_skills(tenant_id=TENANT, agent_id=AGENT) == []


def test_agent_skill_binding_changes_require_agent_publish_before_runtime_load(service: SkillManagementService) -> None:
    skill_id = _new_skill(service, "finance-sop")
    _publish(service, skill_id)
    with session_factory.create_session() as session:
        snapshot_id = _activate_snapshot(session, AGENT)
        session.get_one(Agent, AGENT).active_config_is_published = True
        session.commit()

    _bind_skill(service, skill_id)
    with session_factory.create_session() as session:
        assert session.get_one(Agent, AGENT).active_config_is_published is False

    assert service.list_runtime_agent_skills(tenant_id=TENANT, agent_id=AGENT) == []

    service.publish_agent_bindings(tenant_id=TENANT, agent_id=AGENT, snapshot_id=snapshot_id, user_id=USER)

    assert service.list_runtime_agent_skills(tenant_id=TENANT, agent_id=AGENT)[0]["name"] == "finance-sop"

    with session_factory.create_session() as session:
        next_snapshot = AgentConfigSnapshot(
            tenant_id=TENANT,
            agent_id=AGENT,
            version=2,
            config_snapshot=AgentSoulConfig(),
            created_by=USER,
        )
        session.add(next_snapshot)
        session.flush()
        session.get_one(Agent, AGENT).active_config_snapshot_id = next_snapshot.id
        session.commit()

    assert service.list_runtime_agent_skills(tenant_id=TENANT, agent_id=AGENT) == []
    historical_skills = service.list_runtime_agent_skills(
        tenant_id=TENANT, agent_id=AGENT, config_snapshot_id=snapshot_id
    )
    assert [skill["name"] for skill in historical_skills] == ["finance-sop"]
    draft_skills = service.list_runtime_agent_skills(tenant_id=TENANT, agent_id=AGENT, include_draft=True)
    assert [skill["name"] for skill in draft_skills] == ["finance-sop"]


def test_runtime_agent_skill_pull_normalizes_archive_identity_to_published_metadata() -> None:
    archive_buffer = io.BytesIO()
    with zipfile.ZipFile(archive_buffer, "w") as archive:
        archive.writestr("SKILL.md", _skill_md(name="draft-name", description="Draft description"))
        archive.writestr("references/example.md", "Example")

    normalized = SkillManagementService.normalize_published_archive(
        archive_buffer.getvalue(),
        SkillIdentity(name="published-name", display_name="Published Name", description="Published description"),
    )

    with zipfile.ZipFile(io.BytesIO(normalized)) as archive:
        skill_md = archive.read("SKILL.md").decode("utf-8")
        assert "name: published-name" in skill_md
        assert "description: Published description" in skill_md
        assert "display-name: Published Name" in skill_md
        assert archive.read("references/example.md") == b"Example"


def test_runtime_agent_skill_list_and_pull_read_legacy_archive_after_releasing_database(
    sqlite_engine: Engine, tmp_path: Path
) -> None:
    """Read legacy metadata outside the query session and skip it after an earlier match."""
    pool = sqlite_engine.pool
    assert isinstance(pool, QueuePool)
    reads: list[str] = []

    class CheckedStorage(OpenDALStorage):
        @override
        def load_once(self, filename: str) -> bytes:
            """Read real archive bytes only after checking that the pool is idle."""
            assert pool.checkedout() == 0
            reads.append(filename)
            return super().load_once(filename)

    archive_key = "tools/legacy-skill.zip"
    archive_bytes = _zip_payload({"SKILL.md": _skill_md(name="published-name"), "references/example.md": "Example"})
    local_storage = CheckedStorage(scheme="fs", root=str(tmp_path))
    local_storage.save(archive_key, archive_bytes)
    skill_id, version_id, snapshot_id = (str(uuid4()) for _ in range(3))
    tool_file = ToolFile(
        tenant_id=TENANT,
        user_id=USER,
        conversation_id=None,
        file_key=archive_key,
        mimetype="application/zip",
        name="legacy-skill.zip",
        size=len(archive_bytes),
    )
    tool_file_id = tool_file.id
    with session_factory.create_session() as session:
        agent = session.get_one(Agent, AGENT)
        agent.active_config_snapshot_id = snapshot_id
        first = add_bound_workspace_skill(session, agent=agent, snapshot_id=snapshot_id, name="alpha")
        session.add_all(
            [
                Skill(
                    id=skill_id,
                    tenant_id=TENANT,
                    name="draft-name",
                    display_name="Draft Name",
                    description="Draft description",
                    latest_published_version_id=version_id,
                ),
                SkillVersion(
                    id=version_id,
                    skill_id=skill_id,
                    version_number=1,
                    archive_tool_file_id=tool_file_id,
                    archive_size=len(archive_bytes),
                    hash_code="legacy-skill-hash",
                    manifest=SkillVersionManifest(files=[]),
                ),
                AgentSkillBindingSnapshot(
                    tenant_id=TENANT, agent_id=AGENT, config_snapshot_id=snapshot_id, skill_id=skill_id, priority=1
                ),
                tool_file,
            ]
        )
        session.commit()

    local_storage.save(first.file_key, _zip_payload({"SKILL.md": _skill_md(name="alpha")}))
    reader = WorkspaceSkillReader(
        store=AgentConfigRepository(session_factory=session_factory.create_session),
        load_archive=local_storage.load_once,
        codec=SkillManagementService,
    )
    selection = WorkspaceSkillSelection(tenant_id=TENANT, agent_id=AGENT, include_draft=False, config_snapshot_id=None)
    archives = list(reader.list_skills(selection))
    assert [item.identity.name for item in archives] == ["alpha", "published-name"]
    assert reads == [archive_key]
    _, published = archives
    assert (published.source.tool_file_id, published.source.archive.storage_key) == (tool_file_id, archive_key)

    reads.clear()
    reader.pull(selection, name="alpha")
    assert reads == [first.file_key]
    reads.clear()
    statements: list[str] = []

    def record_query(_conn: object, _cursor: object, statement: str, *_args: object) -> None:
        statements.append(statement)

    event.listen(sqlite_engine, "before_cursor_execute", record_query)
    try:
        selected, payload = reader.pull(selection, name="published-name")
    finally:
        event.remove(sqlite_engine, "before_cursor_execute", record_query)

    assert selected == published
    assert reads == [archive_key]
    assert len(statements) == 1
    with zipfile.ZipFile(io.BytesIO(payload)) as archive:
        assert b"name: published-name" in archive.read("SKILL.md")
        assert archive.read("references/example.md") == b"Example"

    local_storage.delete(archive_key)
    reads.clear()
    with pytest.raises(WorkspaceSkillUnavailableError):
        reader.pull(selection, name="draft-name")
    assert reads == [archive_key]

    local_storage.delete(first.file_key)
    reads.clear()
    with pytest.raises(WorkspaceSkillUnavailableError):
        reader.pull(selection, name="alpha")
    assert reads == [first.file_key]


def test_archive_limits_accept_high_compression_ratio_within_size_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("data.bin", b"x" * (1024 * 1024))
    with zipfile.ZipFile(io.BytesIO(output.getvalue())) as archive:
        assert SkillManagementService._validate_archive_limits(archive)[0].file_size == 1024 * 1024
        apply_config_overrides(monkeypatch, SKILL_PACKAGE_MAX_UNCOMPRESSED_BYTES=1024)
        with pytest.raises(SkillManagementServiceError, match="^skill is over 1024 bytes uncompressed$"):
            SkillManagementService._validate_archive_limits(archive)


def test_archive_limits_name_the_file_count_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    apply_config_overrides(monkeypatch, SKILL_PACKAGE_MAX_ENTRIES=2)
    content = _zip_payload({"SKILL.md": _skill_md(), "a.md": "a", "b.md": "b"})
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        with pytest.raises(SkillManagementServiceError) as exc_info:
            SkillManagementService._validate_archive_limits(archive)

    assert (exc_info.value.code, exc_info.value.message) == ("too_many_files", "skill has more than 2 files")


OTHER_TENANT = "99999999-9999-9999-9999-999999999999"
_LOGO = b"\x89PNG\r\n\x1a\n\x00logo"
_CHART = b"\x89PNG\r\n\x1a\n\x00chart"
_SAME_SIZE_AS_LOGO = b"\x89PNG\r\n\x1a\n\x00fake"
_NAME_DETAILS = {"path": "SKILL.md", "field": "name", "line": 2}
_DESCRIPTION_DETAILS = {**_NAME_DETAILS, "field": "description"}
_EXPENSE_MD = _skill_md(name="expense-sop")


def _before[**P, R](hook: Callable[[], object], call: Callable[P, R]) -> Callable[P, R]:
    def wrapped(*args: P.args, **kwargs: P.kwargs) -> R:
        hook()
        return call(*args, **kwargs)

    return wrapped


def _service_error(call: Callable[[], object]) -> SkillManagementServiceError:
    with pytest.raises(SkillManagementServiceError) as exc_info:
        call()
    return exc_info.value


def _package(binaries: Mapping[str, bytes], *, name: str = "expense-sop", body: str = "# Expenses") -> bytes:
    return _zip_payload({"SKILL.md": _skill_md(name=name, description="Expenses", body=body), **binaries})


def _import_package(service: SkillManagementService, content: bytes) -> str:
    payload = SkillImportPayload(content=content, filename="expense-sop.zip")
    return service.import_skill(tenant_id=TENANT, user_id=USER, payload=payload)["id"]


def _overwrite_package(
    service: SkillManagementService, skill_id: str, content: bytes, *, expected_updated_at: int | None = None
) -> Mapping[str, object]:
    payload = SkillOverwritePayload(content=content, expected_updated_at=expected_updated_at)
    return service.overwrite_skill(tenant_id=TENANT, user_id=USER, skill_id=skill_id, payload=payload)


def _tool_file_ids() -> set[str]:
    with session_factory.create_session() as session:
        return set(session.scalars(select(ToolFile.id))) - _SEEDED_TOOL_FILE_IDS


def _tool_file_key(tool_file_id: str) -> str:
    with session_factory.create_session() as session:
        key = session.scalar(select(ToolFile.file_key).where(ToolFile.id == tool_file_id))
    assert key is not None
    return key


def _draft_paths(skill_id: str) -> list[str]:
    with session_factory.create_session() as session:
        return sorted(session.scalars(select(SkillDraftFile.path).where(SkillDraftFile.skill_id == skill_id)))


def _draft_tool_file_ids(skill_id: str) -> dict[str, str]:
    with session_factory.create_session() as session:
        files = session.scalars(select(SkillDraftFile).where(SkillDraftFile.skill_id == skill_id))
        return {file.path: file.tool_file_id for file in files if file.tool_file_id is not None}


def _skill_with_logo(service: SkillManagementService) -> tuple[str, str]:
    skill_id = _new_skill(service)
    _overwrite_package(service, skill_id, _package({"assets/logo.png": _LOGO}))
    return skill_id, _draft_tool_file_ids(skill_id)["assets/logo.png"]


def test_export_version_archive_serves_only_the_skills_own_version(
    service: SkillManagementService, tool_files: _FakeToolFileManager
) -> None:
    skill_id = _import_package(service, _package({}))
    other_id = _import_package(service, _package({}, name="other-sop"))
    publish = SkillPublishPayload()
    version = service.publish_skill(tenant_id=TENANT, user_id=USER, skill_id=skill_id, payload=publish)
    other_version = service.publish_skill(tenant_id=TENANT, user_id=USER, skill_id=other_id, payload=publish)
    skill_zip, _other_zip = tool_files.stored.values()

    archive = service.export_version_archive(tenant_id=TENANT, skill_id=skill_id, version_id=version["id"])
    other_skills_version = _service_error(
        lambda: service.export_version_archive(tenant_id=TENANT, skill_id=skill_id, version_id=other_version["id"])
    )
    other_workspace = _service_error(
        lambda: service.export_version_archive(tenant_id=OTHER_TENANT, skill_id=skill_id, version_id=version["id"])
    )

    assert archive.payload == skill_zip
    assert (archive.filename, archive.mime_type) == ("expense-sop-v1.zip", "application/zip")
    assert other_skills_version.code == SkillServiceErrorCode.SKILL_VERSION_NOT_FOUND
    assert other_skills_version.status_code == 404
    assert other_workspace.code == SkillServiceErrorCode.SKILL_NOT_FOUND


@pytest.mark.parametrize(
    ("files", "paths"),
    [
        (
            {"SKILL.md": _EXPENSE_MD, ".DS_Store": "junk", "__MACOSX/._SKILL.md": "junk", "scripts/Thumbs.db": "junk"},
            ["SKILL.md"],
        ),
        (
            {"SKILL.md": _EXPENSE_MD, "x.DS_Store": "kept", ".ds_store": "kept"},
            [".ds_store", "SKILL.md", "x.DS_Store"],
        ),
        (
            {"sop/": "", "__MACOSX/._sop": b"\x00", "sop/SKILL.md": _EXPENSE_MD, "__MACOSX/sop/._SKILL.md": b"\x00"},
            ["SKILL.md"],
        ),
        ({"sop/": "", "sop/SKILL.md": _EXPENSE_MD, "sop/references/": ""}, ["SKILL.md", "references"]),
        # macOS Finder "Compress" adds this metadata folder beside the skill's own root folder.
        (
            {"sop/SKILL.md": _EXPENSE_MD, "sop/references/policy.md": "Policy", "__MACOSX/sop/._SKILL.md": b"\x00"},
            ["SKILL.md", "references", "references/policy.md"],
        ),
    ],
    ids=["os-junk-dropped", "lookalike-names-kept", "wrapper-entry", "empty-directory-kept", "macos-metadata-folder"],
)
def test_import_keeps_skill_files_without_wrapper_or_os_junk(
    service: SkillManagementService, files: dict[str, str | bytes], paths: list[str]
) -> None:
    skill_id = _import_package(service, _zip_payload(files))
    assert [item["path"] for item in service.get_skill(tenant_id=TENANT, skill_id=skill_id)["files"]] == paths


def test_import_refused_for_a_taken_name_or_a_full_workspace_stores_no_files(
    service: SkillManagementService, tool_files: _FakeToolFileManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    existing_id = _new_skill(service)
    package = _package({"assets/logo.png": _LOGO})

    at_pre_check = _service_error(lambda: _import_package(service, package))
    monkeypatch.setattr(service, "_reject_taken_skill_name", lambda _session, **_kwargs: None)
    at_commit = _service_error(lambda: _import_package(service, package))
    monkeypatch.setattr("services.skill_management_service._MAX_SKILLS_PER_WORKSPACE", 1)
    workspace_full = _service_error(lambda: _import_package(service, _package({"x.png": _LOGO}, name="other-sop")))

    for error in (at_pre_check, at_commit):
        assert (error.code, error.message) == (SkillServiceErrorCode.SKILL_NAME_CONFLICT, "skill name already exists")
    assert at_pre_check.details == {SkillErrorDetail.SKILL_ID: existing_id}
    assert at_commit.details == {SkillErrorDetail.NAME: "expense-sop"}
    assert workspace_full.code == "skill_limit_exceeded"
    assert (_tool_file_ids(), tool_files.stored) == (set(), {})


def test_import_failure_after_upload_deletes_its_files_and_keeps_its_error_if_cleanup_fails(
    service: SkillManagementService, tool_files: _FakeToolFileManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    def fail(**_kwargs: object) -> None:
        assert tool_files.stored, "binaries are stored before the forced failure"
        raise _ForcedFailureError

    def broken_delete(key: str) -> None:
        raise OSError(key)

    monkeypatch.setattr(service, "_build_draft_rows_from_tree", fail)
    with pytest.raises(_ForcedFailureError):
        _import_package(service, _package({"assets/logo.png": _LOGO, "assets/chart.png": _CHART}))
    assert (_tool_file_ids(), tool_files.stored) == (set(), {})
    with session_factory.create_session() as session:
        assert session.scalar(select(func.count()).select_from(Skill)) == 0

    monkeypatch.setattr("services.skill_management_service.storage.delete", broken_delete)
    with pytest.raises(_ForcedFailureError):
        _import_package(service, _package({"assets/logo.png": _LOGO}))


def test_import_uploads_while_no_transaction_is_open(
    tool_files: _FakeToolFileManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    in_transaction_at_upload: list[bool] = []
    with session_factory.create_session() as session:
        record = _before(
            lambda: in_transaction_at_upload.append(session.in_transaction()), tool_files.create_file_by_raw
        )
        monkeypatch.setattr(tool_files, "create_file_by_raw", record)
        service = SkillManagementService(tool_file_manager=tool_files, session=session)
        _import_package(service, _package({"assets/logo.png": _LOGO}))
    assert in_transaction_at_upload == [False]


def test_overwrite_replaces_draft_and_syncs_metadata(service: SkillManagementService) -> None:
    skill_id = _import_package(service, _package({"old.md": b"old"}))
    before = service.update_metadata(
        tenant_id=TENANT, user_id=USER, skill_id=skill_id, payload=SkillMetadataPayload(icon="🔥", tags=["finance"])
    )
    skill_md = "---\nname: expense-sop\ndescription: New description\nmetadata:\n  display-name: New Display\n---\n"

    result = _overwrite_package(service, skill_id, _zip_payload({"SKILL.md": skill_md, "new.md": "new"}))

    assert (result["name"], result["description"]) == ("expense-sop", "New description")
    assert (result["display_name"], result["icon"]) == ("New Display", "🔥")
    assert result["tags"] == before["tags"]
    assert result["tags"]
    assert _draft_paths(skill_id) == ["SKILL.md", "new.md"]


def test_overwrite_without_a_display_name_takes_the_one_derived_from_the_name(service: SkillManagementService) -> None:
    payload = SkillCreatePayload(name="expense-sop", display_name="Console Title")
    created = service.create_skill(tenant_id=TENANT, user_id=USER, payload=payload)

    result = _overwrite_package(service, created["id"], _package({}))

    assert created["display_name"] == "Console Title"
    expected = SkillManagementService._display_name_from_frontmatter(metadata={}, name="expense-sop")
    assert result["display_name"] == expected == "Expense Sop"
    assert service.get_skill(tenant_id=TENANT, skill_id=created["id"])["display_name"] == expected


def _import_into(service: SkillManagementService, _skill_id: str, content: bytes) -> None:
    _import_package(service, content)


_NO_NAME = "---\ndescription: Expenses\n---\n"
_BAD_NAME = "---\nname: Expense SOP\ndescription: Expenses\n---\n"
_NO_DESCRIPTION = "---\nname: expense-sop\n---\n"


@pytest.mark.parametrize(
    ("send", "skill_md", "code", "details"),
    [
        (_import_into, _NO_NAME, SkillServiceErrorCode.MISSING_SKILL_NAME, _NAME_DETAILS),
        (_import_into, _BAD_NAME, SkillServiceErrorCode.INVALID_SKILL_NAME, _NAME_DETAILS),
        (_import_into, _NO_DESCRIPTION, SkillServiceErrorCode.MISSING_SKILL_DESCRIPTION, _DESCRIPTION_DETAILS),
        (_overwrite_package, _NO_NAME, SkillServiceErrorCode.MISSING_SKILL_NAME, _NAME_DETAILS),
        (_overwrite_package, _BAD_NAME, SkillServiceErrorCode.INVALID_SKILL_NAME, _NAME_DETAILS),
        (_overwrite_package, _NO_DESCRIPTION, SkillServiceErrorCode.MISSING_SKILL_DESCRIPTION, _DESCRIPTION_DETAILS),
        (
            _overwrite_package,
            _skill_md("other-sop"),
            SkillServiceErrorCode.SKILL_NAME_MISMATCH,
            {"expected": "expense-sop", "got": "other-sop"},
        ),
    ],
    ids=[
        "import-no-name",
        "import-bad-name",
        "import-no-description",
        "overwrite-no-name",
        "overwrite-bad-name",
        "overwrite-no-description",
        "mismatch",
    ],
)
def test_a_rejected_package_leaves_the_draft_and_storage_unchanged(
    service: SkillManagementService,
    tool_files: _FakeToolFileManager,
    send: Callable[[SkillManagementService, str, bytes], object],
    skill_md: str,
    code: str,
    details: dict[str, object],
) -> None:
    skill_id = _new_skill(service)
    paths_before = _draft_paths(skill_id)

    error = _service_error(lambda: send(service, skill_id, _zip_payload({"SKILL.md": skill_md, "x.png": _LOGO})))

    assert (error.code, error.status_code, error.details) == (code, 400, details)
    assert _draft_paths(skill_id) == paths_before
    assert service.get_skill(tenant_id=TENANT, skill_id=skill_id)["name"] == "expense-sop"
    assert (_tool_file_ids(), tool_files.stored) == (set(), {})


def test_overwrite_refuses_a_stale_draft_hash_an_unknown_skill_and_an_oversized_archive(
    service: SkillManagementService, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill_id = _new_skill(service)

    stale = _service_error(lambda: _overwrite_package(service, skill_id, b"never-parsed", expected_updated_at=1))
    unknown = _service_error(lambda: _overwrite_package(service, str(uuid4()), _package({})))
    apply_config_overrides(monkeypatch, UPLOAD_SKILL_FILE_SIZE_LIMIT=0)
    oversized = _service_error(lambda: _overwrite_package(service, skill_id, b"not-empty"))
    oversized_import = _service_error(lambda: _import_package(service, b"not-empty"))

    assert (stale.code, stale.status_code) == (SkillServiceErrorCode.SKILL_CONFLICT, 409)
    assert (unknown.code, unknown.status_code) == (SkillServiceErrorCode.SKILL_NOT_FOUND, 404)
    for error in (oversized, oversized_import):
        assert error.code == SkillServiceErrorCode.ARCHIVE_TOO_LARGE
        assert error.message == "skill archive is over 0 MiB"
    assert _tool_file_ids() == set()


def test_overwrite_and_restore_reuse_a_matching_binary_at_any_path_loading_it_once(
    service: SkillManagementService, tool_files: _FakeToolFileManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill_id, logo_id = _skill_with_logo(service)
    version = service.publish_skill(tenant_id=TENANT, user_id=USER, skill_id=skill_id, payload=SkillPublishPayload())
    ids_before = _tool_file_ids()
    loaded: list[str] = []

    def load_once(key: str) -> bytes:
        loaded.append(key)
        return tool_files.stored[key]

    monkeypatch.setattr("services.skill_management_service.storage.load_once", load_once)
    _overwrite_package(service, skill_id, _package({"assets/logo.png": _LOGO, "images/logo.png": _LOGO}, body="# New"))

    assert _draft_tool_file_ids(skill_id) == {"assets/logo.png": logo_id, "images/logo.png": logo_id}
    assert loaded == [_tool_file_key(logo_id)]
    assert any(
        "# New" in (file["content"] or "") for file in service.get_skill(tenant_id=TENANT, skill_id=skill_id)["files"]
    )

    restore = SkillRestorePayload(version_id=version["id"])
    restored = service.restore_version(tenant_id=TENANT, user_id=USER, skill_id=skill_id, payload=restore)

    assert _draft_tool_file_ids(skill_id) == {"assets/logo.png": logo_id}
    assert any("# Expenses" in (file["content"] or "") for file in restored["files"])
    assert _tool_file_ids() == ids_before


def test_overwrite_stores_a_new_file_for_changed_bytes_or_another_skills_binary(
    service: SkillManagementService,
) -> None:
    skill_id, logo_id = _skill_with_logo(service)
    other_id = _new_skill(service, "other-sop")

    _overwrite_package(service, skill_id, _package({"assets/logo.png": _CHART}))
    _overwrite_package(service, other_id, _package({"assets/logo.png": _LOGO}, name="other-sop"))

    chart_id = _draft_tool_file_ids(skill_id)["assets/logo.png"]
    other_logo_id = _draft_tool_file_ids(other_id)["assets/logo.png"]
    assert len({logo_id, chart_id, other_logo_id}) == 3
    assert _tool_file_ids() == {logo_id, chart_id, other_logo_id}


def test_overwrite_failure_after_upload_keeps_reused_files(
    service: SkillManagementService, tool_files: _FakeToolFileManager, monkeypatch: pytest.MonkeyPatch
) -> None:
    skill_id, logo_id = _skill_with_logo(service)
    stored_before = dict(tool_files.stored)

    def fail(_session: Session, **_kwargs: object) -> None:
        assert len(tool_files.stored) > len(stored_before), "the new binary is stored before the forced failure"
        raise _ForcedFailureError

    monkeypatch.setattr(service, "_replace_draft_rows", fail)
    with pytest.raises(_ForcedFailureError):
        _overwrite_package(service, skill_id, _package({"assets/logo.png": _LOGO, "assets/chart.png": _CHART}))

    assert (_tool_file_ids(), tool_files.stored) == ({logo_id}, stored_before)
    assert _draft_tool_file_ids(skill_id) == {"assets/logo.png": logo_id}


def _stored_tool_file(manager: _FakeToolFileManager, payload: bytes, *, tenant_id: str = TENANT) -> ToolFile:
    return manager.create_file_by_raw(
        user_id=USER, tenant_id=tenant_id, conversation_id=None, file_binary=payload, mimetype="image/png"
    )


def _unreadable_logo(manager: _FakeToolFileManager) -> str:
    tool_file = _stored_tool_file(manager, _LOGO)
    del manager.stored[tool_file.file_key]
    return tool_file.id


@pytest.mark.parametrize(
    "claimed_file",
    [
        pytest.param(lambda manager: _stored_tool_file(manager, _SAME_SIZE_AS_LOGO).id, id="bytes-differ"),
        pytest.param(lambda _manager: str(uuid4()), id="file-missing"),
        pytest.param(lambda manager: _stored_tool_file(manager, _LOGO, tenant_id=OTHER_TENANT).id, id="other-tenant"),
        pytest.param(_unreadable_logo, id="object-unreadable"),
    ],
)
def test_overwrite_reuses_only_a_file_whose_stored_bytes_match_the_draft_claim(
    service: SkillManagementService,
    tool_files: _FakeToolFileManager,
    claimed_file: Callable[[_FakeToolFileManager], str],
) -> None:
    skill_id, logo_id = _skill_with_logo(service)
    claimed_id = claimed_file(tool_files)
    # The logo row keeps claiming the logo's hash and size, but now names the claimed file.
    with session_factory.create_session() as session, session.begin():
        session.execute(
            update(SkillDraftFile).where(SkillDraftFile.tool_file_id == logo_id).values(tool_file_id=claimed_id)
        )
    ids_before, stored_before = _tool_file_ids(), dict(tool_files.stored)

    _overwrite_package(service, skill_id, _package({"assets/logo.png": _LOGO}))

    new_logo_id = _draft_tool_file_ids(skill_id)["assets/logo.png"]
    assert new_logo_id not in {claimed_id, logo_id}
    assert tool_files.stored[_tool_file_key(new_logo_id)] == _LOGO
    assert ids_before <= _tool_file_ids()
    assert stored_before.items() <= tool_files.stored.items()
