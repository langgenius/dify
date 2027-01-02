"""Read-only, workspace-scoped checks for a particular Agent configuration."""

from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Protocol

from core.tools.entities.tool_entities import ToolParameter, ToolProviderType
from models.agent_config_entities import AgentSoulConfig, AgentSoulDifyToolConfig
from services.agent.errors import InvalidComposerConfigError
from services.agent.tool_parameters import REMEDIATION, ToolProblem, resolve_settings

ToolDeclarations = dict[str, list[ToolParameter]]
# None means a confirmed absence. Read failures must never be presented as deletions.
ProviderLookup = Callable[[str, ToolProviderType, str], ToolDeclarations | None]


class ToolCatalogStore(Protocol):
    """Return detached declarations and check ownership in the admitted tenant, without reading credentials."""

    def read(self, tenant_id: str, kind: ToolProviderType, provider_id: str) -> ToolDeclarations | None: ...
    def contains_apps(self, tenant_id: str, app_ids: set[str]) -> bool: ...


class ToolCatalog(Protocol):
    def __call__(self, tenant_id: str, kind: ToolProviderType, provider_id: str) -> ToolDeclarations | None: ...
    def require_app_access(self, tenant_id: str, soul: AgentSoulConfig) -> None: ...


@dataclass(frozen=True, slots=True)
class ToolIssue:
    code: ToolProblem
    provider_type: ToolProviderType
    provider_id: str
    tool_name: str | None
    parameter: str | None = None

    @property
    def blocking(self) -> bool:
        return self.code != ToolProblem.DYNAMIC

    def report(self) -> dict[str, object]:
        return {
            **asdict(self),
            "severity": "error" if self.blocking else "warning",
            "retryable": self.code in {ToolProblem.UNAVAILABLE, ToolProblem.DYNAMIC},
            "remediation": REMEDIATION[self.code],
        }


def _check_action(
    tool: AgentSoulDifyToolConfig, name: str, declarations: ToolDeclarations, soul: AgentSoulConfig
) -> list[ToolIssue]:
    provider = tool.resolved_provider_id()
    if name not in declarations:
        return [ToolIssue(ToolProblem.ACTION, tool.provider_type, provider, name)]
    parameters = declarations[name]
    if tool.is_research_tool(name):
        if not any(not space.is_missing for space in soul.knowledge.spaces):
            return [ToolIssue(ToolProblem.KNOWLEDGE, tool.provider_type, provider, name, "resource")]
        # Only runtime can construct the trusted resource. Never accept an author-supplied one.
        parameters = [p for p in parameters if p.name != "resource"]
    _, findings = resolve_settings(parameters, tool.runtime_parameters if tool.tool_name else {})
    return [ToolIssue(issue.code, tool.provider_type, provider, name, issue.parameter) for issue in findings]


def validate_tools(tenant_id: str, soul: AgentSoulConfig, lookup: ProviderLookup) -> list[ToolIssue]:
    """Inspect each provider once per check. Provider-wide entries use current operations, except explicit ones."""
    enabled = [tool for tool in soul.tools.dify_tools if tool.enabled]
    explicit = {(tool.provider_type, tool.resolved_provider_id(), tool.tool_name) for tool in enabled if tool.tool_name}
    catalog: dict[tuple[ToolProviderType, str], ToolDeclarations | ToolProblem] = {}
    issues: list[ToolIssue] = []
    exposed: set[str] = set()
    for tool in enabled:
        provider = tool.resolved_provider_id()
        key = (tool.provider_type, provider)
        if key not in catalog:
            try:
                declarations = lookup(tenant_id, *key)
                catalog[key] = ToolProblem.PROVIDER if declarations is None else declarations
            except Exception:
                # Plugin/DB errors can contain secrets. Do not serialize their text or treat them as missing.
                catalog[key] = ToolProblem.UNAVAILABLE
        entry = catalog[key]
        if isinstance(entry, ToolProblem):
            issues.append(ToolIssue(entry, tool.provider_type, provider, tool.tool_name))
            continue
        if not entry and not tool.tool_name:
            issues.append(ToolIssue(ToolProblem.ACTION, tool.provider_type, provider, None))
        names = [tool.tool_name] if tool.tool_name else [n for n in entry if (*key, n) not in explicit]
        for name in names:
            spaces = sum(not space.is_missing for space in soul.knowledge.spaces) if tool.is_research_tool(name) else 0
            visible = [f"{name}_{index + 1}" for index in range(spaces)] if spaces > 1 else [name]
            if exposed.intersection(visible):
                issues.append(ToolIssue(ToolProblem.DUPLICATE, tool.provider_type, provider, name))
            exposed.update(visible)
            issues.extend(_check_action(tool, name, entry, soul))
    return issues


def tool_validation_result(issues: list[ToolIssue]) -> dict[str, object]:
    errors = [issue.code.value for issue in issues if issue.blocking]
    result: dict[str, object] = {"result": "invalid" if errors else "success", "errors": errors}
    if issues:
        result["tool_issues"] = [issue.report() for issue in issues]
    return result


def require_valid_tools(issues: list[ToolIssue]) -> None:
    """Publication must fail closed, including when a provider cannot be checked."""
    for issue in issues:
        if issue.blocking:
            location = ".".join(part for part in (issue.tool_name, issue.parameter) if part)
            raise InvalidComposerConfigError(f"{issue.code}: {location or 'provider'} — {REMEDIATION[issue.code]}")
