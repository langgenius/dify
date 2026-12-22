"""Creating a knowledge base and its pipeline from a DSL document.

This capability imports nothing itself. It asks the pipeline DSL slice to import the document through the
port below, then decides who may see the new knowledge base.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from machinery.context import RequestContext
from services.rag_pipeline.dsl.contracts import DatasetIconChoice, ImportCompleted, PipelineImportResult

type RestrictDatasetToCreator = Callable[[RequestContext, str], object]
"""Make the knowledge base with the given id visible to the caller alone, where access is managed by policy."""


@dataclass(frozen=True, slots=True, kw_only=True)
class CreateDatasetFromDslCommand:
    """A request to create a knowledge base and its pipeline from an inline document.

    ``icon`` is the knowledge base icon. It replaces the icon the document states.
    """

    yaml_content: str
    icon: DatasetIconChoice


class NewDatasetImporter(Protocol):
    """What this capability needs from the pipeline DSL slice."""

    def import_as_new_dataset(
        self, context: RequestContext, *, yaml_content: str, icon: DatasetIconChoice
    ) -> PipelineImportResult:
        """Import an inline document as a new pipeline and knowledge base, without granting access to it.

        Every expected failure is an ``ImportFailed`` result with nothing written.
        """
        ...


class PipelineDatasetFromDslService:
    """Creates knowledge bases from DSL documents for the caller."""

    def __init__(self, *, importer: NewDatasetImporter, restrict_to_creator: RestrictDatasetToCreator) -> None:
        self._importer = importer
        self._restrict_to_creator = restrict_to_creator

    def create(self, context: RequestContext, command: CreateDatasetFromDslCommand) -> PipelineImportResult:
        """Import the document and restrict the knowledge base it created to the caller.

        Returns the import's result. A failed or pending import created nothing, so nothing is restricted.
        """
        result = self._importer.import_as_new_dataset(context, yaml_content=command.yaml_content, icon=command.icon)
        if isinstance(result, ImportCompleted):
            self._restrict_to_creator(context, result.dataset_id)
        return result
