"""Framework-neutral identity and raw-token rules for Agent prompt references."""

import re
from uuid import UUID

MAX_MENTION_LABEL_LENGTH = 255

_AGENT_MENTION_TOKEN_PATTERN = re.compile(r"\[§agent:[^§]*?§\]")
_LEGACY_AGENT_OUTPUT_PATTERN = re.compile(r"\[§agent:(?P<label>[^:§]*?):output§\]")


def is_uuid_agent_output_alias(ref_id: str, label: str) -> bool:
    """Disambiguate a UUID Agent named ``output`` from legacy reversed Output syntax.

    Accept the first two slots of a legacy-regex match. Return True only when
    they also identify a current Agent token; no input text is normalized.
    """
    if ref_id != "agent":
        return False
    try:
        UUID(label)
    except ValueError:
        return False
    return True


def agent_mention_tokens(prompt: str) -> tuple[str, ...]:
    """Return exact ordered Agent tokens, including malformed mention-shaped ones.

    Legacy reversed Output tokens are excluded within the parser's label bound.
    UUID Agent references labelled ``output`` remain Agent tokens. Repetitions
    and malformed markers are retained so editors cannot silently change them.
    This function neither imports the service parser nor rewrites saved text.
    """

    def _is_legacy_output(token: str) -> bool:
        legacy = _LEGACY_AGENT_OUTPUT_PATTERN.fullmatch(token)
        return (
            legacy is not None
            and len(legacy.group("label")) <= MAX_MENTION_LABEL_LENGTH
            and not is_uuid_agent_output_alias("agent", legacy.group("label"))
        )

    return tuple(
        match.group(0)
        for match in _AGENT_MENTION_TOKEN_PATTERN.finditer(prompt)
        if not _is_legacy_output(match.group(0))
    )
