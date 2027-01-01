"""Compile Human Input v2 authoring values into an authoritative resolved form."""

from __future__ import annotations

from collections.abc import Mapping
from typing import assert_never

from constants import DEFAULT_FILE_NUMBER_LIMITS
from core.human_input_v2.resolved_form import (
    FileInput,
    FileListInput,
    FormPart,
    MarkdownFragment,
    ParagraphDefaultConfig,
    ParagraphInput,
    ResolvedForm,
    SelectInput,
    UserAction,
)
from core.workflow.nodes.human_input.entities import (
    OUTPUT_VARIABLE_PATTERN,
    FileInputConfig,
    FileListInputConfig,
    FormInputConfig,
    ParagraphInputConfig,
    SelectInputConfig,
    StringListSource,
    StringSource,
)
from core.workflow.nodes.human_input.enums import ValueSourceType
from graphon.runtime.runtime_state_protocol import ReadOnlyVariablePool
from graphon.variables.segments import Segment
from graphon.variables.template_resolution import convert_template

from .entities import HumanInputNodeData


class MissingResolvedInputError(ValueError):
    """An output slot has no corresponding authoring input configuration."""


def compile_resolved_form(
    node_data: HumanInputNodeData,
    variable_pool: ReadOnlyVariablePool,
    *,
    resolved_default_values: Mapping[str, object] | None = None,
) -> ResolvedForm:
    """Resolve workflow-owned presentation data exactly once at form creation."""

    raw_form_content = node_data.form_content
    inputs_by_name = {input_config.output_variable_name: input_config for input_config in node_data.inputs}
    default_values = resolved_default_values or {}
    blocks: list[FormPart] = []
    legacy_parts: list[str] = []
    cursor = 0
    for match in OUTPUT_VARIABLE_PATTERN.finditer(raw_form_content):
        raw_fragment = raw_form_content[cursor : match.start()]
        if raw_fragment != "":
            resolved_fragment = _resolve_legacy_form_content(raw_fragment, variable_pool)
            legacy_parts.append(resolved_fragment)
            if resolved_fragment != "":
                blocks.append(MarkdownFragment(text=resolved_fragment))
        output_variable_name = match.group("field_name")
        input_config = inputs_by_name.get(output_variable_name)
        if input_config is None:
            raise MissingResolvedInputError(f"resolved form input is missing for output slot '{output_variable_name}'")
        blocks.append(
            _resolve_input(
                input_config,
                variable_pool=variable_pool,
                resolved_default=default_values.get(output_variable_name),
            )
        )
        legacy_parts.append(match.group(0))
        cursor = match.end()
    raw_trailing = raw_form_content[cursor:]
    if raw_trailing != "":
        resolved_trailing = _resolve_legacy_form_content(raw_trailing, variable_pool)
        legacy_parts.append(resolved_trailing)
        if resolved_trailing != "":
            blocks.append(MarkdownFragment(text=resolved_trailing))
    legacy_form_content = "".join(legacy_parts)

    return ResolvedForm(
        title=node_data.title,
        parts=tuple(blocks),
        actions=tuple(
            UserAction(
                id=action.id,
                title=action.title,
                button_style=action.button_style,
            )
            for action in node_data.user_actions
        ),
        legacy_form_content=legacy_form_content,
    )


def _resolve_legacy_form_content(form_content: str, variable_pool: ReadOnlyVariablePool) -> str:
    return convert_template(variable_pool, form_content).markdown


def _resolve_input(
    input_config: FormInputConfig,
    *,
    variable_pool: ReadOnlyVariablePool,
    resolved_default: object,
) -> ParagraphInput | SelectInput | FileInput | FileListInput:
    match input_config:
        case ParagraphInputConfig():
            default_value = _resolve_paragraph_default(input_config.default, variable_pool)
            if default_value is None and resolved_default is not None:
                default_value = _resolved_text(resolved_default, field_name=input_config.output_variable_name)
            source = input_config.default
            return ParagraphInput(
                output_variable_name=input_config.output_variable_name,
                resolved_default_value=default_value,
                default_config=(
                    ParagraphDefaultConfig(type=source.type, selector=tuple(source.selector), value=source.value)
                    if source is not None
                    else None
                ),
            )
        case SelectInputConfig():
            options = _resolve_select_options(input_config.option_source, variable_pool)
            default_value = (
                _resolved_text(resolved_default, field_name=input_config.output_variable_name)
                if resolved_default is not None
                else None
            )
            return SelectInput(
                output_variable_name=input_config.output_variable_name,
                options=options,
                resolved_default_value=default_value,
            )
        case FileInputConfig():
            return FileInput(
                output_variable_name=input_config.output_variable_name,
                allowed_file_types=tuple(input_config.allowed_file_types),
                allowed_file_extensions=tuple(input_config.allowed_file_extensions),
                allowed_file_upload_methods=tuple(input_config.allowed_file_upload_methods),
            )
        case FileListInputConfig():
            return FileListInput(
                output_variable_name=input_config.output_variable_name,
                allowed_file_types=tuple(input_config.allowed_file_types),
                allowed_file_extensions=tuple(input_config.allowed_file_extensions),
                allowed_file_upload_methods=tuple(input_config.allowed_file_upload_methods),
                number_limits=input_config.number_limits or DEFAULT_FILE_NUMBER_LIMITS,
            )
        case _:
            assert_never(input_config)


def _resolve_paragraph_default(source: StringSource | None, variable_pool: ReadOnlyVariablePool) -> str | None:
    if source is None:
        return None
    if source.type is ValueSourceType.CONSTANT:
        return source.value
    segment = variable_pool.get(source.selector)
    if segment is None:
        return None
    return _resolved_text(segment, field_name="paragraph default")


def _resolve_select_options(source: StringListSource, variable_pool: ReadOnlyVariablePool) -> tuple[str, ...]:
    if source.type is ValueSourceType.CONSTANT:
        return tuple(source.value)
    segment = variable_pool.get(source.selector)
    if segment is None:
        raise ValueError("select option source variable is unavailable")
    resolved = segment.to_object()
    if not isinstance(resolved, list) or any(not isinstance(option, str) for option in resolved):
        raise TypeError("select option source must resolve to a string list")
    return tuple(resolved)


def _resolved_text(resolved: object, *, field_name: str) -> str | None:
    if isinstance(resolved, Segment):
        resolved = resolved.to_object()
    if resolved is None:
        return None
    if isinstance(resolved, str):
        return resolved
    if isinstance(resolved, bool | int | float):
        return str(resolved)
    raise TypeError(f"{field_name} must resolve to a scalar text value")


__all__ = ["MissingResolvedInputError", "compile_resolved_form"]
