from collections.abc import Mapping, Sequence
from datetime import datetime

import pytest

from machinery.context import RequestContext
from services.workspace_member_query_service import (
    WorkspaceMemberQueryService,
    WorkspaceMemberRecord,
    WorkspaceMemberRole,
    WorkspaceMemberRoleSubject,
    WorkspaceMemberSummary,
)


def make_context() -> RequestContext:
    return RequestContext(
        request_id="request-1",
        trace_id="trace-1",
        account_id="actor-1",
        active_workspace_id="workspace-1",
    )


def make_member(
    member_id: str,
    *,
    status: str = "active",
    legacy_role: str = "normal",
) -> WorkspaceMemberRecord:
    created_at = datetime(2026, 1, 1)
    return WorkspaceMemberRecord(
        id=member_id,
        name=f"Member {member_id}",
        email=f"{member_id}@example.com",
        avatar=None,
        last_login_at=None,
        last_active_at=created_at,
        created_at=created_at,
        status=status,
        legacy_role=legacy_role,
    )


class RecordingMemberQuery:
    def __init__(self, records: Sequence[WorkspaceMemberRecord]) -> None:
        self.records = tuple(records)
        self.workspace_ids: list[str] = []

    def list_for_workspace(self, workspace_id: str) -> Sequence[WorkspaceMemberRecord]:
        self.workspace_ids.append(workspace_id)
        return self.records

    def member_page(
        self, workspace_id: str, *, page: int, limit: int, keyword: str
    ) -> tuple[tuple[WorkspaceMemberRecord, ...], int]:
        assert keyword == ""
        self.workspace_ids.append(workspace_id)
        start = (page - 1) * limit
        return self.records[start : start + limit], len(self.records)


class RecordingRoleResolver:
    def __init__(self, roles: Mapping[str, Sequence[WorkspaceMemberRole]]) -> None:
        self.roles = roles
        self.calls: list[tuple[str, str, tuple[WorkspaceMemberRoleSubject, ...]]] = []

    def resolve_many(
        self,
        workspace_id: str,
        actor_account_id: str,
        subjects: Sequence[WorkspaceMemberRoleSubject],
    ) -> Mapping[str, Sequence[WorkspaceMemberRole]]:
        self.calls.append((workspace_id, actor_account_id, tuple(subjects)))
        return self.roles


class FailingRoleResolver:
    def resolve_many(
        self,
        workspace_id: str,
        actor_account_id: str,
        subjects: Sequence[WorkspaceMemberRoleSubject],
    ) -> Mapping[str, Sequence[WorkspaceMemberRole]]:
        del workspace_id, actor_account_id, subjects
        raise RoleResolutionError


class RoleResolutionError(Exception):
    pass


def test_list_current_projects_members_and_merges_roles_by_account_id() -> None:
    active = make_member("active", legacy_role="owner")
    pending = make_member("pending", status="pending")
    members = RecordingMemberQuery([active, pending])
    roles = RecordingRoleResolver(
        {
            active.id: [
                WorkspaceMemberRole(id="workspace.owner", name="Owner"),
                WorkspaceMemberRole(id="workspace.editor", name="Editor"),
            ]
        }
    )
    service = WorkspaceMemberQueryService(members=members, roles=roles)

    result = service.list_current(make_context())

    by_id = {member.id: member for member in result}
    assert set(by_id) == {"active", "pending"}
    assert by_id["active"] == WorkspaceMemberSummary(
        id=active.id,
        name=active.name,
        email=active.email,
        avatar=active.avatar,
        last_login_at=active.last_login_at,
        last_active_at=active.last_active_at,
        created_at=active.created_at,
        role=active.legacy_role,
        roles=(
            WorkspaceMemberRole(id="workspace.owner", name="Owner"),
            WorkspaceMemberRole(id="workspace.editor", name="Editor"),
        ),
        status=active.status,
    )
    assert by_id["pending"].status == "pending"
    assert by_id["pending"].roles == ()
    assert members.workspace_ids == ["workspace-1"]
    assert roles.calls == [
        (
            "workspace-1",
            "actor-1",
            (
                WorkspaceMemberRoleSubject(account_id=active.id, legacy_role=active.legacy_role),
                WorkspaceMemberRoleSubject(account_id=pending.id, legacy_role=pending.legacy_role),
            ),
        )
    ]


def test_list_current_propagates_role_resolution_failure() -> None:
    members = RecordingMemberQuery([make_member("member-1")])
    service = WorkspaceMemberQueryService(members=members, roles=FailingRoleResolver())

    with pytest.raises(RoleResolutionError):
        service.list_current(make_context())


def test_list_current_page_only_resolves_roles_for_page_members() -> None:
    members = RecordingMemberQuery([make_member("a"), make_member("b")])
    roles = RecordingRoleResolver({})
    service = WorkspaceMemberQueryService(members=members, roles=roles)

    result, total = service.list_current_page(make_context(), page=2, limit=1, keyword="")

    assert total == 2
    assert [record.id for record in result] == ["b"]
    assert [subject.account_id for subject in roles.calls[0][2]] == ["b"]
