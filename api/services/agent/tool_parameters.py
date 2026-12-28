"""Pure Agent tool setting rules shared by declaration checks and runtime preparation."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from core.plugin.entities.parameters import PluginParameterShowOnCondition
from core.tools.entities.tool_entities import ToolParameter

Kind = ToolParameter.ToolParameterType
Form = ToolParameter.ToolParameterForm


class ToolProblem(StrEnum):
    PROVIDER = "agent_tool_declaration_not_found"
    ACTION = "agent_tool_action_not_found"
    UNAVAILABLE = "agent_tool_catalog_unavailable"
    DUPLICATE = "agent_tool_name_duplicated"
    KNOWLEDGE = "agent_tool_knowledge_space_required"
    MISSING = "agent_tool_runtime_parameter_missing"
    UNSUPPORTED = "agent_tool_parameter_unsupported"
    NO_OPTIONS = "agent_tool_no_options"
    INVALID_OPTION = "agent_tool_option_invalid"
    INVALID_DEFAULT = "agent_tool_default_invalid"
    INVALID_SELECTOR = "agent_tool_selector_invalid"
    INVALID_VALUE = "agent_tool_config_invalid"
    DYNAMIC = "agent_tool_options_pending"


REMEDIATION = {
    ToolProblem.PROVIDER: "Restore the provider or remove this tool.",
    ToolProblem.ACTION: "Replace or remove the unavailable operation.",
    ToolProblem.UNAVAILABLE: "Tool declarations are temporarily unavailable. Retry validation.",
    ToolProblem.DUPLICATE: "Remove or replace the duplicate tool.",
    ToolProblem.KNOWLEDGE: "Bind an Agent Knowledge Base before using the research tool.",
    ToolProblem.MISSING: "Configure the required tool setting.",
    ToolProblem.UNSUPPORTED: "Unsupported Agent tool setting. Remove or replace this tool.",
    ToolProblem.NO_OPTIONS: "Configure an available model or option in this workspace.",
    ToolProblem.INVALID_OPTION: "Select an available option instead of the saved value.",
    ToolProblem.INVALID_DEFAULT: "The declared default is invalid. Select a valid option or remove the tool.",
    ToolProblem.INVALID_SELECTOR: "Select a valid model or app.",
    ToolProblem.INVALID_VALUE: "Correct the tool setting.",
    ToolProblem.DYNAMIC: "Dynamic options could not be verified. Refresh the options and retry.",
}


@dataclass(frozen=True, slots=True)
class SettingIssue:
    code: ToolProblem
    parameter: str


class AgentToolParameterError(ValueError):
    """A safe diagnostic, independent of the rejected value."""

    def __init__(self, issue: SettingIssue) -> None:
        self.issue = issue
        super().__init__(f"{issue.parameter}: {REMEDIATION[issue.code]}")


def is_missing_setting(value: object) -> bool:
    return (
        value is None
        or (isinstance(value, str) and not value.strip())
        or (isinstance(value, list | dict) and not value)
    )


def _visible(conditions: Sequence[PluginParameterShowOnCondition], values: Mapping[str, Any]) -> bool:
    return all(values.get(condition.variable) == condition.value for condition in conditions)


def visible_parameters(parameters: list[ToolParameter], supplied: Mapping[str, Any]) -> list[ToolParameter]:
    """Apply author-visible sibling conditions without hiding model-supplied arguments."""
    effective = {p.name: p.default if supplied.get(p.name) is None else supplied[p.name] for p in parameters}
    return [p for p in parameters if p.form == Form.LLM or _visible(p.show_on, effective)]


def _selection_problem(parameter: ToolParameter, value: object, options: list[str]) -> ToolProblem | None:
    if parameter.type in {Kind.MODEL_SELECTOR, Kind.APP_SELECTOR}:
        keys = ("app_id",) if parameter.type == Kind.APP_SELECTOR else ("provider", "model", "model_type")
        if not isinstance(value, dict) or any(not isinstance(value.get(k), str) or not value[k].strip() for k in keys):
            return ToolProblem.INVALID_SELECTOR
    elif parameter.type in {Kind.SELECT, Kind.DYNAMIC_SELECT}:
        if parameter.type == Kind.DYNAMIC_SELECT and not options:
            return ToolProblem.DYNAMIC
        values = value if isinstance(value, list) else [value]
        if (not parameter.multiple and isinstance(value, list)) or any(item not in options for item in values):
            return ToolProblem.INVALID_OPTION
    return None


def resolve_settings(
    parameters: list[ToolParameter], supplied: Mapping[str, Any]
) -> tuple[dict[str, Any], list[SettingIssue]]:
    """Return normalized visible settings and all safe findings, without credential or tool I/O."""
    settings: dict[str, Any] = {}
    issues: list[SettingIssue] = []
    effective = {p.name: p.default if supplied.get(p.name) is None else supplied[p.name] for p in parameters}
    for parameter in visible_parameters(parameters, supplied):
        if parameter.form == Form.LLM:
            continue
        name = parameter.name
        explicit = supplied.get(name) is not None
        value = supplied.get(name) if explicit else parameter.default
        if parameter.form != Form.FORM or parameter.type in {
            Kind.FILE,
            Kind.FILES,
            Kind.SYSTEM_FILES,
            Kind.SECRET_INPUT,
        }:
            if parameter.required or (explicit and not is_missing_setting(value)):
                issues.append(SettingIssue(ToolProblem.UNSUPPORTED, name))
            continue
        options = [o.value for o in parameter.options if o.value.strip() and _visible(o.show_on, effective)]
        if parameter.multiple and isinstance(value, str):
            value = [item.strip() for item in value.split(",") if item.strip()]
        if parameter.type == Kind.SELECT:
            if not options:
                if parameter.required or not is_missing_setting(value):
                    issues.append(SettingIssue(ToolProblem.NO_OPTIONS, name))
                continue
            if value is None and parameter.required:
                value = options[:1] if parameter.multiple else options[0]
        if is_missing_setting(value):
            if parameter.type == Kind.DYNAMIC_SELECT and not options and parameter.required:
                issues.append(SettingIssue(ToolProblem.DYNAMIC, name))
            if parameter.required:
                issues.append(SettingIssue(ToolProblem.MISSING, name))
            continue
        problem = _selection_problem(parameter, value, options)
        if problem:
            if not explicit and problem == ToolProblem.INVALID_OPTION:
                problem = ToolProblem.INVALID_DEFAULT
            issues.append(SettingIssue(problem, name))
            if problem != ToolProblem.DYNAMIC:
                continue
        try:
            settings[name] = parameter.init_frontend_parameter(value)
        except (ValueError, TypeError):
            issues.append(SettingIssue(ToolProblem.INVALID_VALUE, name))
    return settings, issues
