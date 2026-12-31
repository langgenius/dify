from collections.abc import Sequence

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from core.tools.__base.tool_provider import ToolProviderController
from core.tools.builtin_tool.provider import BuiltinToolProviderController
from core.tools.custom_tool.provider import ApiToolProviderController
from core.tools.entities.tool_entities import ToolProviderType
from core.tools.entities.values import default_tool_label_name_list
from core.tools.workflow_as_tool.provider import WorkflowToolProviderController
from models.tools import ToolLabelBinding


class ToolLabelManager:
    @classmethod
    def filter_tool_labels(cls, tool_labels: list[str]) -> list[str]:
        """
        Filter tool labels
        """
        tool_labels = [label for label in tool_labels if label in default_tool_label_name_list]
        return list(set(tool_labels))

    @classmethod
    def update_tool_labels(cls, controller: ToolProviderController, labels: list[str], session: Session) -> None:
        """
        Update tool labels

        :param controller: tool provider controller
        :param labels: list of tool labels
        :param session: caller-owned database session
        :return: None
        """

        labels = cls.filter_tool_labels(labels)

        if isinstance(controller, ApiToolProviderController | WorkflowToolProviderController):
            provider_id = controller.provider_id
        else:
            raise ValueError("Unsupported tool type")

        cls._update_tool_labels_logics(session, provider_id, controller, labels)

    @classmethod
    def _update_tool_labels_logics(
        cls, session: Session, provider_id: str, controller: ToolProviderController, labels: list[str]
    ) -> None:
        """
        Update tool labels logics

        :param session: database session
        :param provider_id: tool provider ID
        :param controller: tool provider controller
        :param labels: list of tool labels
        :return: None
        """

        # delete old labels
        _ = session.execute(
            delete(ToolLabelBinding).where(
                ToolLabelBinding.tool_id == provider_id, ToolLabelBinding.tool_type == controller.provider_type
            )
        )

        # insert new labels
        for label in labels:
            session.add(ToolLabelBinding(tool_id=provider_id, tool_type=controller.provider_type, label_name=label))

    @classmethod
    def get_tool_labels(cls, controller: ToolProviderController, *, session: Session | None = None) -> list[str]:
        """
        Get tool labels

        :param controller: tool provider controller
        :param session: caller-owned database session, required for persistent tool providers
        :return: list of tool labels (str)
        """

        match controller:
            case ApiToolProviderController() | WorkflowToolProviderController():
                provider_id = controller.provider_id
            case BuiltinToolProviderController():
                return controller.tool_labels
            case _:
                raise ValueError("Unsupported tool type")
        if session is None:
            raise ValueError("session is required for persistent tool providers")
        return cls.get_provider_tool_labels(provider_id, controller.provider_type, session=session)

    @classmethod
    def get_provider_tool_labels(
        cls, provider_id: str, provider_type: ToolProviderType, *, session: Session
    ) -> list[str]:
        if provider_type not in (ToolProviderType.API, ToolProviderType.WORKFLOW):
            raise ValueError("Unsupported tool type")
        stmt = select(ToolLabelBinding.label_name).where(
            ToolLabelBinding.tool_id == provider_id,
            ToolLabelBinding.tool_type == provider_type,
        )
        return list(session.scalars(stmt).all())

    @classmethod
    def get_providers_tool_labels(
        cls, provider_ids: Sequence[str], provider_type: ToolProviderType, *, session: Session
    ) -> dict[str, list[str]]:
        if provider_type not in (ToolProviderType.API, ToolProviderType.WORKFLOW):
            raise ValueError("Unsupported tool type")
        tool_labels: dict[str, list[str]] = {provider_id: [] for provider_id in provider_ids}
        if not provider_ids:
            return tool_labels
        stmt = select(ToolLabelBinding).where(
            ToolLabelBinding.tool_id.in_(provider_ids),
            ToolLabelBinding.tool_type == provider_type,
        )
        for label in session.scalars(stmt).all():
            tool_labels[label.tool_id].append(label.label_name)
        return tool_labels

    @classmethod
    def get_tools_labels(
        cls, tool_providers: list[ToolProviderController], *, session: Session
    ) -> dict[str, list[str]]:
        """
        Get tools labels

        :param tool_providers: list of tool providers
        :param session: caller-owned database session

        :return: dict of tool labels
            :key: tool id
            :value: list of tool labels
        """
        if not tool_providers:
            return {}

        provider_ids: list[str] = []
        provider_types: set[str] = set()

        for controller in tool_providers:
            if not isinstance(controller, ApiToolProviderController | WorkflowToolProviderController):
                raise ValueError("Unsupported tool type")
            provider_ids.append(controller.provider_id)
            provider_types.add(controller.provider_type)

        stmt = select(ToolLabelBinding).where(
            ToolLabelBinding.tool_id.in_(provider_ids), ToolLabelBinding.tool_type.in_(list(provider_types))
        )

        labels = list(session.scalars(stmt).all())

        tool_labels: dict[str, list[str]] = {label.tool_id: [] for label in labels}

        for label in labels:
            tool_labels[label.tool_id].append(label.label_name)

        return tool_labels
