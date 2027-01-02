"""Prompt mention and workflow-marker parsing helpers for Agent surfaces.

Slash-menu insertions are stored inline as mention tokens:

    [§<kind>:<id>[:<label>]§]

Those tokens point at Agent-owned config such as Soul tools/knowledge/humans or
workflow task config such as ``previous_node_output_refs`` / ``declared_outputs``.
Runtime mention expansion is owned by the run-request builders.

Workflow Agent tasks also carry frontend workflow variable markers:

    {{#<node-id>.<output>[.<child>...]#}}

Those frontend markers are a separate path from slash-reference expansion. They
are parsed by ``core.agent.workflow_references``, re-exported here to derive
``previous_node_output_refs`` and referenced workflow context variables
(``sys``, ``env``, ``conversation``, ``rag``) from the current task text. The
markers remain literal in the workflow task prompt, while their resolved values
appear under the workflow context prompt's ``Previous node outputs:`` and
``Workflow variables:`` sections. Legacy ``[§node_output:...§]`` mention syntax
is not part of that derivation path.

Frontend output blocks still accept a legacy bare ``§output:...§`` form during
migrations, so the mention parser keeps that alias for output mentions only.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from core.agent.workflow_references import (
    WORKFLOW_CONTEXT_VARIABLE_PREFIXES,
    WORKFLOW_NODE_OUTPUT_RESERVED_PREFIXES,
    extract_workflow_context_variable_selectors,
    extract_workflow_node_output_selectors,
    extract_workflow_variable_selectors,
    workflow_previous_node_output_refs_from_selectors,
)
from libs.agent_prompt_tokens import MAX_MENTION_LABEL_LENGTH, agent_mention_tokens, is_uuid_agent_output_alias
from models.agent_config_entities import (
    AgentHumanContactConfig,
    AgentSoulConfig,
    DeclaredOutputConfig,
    DeclaredOutputType,
    WorkflowNodeJobConfig,
    WorkflowPreviousNodeOutputRef,
    effective_declared_outputs,
)


class MentionKind(StrEnum):
    SKILL = "skill"
    FILE = "file"
    TOOL = "tool"
    CLI_TOOL = "cli_tool"
    KNOWLEDGE = "knowledge"
    HUMAN = "human"
    AGENT = "agent"
    NODE_OUTPUT = "node_output"
    OUTPUT = "output"


MENTION_PATTERN = re.compile(
    r"(?:\[§(?P<reversed_output_id>[^:§]+?):(?P<reversed_output_label>[^:§]*?):(?P<reversed_output_kind>output)§\])"
    r"|"
    r"(?:\[§(?P<bracket_kind>skill|file|tool|cli_tool|knowledge|human|agent|node_output|output):"
    r"(?P<bracket_id>[^:§]+?)(?::(?P<bracket_label>[^§]*?))?§\])"
    r"|(?:§(?P<legacy_kind>output):(?P<legacy_id>[^:§]+?)(?::(?P<legacy_label>[^§]*?))?§)"
)
# Anything mention-shaped (``[§word:…§]``) that the strict pattern did not consume
# — unknown kinds, malformed bodies. The ``§`` wrapper + a kind-word + ``:``
# requirement keeps legacy ``{{#histories#}}`` / ``{{var}}`` template forms and
# ordinary bracketed text out of scope.
_RESIDUAL_MENTION_PATTERN = re.compile(r"\[§([A-Za-z_][A-Za-z0-9_]*:[^§]*?)§\]")

MAX_MENTIONS_PER_PROMPT = 200
# Mention ids are bounded independently of their owning configuration schema.
MAX_MENTION_REF_ID_LENGTH = 6144

# Reserved ``tool`` mention id suffix: ``<provider>/*`` means "every tool of this
# provider" (a provider hosts many tools, like an MCP server). Single tools use
# ``<provider>/<tool_name>``, so ``*`` can never collide with a real tool name.
# The mention points at a provider-level config entry (``tool_name`` omitted in
# ``tools.dify_tools``); the runtime expands that entry into all of the
# provider's tools.
ALL_PROVIDER_TOOLS_SUFFIX = "*"

# Per-surface allowlists (design §2.4): the soul prompt may only reference
# soul-owned entities; the persisted workflow task prompt may only reference
# run-scoped ones.
SOUL_PROMPT_ALLOWED_KINDS = frozenset(
    {
        MentionKind.SKILL,
        MentionKind.FILE,
        MentionKind.TOOL,
        MentionKind.CLI_TOOL,
        MentionKind.KNOWLEDGE,
        MentionKind.HUMAN,
        MentionKind.AGENT,
    }
)
NODE_JOB_PROMPT_ALLOWED_KINDS = frozenset({MentionKind.NODE_OUTPUT, MentionKind.OUTPUT, MentionKind.HUMAN})


@dataclass(frozen=True, slots=True)
class PromptMention:
    kind: MentionKind
    ref_id: str
    label: str | None
    start: int
    end: int
    raw: str


# Returns the model-readable replacement for a mention, or None when the id does
# not resolve (the expander then degrades to label/id).
MentionResolver = Callable[[PromptMention], str | None]


def _mention_groups(match: re.Match[str]) -> tuple[str, str, str | None]:
    """Resolve the legacy Output overlap while retaining UUID-based Agent references.

    A current Agent token whose label is ``output`` matches the legacy regex
    branch too. Only a valid UUID in its ID slot selects the Agent meaning;
    legacy Output names such as ``agent:Legacy title:output`` keep working.
    """
    if match.group("reversed_output_kind"):
        ref_id = match.group("reversed_output_id")
        label = match.group("reversed_output_label")
        if is_uuid_agent_output_alias(ref_id, label):
            return MentionKind.AGENT.value, label, MentionKind.OUTPUT.value
        return MentionKind.OUTPUT.value, ref_id, label
    kind = match.group("bracket_kind") or match.group("legacy_kind")
    ref_id = match.group("bracket_id") or match.group("legacy_id")
    label = match.group("bracket_label") or match.group("legacy_label")
    return kind, ref_id, label


def parse_prompt_mentions(prompt: str) -> list[PromptMention]:
    """Extract well-formed mentions. Oversized id/label tokens are skipped here
    (treated as malformed) — the runtime scrub still degrades them safely."""
    mentions: list[PromptMention] = []
    for match in MENTION_PATTERN.finditer(prompt or ""):
        kind, ref_id, label = _mention_groups(match)
        if len(ref_id) > MAX_MENTION_REF_ID_LENGTH or (label is not None and len(label) > MAX_MENTION_LABEL_LENGTH):
            continue
        mentions.append(
            PromptMention(
                kind=MentionKind(kind),
                ref_id=ref_id,
                label=label or None,
                start=match.start(),
                end=match.end(),
                raw=match.group(0),
            )
        )
    return mentions


def agent_mention_ids(prompt: str) -> tuple[str, ...]:
    """Return Agent IDs in textual order, retaining repeated and unresolved references.

    Valid UUID spellings share a canonical identity. Invalid IDs remain literal
    so callers can report a missing reference without changing the saved text.
    Other mention kinds and their legacy grammar are unaffected.
    """

    def _canonical_id(ref_id: str) -> str:
        try:
            return str(UUID(ref_id))
        except ValueError:
            return ref_id

    return tuple(
        _canonical_id(mention.ref_id) for mention in parse_prompt_mentions(prompt) if mention.kind == MentionKind.AGENT
    )


def invalid_agent_mention_ids(agent_soul: AgentSoulConfig) -> list[str]:
    """Return absent candidate IDs once in first-mention order without mutating the Soul.

    This is membership validation only; target visibility and availability are
    resolved separately. Removing a candidate never deletes its prompt tokens.
    """
    candidate_ids = {candidate.agent_id for candidate in agent_soul.call_agents}
    return list(
        dict.fromkeys(
            ref_id for ref_id in agent_mention_ids(agent_soul.prompt.system_prompt) if ref_id not in candidate_ids
        )
    )


def expand_prompt_mentions(prompt: str, resolver: MentionResolver) -> str:
    """Replace every mention with resolver output, degrading unresolved ones to
    their label (then id), and scrub any residual mention-shaped marker so no
    frontend-internal token ever reaches the model."""
    if not prompt:
        return prompt

    def _replace(match: re.Match[str]) -> str:
        kind, ref_id, label = _mention_groups(match)
        label = label or None
        fallback = (label or ref_id)[:MAX_MENTION_LABEL_LENGTH]
        if len(ref_id) > MAX_MENTION_REF_ID_LENGTH or (label is not None and len(label) > MAX_MENTION_LABEL_LENGTH):
            return fallback
        mention = PromptMention(
            kind=MentionKind(kind),
            ref_id=ref_id,
            label=label,
            start=match.start(),
            end=match.end(),
            raw=match.group(0),
        )
        resolved = resolver(mention)
        if resolved is None or not resolved.strip():
            return fallback
        return resolved

    return scrub_mention_markers(MENTION_PATTERN.sub(_replace, prompt))


def find_malformed_mention_markers(prompt: str) -> list[str]:
    """Mention-shaped markers the strict grammar does not accept (unknown kind,
    oversized id/label, broken body). Soft-flagged at validate; the runtime
    scrub still degrades them safely."""
    if not prompt:
        return []
    parsed_spans = {(mention.start, mention.end) for mention in parse_prompt_mentions(prompt)}
    return [match.group(0) for match in _RESIDUAL_MENTION_PATTERN.finditer(prompt) if match.span() not in parsed_spans]


def scrub_mention_markers(text: str) -> str:
    """Degrade any residual mention-shaped ``[§kind:…§]`` marker to readable text."""

    def _degrade(match: re.Match[str]) -> str:
        # inner is ``kind:id[:label]``; prefer the label, else the id.
        parts = match.group(1).split(":", 2)
        if len(parts) >= 3 and parts[2].strip():
            return parts[2].strip()[:MAX_MENTION_LABEL_LENGTH]
        if len(parts) >= 2 and parts[1].strip():
            return parts[1].strip()[:MAX_MENTION_LABEL_LENGTH]
        return match.group(1)[:MAX_MENTION_LABEL_LENGTH]

    return _RESIDUAL_MENTION_PATTERN.sub(_degrade, text)


def build_soul_mention_resolver(agent_soul: AgentSoulConfig) -> MentionResolver:
    """Resolve Soul-surface mentions to canonical display names."""

    def _resolve(mention: PromptMention) -> str | None:
        match mention.kind:
            case MentionKind.TOOL:
                for tool in agent_soul.tools.dify_tools:
                    prefixes = {prefix for prefix in (tool.provider, tool.provider_id, tool.plugin_id) if prefix}
                    if tool.plugin_id and tool.provider:
                        prefixes.add(f"{tool.plugin_id}/{tool.provider}")
                    if tool.tool_name is None:
                        # Provider-level entry = all tools of this provider.
                        # ``[§tool:<provider>/*§]`` names the whole provider;
                        # ``[§tool:<provider>/<tool>§]`` names one tool offered
                        # through it.
                        display = tool.provider or tool.provider_id or tool.plugin_id
                        if any(mention.ref_id == f"{prefix}/{ALL_PROVIDER_TOOLS_SUFFIX}" for prefix in prefixes):
                            return f"all {display} tools"
                        # longest prefix first — shorter prefixes can be proper
                        # prefixes of longer ones and would mis-split the ref.
                        for prefix in sorted(prefixes, key=len, reverse=True):
                            single = mention.ref_id.removeprefix(f"{prefix}/")
                            if single != mention.ref_id and single and "/" not in single:
                                return single
                        continue
                    aliases = {tool.tool_name} | {f"{prefix}/{tool.tool_name}" for prefix in prefixes}
                    if mention.ref_id in aliases:
                        return tool.name or tool.tool_name
            case MentionKind.CLI_TOOL:
                for cli_tool in agent_soul.tools.cli_tools:
                    # id is the stable reference; name stays as an alias so tokens
                    # minted before ids existed (or hand-written ones) keep working.
                    if mention.ref_id in (cli_tool.id, cli_tool.name):
                        return cli_tool.name or cli_tool.id
            case MentionKind.KNOWLEDGE:
                for space in agent_soul.knowledge.spaces:
                    if mention.ref_id == space.id:
                        return space.name
                for knowledge_set in agent_soul.knowledge.sets:
                    if mention.ref_id == knowledge_set.id:
                        return knowledge_set.name or knowledge_set.id
            case MentionKind.HUMAN:
                return _resolve_human_contact(agent_soul.human.contacts, mention.ref_id)
            case MentionKind.AGENT:
                mention_ids = agent_mention_ids(mention.raw)
                if any(candidate.agent_id in mention_ids for candidate in agent_soul.call_agents):
                    return mention.label or mention.ref_id
            case _:
                return None
        return None

    return _resolve


def build_node_job_mention_resolver(node_job: WorkflowNodeJobConfig) -> MentionResolver:
    """Resolve persisted workflow task prompt mentions.

    ``node_output`` expands to the stored reference name only; values stay in
    the workflow context block for the run-scoped ``user_prompt``.
    """

    def _resolve(mention: PromptMention) -> str | None:
        match mention.kind:
            case MentionKind.NODE_OUTPUT:
                for ref in node_job.previous_node_output_refs:
                    selector = normalize_previous_node_output_selector(ref)
                    if selector and f"{selector[0]}.{selector[1]}" == mention.ref_id:
                        return ref.name or mention.label or mention.ref_id
            case MentionKind.OUTPUT:
                for output in effective_declared_outputs(node_job.declared_outputs, node_job.output_routes):
                    if output.name == mention.ref_id:
                        return _format_output_mention(output)
            case MentionKind.HUMAN:
                return _resolve_human_contact(node_job.human_contacts, mention.ref_id)
            case _:
                return None
        return None

    return _resolve


def _format_output_mention(output: DeclaredOutputConfig) -> str:
    if output.type == DeclaredOutputType.FILE:
        return (
            f"{output.name} (file output; create the file locally, run "
            f"`dify-agent file upload <path>`, then set final_output.{output.name} to a `tool_file` mapping "
            f"using the returned `reference`; if replying to the user in natural language, use the returned "
            f"`public_download_url`; do not call final_output before upload succeeds, and do not use the local path, "
            "filename, URL, or a synthesized dify-file-ref as the reference)"
        )
    if (
        output.type == DeclaredOutputType.ARRAY
        and output.array_item
        and output.array_item.type == DeclaredOutputType.FILE
    ):
        return (
            f"{output.name} (array[file] output; upload each produced file with "
            f"`dify-agent file upload <path>`, then set final_output.{output.name} to `tool_file` mappings "
            f"using the returned `reference` values; if replying to the user in natural language, use the returned "
            f"`public_download_url`; do not call final_output before all uploads succeed, and do not use local paths, "
            "filenames, URLs, or synthesized dify-file-ref values as references)"
        )
    return f"{output.name} ({output.type.value})"


def _resolve_human_contact(contacts: list[AgentHumanContactConfig], ref_id: str) -> str | None:
    for contact in contacts:
        if ref_id in (contact.id, contact.contact_id, contact.human_id):
            channel = contact.channel or contact.method or contact.contact_method
            who = contact.name or contact.email or ref_id
            return f"{channel.upper()} · {who}" if channel else who
    return None


def normalize_previous_node_output_selector(ref: WorkflowPreviousNodeOutputRef) -> tuple[str, ...] | None:
    """Return the canonical previous-node selector for a persisted ref.

    Explicit selector arrays win and must contain at least two string parts. The
    legacy field form falls back to ``node_id`` plus the first available output
    field. Callers that only need node/output identity should compare the first
    two returned items.
    """
    for candidate in (ref.selector, ref.variable_selector, ref.value_selector):
        if isinstance(candidate, list) and len(candidate) >= 2:
            selector_parts: list[str] = []
            for item in candidate:
                if not isinstance(item, str):
                    break
                selector_parts.append(item)
            if len(selector_parts) == len(candidate):
                return tuple(selector_parts)
    node_id = ref.get("node_id")
    output_name = ref.get("output") or ref.get("name") or ref.get("variable") or ref.get("key")
    if isinstance(node_id, str) and isinstance(output_name, str):
        return node_id, output_name
    return None


__all__ = [
    "ALL_PROVIDER_TOOLS_SUFFIX",
    "MAX_MENTIONS_PER_PROMPT",
    "MAX_MENTION_LABEL_LENGTH",
    "MAX_MENTION_REF_ID_LENGTH",
    "MENTION_PATTERN",
    "NODE_JOB_PROMPT_ALLOWED_KINDS",
    "SOUL_PROMPT_ALLOWED_KINDS",
    "WORKFLOW_CONTEXT_VARIABLE_PREFIXES",
    "WORKFLOW_NODE_OUTPUT_RESERVED_PREFIXES",
    "MentionKind",
    "MentionResolver",
    "PromptMention",
    "agent_mention_ids",
    "agent_mention_tokens",
    "build_node_job_mention_resolver",
    "build_soul_mention_resolver",
    "expand_prompt_mentions",
    "extract_workflow_context_variable_selectors",
    "extract_workflow_node_output_selectors",
    "extract_workflow_variable_selectors",
    "find_malformed_mention_markers",
    "invalid_agent_mention_ids",
    "normalize_previous_node_output_selector",
    "parse_prompt_mentions",
    "scrub_mention_markers",
    "workflow_previous_node_output_refs_from_selectors",
]
