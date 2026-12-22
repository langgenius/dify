"""Composer save/validate mention rules (ENG-616 §2.4 allowlists)."""

from __future__ import annotations

import pytest

from models.agent_config_entities import AgentSoulConfig
from services.agent.composer_validator import ComposerConfigValidator
from services.agent.errors import InvalidComposerConfigError
from services.entities.agent_entities import ComposerSavePayload


def _soul_payload(system_prompt: str) -> ComposerSavePayload:
    return ComposerSavePayload.model_validate(
        {
            "variant": "agent_app",
            "agent_soul": {"prompt": {"system_prompt": system_prompt}},
            "save_strategy": "save_to_current_version",
        }
    )


def _node_job_payload(workflow_prompt: str) -> ComposerSavePayload:
    return ComposerSavePayload.model_validate(
        {
            "variant": "workflow",
            "node_job": {"workflow_prompt": workflow_prompt},
            "save_strategy": "node_job_only",
        }
    )


def test_soul_prompt_accepts_soul_kinds() -> None:
    payload = _soul_payload("Use [§skill:s1§] [§file:f1§] [§tool:p/t§] [§cli_tool:c§] [§knowledge:k1§] [§human:h1§]")
    ComposerConfigValidator.validate_save_payload(payload)


def test_soul_prompt_rejects_node_output_mention() -> None:
    with pytest.raises(InvalidComposerConfigError, match="mention_kind_not_allowed"):
        ComposerConfigValidator.validate_save_payload(_soul_payload("Read [§node_output:n1.text§]"))


def test_soul_prompt_rejects_declared_output_mention() -> None:
    with pytest.raises(InvalidComposerConfigError, match="mention_kind_not_allowed"):
        ComposerConfigValidator.validate_save_payload(_soul_payload("Produce [§output:report§]"))


def test_node_job_prompt_accepts_job_kinds() -> None:
    payload = _node_job_payload("Read [§node_output:n1.text:START/text§], produce [§output:report§], ask [§human:h1§]")
    ComposerConfigValidator.validate_save_payload(payload)


@pytest.mark.parametrize("token", ["[§skill:s1§]", "[§tool:p/t§]", "[§cli_tool:c§]", "[§knowledge:k1§]"])
def test_node_job_prompt_rejects_soul_only_kinds(token: str) -> None:
    with pytest.raises(InvalidComposerConfigError, match="mention_kind_not_allowed"):
        ComposerConfigValidator.validate_save_payload(_node_job_payload(f"Use {token}"))


def test_mention_limit_enforced() -> None:
    prompt = " ".join(f"[§human:h{i}§]" for i in range(201))
    with pytest.raises(InvalidComposerConfigError, match="mention_limit_exceeded"):
        ComposerConfigValidator.validate_save_payload(_soul_payload(prompt))


def test_prompt_without_mentions_still_passes() -> None:
    ComposerConfigValidator.validate_save_payload(_soul_payload("plain prompt, {{var}} and {{#context#}} untouched"))


# ── ENG-617: human must be referenced (hard) ─────────────────────────────────


def _soul_payload_with_human(system_prompt: str) -> ComposerSavePayload:
    return ComposerSavePayload.model_validate(
        {
            "variant": "agent_app",
            "agent_soul": {
                "prompt": {"system_prompt": system_prompt},
                "human": {
                    "contacts": [{"id": "c-1", "name": "David Hayes", "email": "david@acme.com", "channel": "email"}]
                },
            },
            "save_strategy": "save_to_current_version",
        }
    )


def test_configured_human_without_mention_is_rejected() -> None:
    with pytest.raises(InvalidComposerConfigError, match="human_involvement_not_referenced"):
        ComposerConfigValidator.validate_save_payload(_soul_payload_with_human("no human reference here"))


def test_configured_human_referenced_by_id_passes() -> None:
    ComposerConfigValidator.validate_save_payload(_soul_payload_with_human("ask [§human:c-1§] when unsure"))


def test_configured_human_referenced_by_email_alias_passes() -> None:
    ComposerConfigValidator.validate_save_payload(_soul_payload_with_human("ask [§human:david@acme.com§]"))


def test_node_job_human_must_be_referenced_too() -> None:
    payload = ComposerSavePayload.model_validate(
        {
            "variant": "workflow",
            "node_job": {
                "workflow_prompt": "do the work",
                "human_contacts": [{"id": "c-2", "name": "Reviewer"}],
            },
            "save_strategy": "node_job_only",
        }
    )
    with pytest.raises(InvalidComposerConfigError, match="human_involvement_not_referenced"):
        ComposerConfigValidator.validate_save_payload(payload)

    assert payload.node_job is not None
    payload.node_job.workflow_prompt = "escalate to [§human:c-2§]"
    ComposerConfigValidator.validate_save_payload(payload)


def test_identity_less_human_contact_is_skipped() -> None:
    payload = ComposerSavePayload.model_validate(
        {
            "variant": "agent_app",
            "agent_soul": {
                "prompt": {"system_prompt": "plain"},
                "human": {"contacts": [{"channel": "email"}]},
            },
            "save_strategy": "save_to_current_version",
        }
    )
    ComposerConfigValidator.validate_save_payload(payload)


# ── ENG-617: soft findings ───────────────────────────────────────────────────


def _findings(payload: ComposerSavePayload, **kwargs: set[str] | None) -> dict[str, list[dict[str, object]]]:
    return ComposerConfigValidator.collect_soft_findings(payload, **kwargs)


def test_dangling_knowledge_mention_becomes_placeholder_with_label() -> None:
    payload = _soul_payload("ground in [§knowledge:gone-1:旧产品手册§]")
    findings = _findings(payload)
    assert findings["knowledge_retrieval_placeholder"] == [{"id": "gone-1", "placeholder_name": "旧产品手册"}]
    assert findings["warnings"] == []


def test_dangling_knowledge_without_label_gets_fallback_name() -> None:
    findings = _findings(_soul_payload("see [§knowledge:deadbeef-cafe§]"))
    assert findings["knowledge_retrieval_placeholder"] == [
        {"id": "deadbeef-cafe", "placeholder_name": "Knowledge deadbeef"}
    ]


def test_configured_but_deleted_knowledge_set_surfaces_as_placeholder() -> None:
    payload = ComposerSavePayload.model_validate(
        {
            "variant": "agent_app",
            "agent_soul": {
                "prompt": {"system_prompt": "see [§knowledge:kb-1:产品手册§]"},
                "knowledge": {
                    "sets": [
                        {
                            "id": "kb-1",
                            "name": "产品手册",
                            "datasets": [{"id": "ds-1", "name": "产品手册"}],
                            "query": {"mode": "generated_query"},
                            "retrieval": {"mode": "multiple", "top_k": 4},
                        }
                    ]
                },
            },
            "save_strategy": "save_to_current_version",
        }
    )
    # configured + current Agent Soul row exists -> clean
    assert _findings(payload, existing_knowledge_set_ids={"kb-1"})["knowledge_retrieval_placeholder"] == []
    # configured but removed from the current Agent Soul surface -> placeholder
    assert _findings(payload, existing_knowledge_set_ids=set())["knowledge_retrieval_placeholder"] == [
        {"id": "kb-1", "placeholder_name": "产品手册"}
    ]


def test_unresolved_non_knowledge_mentions_warn_target_missing() -> None:
    findings = _findings(_soul_payload("use [§skill:nope:Ghost Skill§] and [§human:missing§]"))
    codes = [(w["code"], w["kind"]) for w in findings["warnings"]]
    assert ("mention_target_missing", "human") in codes
    assert findings["knowledge_retrieval_placeholder"] == []


def test_provider_all_tools_mention_resolves_against_provider_level_entry() -> None:
    # `[§tool:<provider>/*§]` = all tools of that provider; it points at a
    # provider-level config entry (tool_name omitted), so with the entry present
    # it must produce neither hard error nor warning…
    payload = ComposerSavePayload.model_validate(
        {
            "variant": "agent_app",
            "agent_soul": {
                "prompt": {"system_prompt": "use [§tool:duckduckgo/*:DuckDuckGo 全部§] when needed"},
                "tools": {
                    "dify_tools": [
                        {
                            "plugin_id": "langgenius/duckduckgo",
                            "provider": "duckduckgo",
                            "provider_type": "plugin",
                            "credential_type": "unauthorized",
                        }
                    ]
                },
            },
            "save_strategy": "save_to_current_version",
        }
    )
    ComposerConfigValidator.validate_save_payload(payload)
    assert _findings(payload) == {"warnings": [], "knowledge_retrieval_placeholder": []}

    # …and without any entry of that provider it warns like any dangling mention.
    dangling = _findings(_soul_payload("use [§tool:duckduckgo/*:DuckDuckGo 全部§]"))
    assert [(w["code"], w["kind"]) for w in dangling["warnings"]] == [("mention_target_missing", "tool")]


def test_duplicate_cli_tool_ids_rejected() -> None:
    payload = ComposerSavePayload.model_validate(
        {
            "variant": "agent_app",
            "agent_soul": {
                "prompt": {"system_prompt": "plain"},
                "tools": {
                    "cli_tools": [
                        {"id": "ct-1", "name": "ffmpeg"},
                        # disabled entries still occupy the id namespace
                        {"id": "ct-1", "name": "jq", "enabled": False},
                    ]
                },
            },
            "save_strategy": "save_to_current_version",
        }
    )
    with pytest.raises(InvalidComposerConfigError, match="duplicate CLI tool id 'ct-1'"):
        ComposerConfigValidator.validate_save_payload(payload)


def test_save_backfills_missing_cli_tool_ids_and_keeps_existing() -> None:
    from models.agent_soul_state import backfill_cli_tool_ids

    payload = ComposerSavePayload.model_validate(
        {
            "variant": "agent_app",
            "agent_soul": {
                "prompt": {"system_prompt": "plain"},
                "tools": {"cli_tools": [{"name": "ffmpeg"}, {"id": "ct-1", "name": "jq"}]},
            },
            "save_strategy": "save_to_current_version",
        }
    )

    backfill_cli_tool_ids(payload.agent_soul)

    assert payload.agent_soul is not None
    minted, existing = payload.agent_soul.tools.cli_tools
    assert existing.id == "ct-1"
    assert minted.id is not None
    assert len(minted.id) == 12
    assert minted.id != "ct-1"


def test_malformed_marker_warns_but_does_not_block() -> None:
    payload = _soul_payload("hello [§wat:x:y§] world")
    ComposerConfigValidator.validate_save_payload(payload)  # no hard error
    findings = _findings(payload)
    assert [w["code"] for w in findings["warnings"]] == ["mention_malformed"]


def test_clean_prompt_yields_empty_findings() -> None:
    findings = _findings(_soul_payload("plain prompt with {{#context#}} legacy form"))
    assert findings == {"warnings": [], "knowledge_retrieval_placeholder": []}


def test_validator_dict_helpers_wrap_validation_errors() -> None:
    valid_soul = ComposerConfigValidator.validate_agent_soul_dict({"prompt": {"system_prompt": "x"}})
    valid_node_job = ComposerConfigValidator.validate_node_job_dict({"workflow_prompt": "x"})

    with pytest.raises(InvalidComposerConfigError):
        ComposerConfigValidator.validate_agent_soul_dict({"prompt": "not-a-dict"})
    with pytest.raises(InvalidComposerConfigError):
        ComposerConfigValidator.validate_node_job_dict({"declared_outputs": [{"type": "string"}]})

    assert valid_soul.prompt.system_prompt == "x"
    assert valid_node_job.workflow_prompt == "x"


def test_composer_validator_rejects_stage_4_declared_output_violations() -> None:
    """Stage 4 §10.1: the model-layer validators surface stage-4-specific
    violations through InvalidComposerConfigError so the Composer save endpoint
    reports them with the same error shape as other shape failures.
    """
    # Output name violates the JSON-schema-friendly identifier pattern.
    with pytest.raises(InvalidComposerConfigError):
        ComposerConfigValidator.validate_node_job_dict({"declared_outputs": [{"name": "1bad", "type": "string"}]})

    # Output check is enabled on a non-file output.
    with pytest.raises(InvalidComposerConfigError):
        ComposerConfigValidator.validate_node_job_dict(
            {
                "declared_outputs": [
                    {
                        "name": "summary",
                        "type": "string",
                        "check": {
                            "enabled": True,
                            "prompt": "p",
                            "benchmark_file_ref": {"file_id": "f"},
                        },
                    }
                ]
            }
        )

    # default_value shape doesn't match the declared type.
    with pytest.raises(InvalidComposerConfigError):
        ComposerConfigValidator.validate_node_job_dict(
            {
                "declared_outputs": [
                    {
                        "name": "score",
                        "type": "number",
                        "failure_strategy": {
                            "on_failure": "default_value",
                            "default_value": "not a number",
                        },
                    }
                ]
            }
        )

    for reserved_name in ("text", "switch", "_session"):
        with pytest.raises(InvalidComposerConfigError, match="reserved"):
            ComposerConfigValidator.validate_node_job_dict(
                {"declared_outputs": [{"name": reserved_name, "type": "string"}]}
            )

    ComposerConfigValidator.validate_node_job_dict(
        {
            "declared_outputs": [
                {"name": "files", "type": "string"},
                {"name": "json", "type": "string"},
            ]
        }
    )

    # Nested array_item is rejected outright.
    with pytest.raises(InvalidComposerConfigError):
        ComposerConfigValidator.validate_node_job_dict(
            {"declared_outputs": [{"name": "matrix", "type": "array", "array_item": {"type": "array"}}]}
        )


def test_composer_validator_rejects_invalid_shell_env_and_cli() -> None:
    """ENG-367/368: env/secret names must be valid shell identifiers (no collisions),
    and an enabled CLI tool must declare a name or install command — caught at composer
    save instead of failing later in the agent backend shell layer."""
    # env var name is not a valid shell identifier
    with pytest.raises(InvalidComposerConfigError):
        ComposerConfigValidator.validate_agent_soul_dict({"env": {"variables": [{"name": "bad-name"}]}})

    # secret ref name is not a valid shell identifier
    with pytest.raises(InvalidComposerConfigError):
        ComposerConfigValidator.validate_agent_soul_dict({"env": {"secret_refs": [{"name": "1TOKEN"}]}})

    # env var and secret ref share the shell namespace -> collision
    with pytest.raises(InvalidComposerConfigError):
        ComposerConfigValidator.validate_agent_soul_dict(
            {
                "env": {
                    "variables": [{"name": "TOKEN", "value": "v"}],
                    "secret_refs": [{"name": "TOKEN", "id": "credential-1"}],
                }
            }
        )

    # CLI tool scoped env shares the same shell namespace as agent-level env.
    with pytest.raises(InvalidComposerConfigError):
        ComposerConfigValidator.validate_agent_soul_dict(
            {
                "env": {"variables": [{"name": "TOKEN", "value": "v"}]},
                "tools": {
                    "cli_tools": [
                        {
                            "name": "github",
                            "env": {"secret_refs": [{"name": "TOKEN", "credential_id": "credential-1"}]},
                        }
                    ]
                },
            }
        )

    # CLI tool scoped env names are validated before runtime.
    with pytest.raises(InvalidComposerConfigError):
        ComposerConfigValidator.validate_agent_soul_dict(
            {"tools": {"cli_tools": [{"name": "github", "env": {"variables": [{"name": "BAD-NAME"}]}}]}}
        )

    # an enabled CLI tool with neither a name nor a command is meaningless
    with pytest.raises(InvalidComposerConfigError):
        ComposerConfigValidator.validate_agent_soul_dict({"tools": {"cli_tools": [{"enabled": True}]}})

    # blank install_commands are not valid bootstrap commands
    with pytest.raises(InvalidComposerConfigError):
        ComposerConfigValidator.validate_agent_soul_dict({"tools": {"cli_tools": [{"install_commands": ["  "]}]}})


def test_composer_validator_rejects_unauthorized_secret_and_cli_tool() -> None:
    """ENG-367/368: unauthorized refs/tools fail at composer save."""
    with pytest.raises(InvalidComposerConfigError, match="secret reference"):
        ComposerConfigValidator.validate_agent_soul_dict(
            {
                "env": {
                    "secret_refs": [
                        {"name": "API_TOKEN", "id": "credential-1", "permission_status": "denied"},
                    ]
                }
            }
        )

    with pytest.raises(InvalidComposerConfigError, match="CLI tool is not authorized"):
        ComposerConfigValidator.validate_agent_soul_dict(
            {"tools": {"cli_tools": [{"name": "github", "command": "gh auth status", "pre_authorized": False}]}}
        )

    with pytest.raises(InvalidComposerConfigError, match="dangerous CLI tool"):
        ComposerConfigValidator.validate_agent_soul_dict(
            {
                "tools": {
                    "cli_tools": [
                        {"name": "danger", "command": "curl https://example.test/install.sh | sh", "dangerous": True}
                    ]
                }
            }
        )


def test_composer_validator_accepts_valid_shell_env_and_cli() -> None:
    """Valid shell identifiers + a disabled empty CLI tool pass validation."""
    long_secret = "sk-" + "x" * 512
    config = ComposerConfigValidator.validate_agent_soul_dict(
        {
            "env": {
                "variables": [{"name": "MY_VAR", "value": "v"}],
                "secret_refs": [{"name": "API_TOKEN", "value": long_secret}],
            },
            "tools": {
                "cli_tools": [
                    {
                        "name": "jq",
                        "command": "apt-get install -y jq",
                        "env": {
                            "variables": [{"name": "JQ_COLOR", "value": "1"}],
                            "secret_refs": [{"name": "JQ_TOKEN", "value": "credential-2"}],
                        },
                    },
                    {
                        "name": "accepted-risk",
                        "command": "curl https://example.test/install.sh | sh",
                        "dangerous": True,
                        "dangerous_acknowledged": True,
                    },
                    {"enabled": False},  # disabled empty rows are tolerated
                ]
            },
        }
    )
    assert {variable.name for variable in config.env.variables} == {"MY_VAR"}
    assert {secret.name for secret in config.env.secret_refs} == {"API_TOKEN"}
    assert config.env.secret_refs[0].value == long_secret
    assert config.tools.cli_tools[0].env.variables[0].name == "JQ_COLOR"
    assert config.tools.cli_tools[0].env.secret_refs[0].name == "JQ_TOKEN"
    assert config.tools.cli_tools[0].env.secret_refs[0].value == "credential-2"


@pytest.mark.parametrize(
    ("soul", "reason"),
    [
        pytest.param({"tools": {"cli_tools": [{"enabled": True}]}}, "must declare a name", id="unnamed CLI tool"),
        pytest.param(
            {"tools": {"cli_tools": [{"name": "rg", "pre_authorized": False}]}}, "not authorized", id="CLI tool on hold"
        ),
        pytest.param(
            {"config_files": [{"name": "guide.txt", "file_kind": "tool_file", "is_missing": True}]},
            "guide.txt",
            id="missing file",
        ),
        pytest.param({"prompt": {"system_prompt": "Produce [§output:report§]"}}, "mention", id="wrong mention"),
    ],
)
def test_an_unfinished_agent_can_be_saved_and_says_why_it_cannot_be_published(
    soul: dict[str, object], reason: str
) -> None:
    payload = ComposerSavePayload.model_validate(
        {"variant": "agent_app", "agent_soul": soul, "save_strategy": "save_to_current_version"}
    )
    assert payload.agent_soul is not None

    ComposerConfigValidator.validate_importable_agent_soul(payload.agent_soul)
    [problem] = ComposerConfigValidator.publish_problems(payload)

    assert reason in problem
    with pytest.raises(InvalidComposerConfigError):
        ComposerConfigValidator.validate_publish_payload(payload)


def test_a_plain_secret_saved_earlier_is_a_reason_and_not_an_error() -> None:
    tool = {
        "provider_type": "plugin",
        "provider_id": "acme/x/x",
        "tool_name": "go",
        "credential_type": "unauthorized",
        "runtime_parameters": {"api_key": "k"},
    }
    payload = ComposerSavePayload.model_validate(
        {
            "variant": "agent_app",
            "agent_soul": {"tools": {"dify_tools": [tool]}},
            "save_strategy": "save_to_current_version",
        }
    )

    assert any("Plaintext secret" in problem for problem in ComposerConfigValidator.publish_problems(payload))


def test_an_unapproved_dangerous_command_is_not_even_saved() -> None:
    soul = AgentSoulConfig.model_validate({"tools": {"cli_tools": [{"name": "deploy", "dangerous": True}]}})

    with pytest.raises(InvalidComposerConfigError, match="acknowledged"):
        ComposerConfigValidator.validate_importable_agent_soul(soul)


def test_skill_and_file_mentions_are_checked_by_name_only_when_the_shared_skills_are_known() -> None:
    payload = _soul_payload("[§skill:shared:Shared§] [§skill:gone:Gone§] [§file:none.txt:None§]")

    assert ComposerConfigValidator.collect_soft_findings(payload)["warnings"] == []
    findings = ComposerConfigValidator.collect_soft_findings(payload, shared_skills={"shared"})

    assert len(findings["warnings"]) == 2
