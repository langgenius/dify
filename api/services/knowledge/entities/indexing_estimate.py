"""Commands and validation shared by knowledge indexing-estimate use cases."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from services.data_source.entities.notion_import import NotionPageType
from services.knowledge.entities.processing import Rule


class EstimateValidationError(ValueError):
    """Raised when an estimate process rule is invalid."""


class _SummaryIndexSettingDisabled(BaseModel):
    enable: Literal[False] = False


class _SummaryIndexSettingEnabled(BaseModel):
    enable: Literal[True]
    model_name: str = Field(min_length=1)
    model_provider_name: str = Field(min_length=1)


_SummaryIndexSetting = Annotated[
    _SummaryIndexSettingDisabled | _SummaryIndexSettingEnabled,
    Field(discriminator="enable"),
]


class _ProcessRuleBase(BaseModel):
    model_config = ConfigDict(extra="allow")

    summary_index_setting: _SummaryIndexSetting | None = None

    @field_validator("summary_index_setting", mode="before")
    @classmethod
    def _normalize_summary_index_setting(cls, value: object) -> object:
        """Treat mappings with a missing/None enable flag as absent (#36602)."""

        if value is None:
            return None
        if isinstance(value, Mapping) and value.get("enable") is None:
            return None
        return value


class _AutomaticProcessRule(_ProcessRuleBase):
    mode: Literal["automatic"]


class _CustomProcessRule(_ProcessRuleBase):
    mode: Literal["custom"]
    rules: Rule


class _HierarchicalProcessRule(_ProcessRuleBase):
    mode: Literal["hierarchical"]
    rules: Rule


_ProcessRule = Annotated[
    _AutomaticProcessRule | _CustomProcessRule | _HierarchicalProcessRule,
    Field(discriminator="mode"),
]


class _ProcessRuleEnvelope(BaseModel):
    process_rule: _ProcessRule


def _validation_message(error: ValidationError) -> str:
    first = error.errors()[0]
    original = first.get("ctx", {}).get("error")
    return str(original) if isinstance(original, ValueError) else str(first["msg"])


def normalize_process_rule(process_rule: Mapping[str, object]) -> dict[str, object]:
    """Validate and normalize a process rule without mutating caller-owned input."""

    try:
        validated = _ProcessRuleEnvelope.model_validate({"process_rule": process_rule})
    except ValidationError as error:
        raise EstimateValidationError(_validation_message(error)) from error

    if isinstance(validated.process_rule, _CustomProcessRule) and validated.process_rule.rules.segmentation is None:
        raise EstimateValidationError("Process rule segmentation is required")
    if isinstance(validated.process_rule, _HierarchicalProcessRule):
        rules_model = validated.process_rule.rules
        parent_mode = rules_model.parent_mode or "paragraph"
        if parent_mode == "paragraph" and rules_model.segmentation is None:
            raise EstimateValidationError("Process rule segmentation is required")
        if rules_model.subchunk_segmentation is None:
            raise EstimateValidationError("Process rule subchunk_segmentation is required")

    result = validated.process_rule.model_dump(exclude_none=True, exclude_unset=True)
    if validated.process_rule.mode == "automatic":
        result["rules"] = {}
    else:
        rules = result.get("rules")
        if isinstance(rules, dict):
            pre_processing_rules = rules.get("pre_processing_rules")
            if pre_processing_rules is None:
                rules["pre_processing_rules"] = []
            elif isinstance(pre_processing_rules, list):
                by_id = {rule["id"]: rule for rule in pre_processing_rules if isinstance(rule, dict) and "id" in rule}
                rules["pre_processing_rules"] = list(by_id.values())
            if validated.process_rule.mode == "custom":
                rules.pop("parent_mode", None)
                rules.pop("subchunk_segmentation", None)
            elif not rules.get("parent_mode"):
                rules["parent_mode"] = "paragraph"
    return result


@dataclass(frozen=True, slots=True)
class UploadFileEstimateSource:
    file_id: str
    source_type: Literal["upload_file"] = field(default="upload_file", init=False)


@dataclass(frozen=True, slots=True)
class NotionEstimateSource:
    workspace_id: str
    page_id: str
    page_type: NotionPageType
    credential_id: str
    source_type: Literal["notion_import"] = field(default="notion_import", init=False)


@dataclass(frozen=True, slots=True)
class WebsiteJobSelection:
    """A crawl job a caller selected, as sent: the workspace's claim on it is not checked yet."""

    provider: str
    job_id: str


@dataclass(frozen=True, slots=True)
class WebsiteEstimateSource:
    job: WebsiteJobSelection
    url: str
    mode: str = "crawl"
    only_main_content: bool = False
    source_type: Literal["website_crawl"] = field(default="website_crawl", init=False)


type NewEstimateSource = UploadFileEstimateSource | NotionEstimateSource | WebsiteEstimateSource


@dataclass(frozen=True, slots=True)
class NewSourcesEstimateCommand:
    sources: tuple[NewEstimateSource, ...]
    process_rule: Mapping[str, object]
    doc_form: str = "text_model"
    doc_language: str = "English"
    dataset_id: str | None = None
    indexing_technique: str = "economy"
