from models.agent_config_entities import AgentSoulConfig
from services.agent.dsl_entities import AgentPackage, AgentPackageMetadata, make_portable_agent_soul
from services.agent.package_soul import keep_hidden_soul_values, resolve_package_soul
from services.agent.package_store import PackageSoulFacts

_SPACE = "22222222-2222-4222-8222-222222222222"
_NO_FACTS = PackageSoulFacts(dataset_ids=frozenset(), tool_file_ids=frozenset(), upload_file_ids=frozenset())


def _connected() -> AgentSoulConfig:
    return AgentSoulConfig.model_validate(
        {
            "tools": {
                "dify_tools": [
                    {
                        "provider_id": "slack",
                        "provider_type": "builtin",
                        "tool_name": "post",
                        "credential_type": "oauth2",
                        "credential_ref": {"type": "tool", "id": "acct-1", "provider": "slack"},
                    }
                ]
            },
            "env": {"secret_refs": [{"name": "API_KEY", "id": "sec-1"}]},
            "human": {"contacts": [{"name": "Kim", "email": "kim@example.com", "contact_id": "person-1"}]},
            "knowledge": {"spaces": [{"id": "kb", "control_space_id": _SPACE, "name": "Handbook"}]},
        }
    )


def _resolve(soul: AgentSoulConfig, previous: AgentSoulConfig | None) -> tuple[AgentSoulConfig, list[str]]:
    resolved, warnings = resolve_package_soul(
        package=AgentPackage(metadata=AgentPackageMetadata(name="Helper"), soul=soul),
        package_path="agent_packages.helper",
        facts=_NO_FACTS,
        previous=previous,
    )
    return resolved, [warning.code for warning in warnings]


def test_an_updated_agent_left_as_exported_keeps_its_connections_and_needs_nothing() -> None:
    saved = _connected()
    sent = make_portable_agent_soul(saved)

    resolved, warnings = _resolve(keep_hidden_soul_values(saved, sent), previous=saved)

    assert resolved == saved
    assert warnings == []


def test_an_updated_agent_is_warned_only_about_what_it_lost() -> None:
    saved = _connected()
    sent = make_portable_agent_soul(saved).model_copy(deep=True)
    sent.tools.dify_tools[0].tool_name = "list_channels"
    sent.knowledge.spaces[0].control_space_id = "33333333-3333-4333-8333-333333333333"

    resolved, warnings = _resolve(keep_hidden_soul_values(saved, sent), previous=saved)

    assert warnings == ["agent_tool_authorization_required", "agent_knowledge_fs_rebind_required"]
    assert resolved.env.secret_refs[0].id == "sec-1"


def test_a_new_agent_always_needs_reconnecting() -> None:
    resolved, warnings = _resolve(_connected(), previous=None)

    assert warnings == [
        "agent_tool_authorization_required",
        "agent_secret_required",
        "agent_human_contact_unresolved",
        "agent_knowledge_fs_rebind_required",
    ]
    assert resolved.knowledge.spaces[0].is_missing
