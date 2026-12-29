"""The difyctl skill's list of placeholders says what the server reads."""

import re
from pathlib import Path

from core.workflow.system_variables import SystemVariableKey
from services.agent.prompt_mentions import (
    NODE_JOB_PROMPT_ALLOWED_KINDS,
    SOUL_PROMPT_ALLOWED_KINDS,
    MentionKind,
    parse_prompt_mentions,
)

_PAGE = Path(__file__).resolve().parents[5] / "skills/difyctl/references/build-workflow/placeholders.md"
_SOUL_SECTION = "Mentions in an Agent's system prompt"
_TASK_SECTION = "Mentions in an Agent step's task"

# Set only for knowledge pipelines, or never offered by the editor.
_NOT_FOR_APPS = {
    SystemVariableKey.DOCUMENT_ID,
    SystemVariableKey.ORIGINAL_DOCUMENT_ID,
    SystemVariableKey.BATCH,
    SystemVariableKey.DATASET_ID,
    SystemVariableKey.DATASOURCE_TYPE,
    SystemVariableKey.DATASOURCE_INFO,
    SystemVariableKey.INVOKE_FROM,
}


def _section(title: str) -> str:
    return _PAGE.read_text(encoding="utf-8").split(f"\n## {title}\n")[1].split("\n## ")[0]


def _mentioned(title: str) -> set[MentionKind]:
    return {mention.kind for mention in parse_prompt_mentions(_section(title))}


def test_the_page_lists_every_mention_a_system_prompt_may_hold() -> None:
    assert _mentioned(_SOUL_SECTION) == SOUL_PROMPT_ALLOWED_KINDS


def test_the_page_lists_every_mention_a_task_may_hold_but_the_old_one_for_values() -> None:
    assert _mentioned(_TASK_SECTION) == NODE_JOB_PROMPT_ALLOWED_KINDS - {MentionKind.NODE_OUTPUT}


def test_the_page_lists_every_system_variable_an_app_can_read() -> None:
    listed = set(re.findall(r"`sys\.([a-z_]+)`", _section("System variables")))
    assert listed == set(SystemVariableKey) - _NOT_FOR_APPS
