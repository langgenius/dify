from collections.abc import Mapping, Sequence
from typing import Any

from core.app.entities.task_entities import (
    HumanInputRequiredResponse,
    WorkflowFinishStreamResponse,
)
from core.workflow.nodes.human_input_v2.presentation import build_human_input_v2_pause_reason
from core.workflow.nodes.human_input_v2.runtime import PreparedForm
from graphon.file import FILE_MODEL_IDENTITY, File
from graphon.variables.segments import ArrayFileSegment, FileSegment, Segment
from libs.datetime_utils import to_utc_timestamp
from models import Account, EndUser
from models.workflow import WorkflowRun
from services.variable_truncator import BaseTruncator


class WorkflowResponseConverter:
    @staticmethod
    def human_input_v2_required_data(prepared: PreparedForm, *, node_id: str) -> HumanInputRequiredResponse.Data:
        """Project an admitted runtime form into the HITL stream payload.

        Live execution supplies the node's snapshot; reconnect loads the form
        from its run-owned v2 records. The payload identifies the execution
        that is waiting for the form.
        """
        reason = build_human_input_v2_pause_reason(
            prepared.form.resolved_form, form_id=prepared.form.id, node_id=node_id
        )
        return HumanInputRequiredResponse.Data(
            form_version=reason.form_version,
            form_id=reason.form_id,
            node_execution_id=prepared.form.node_execution_id,
            node_id=node_id,
            node_title=reason.node_title,
            form_content=reason.form_content,
            inputs=reason.inputs,
            actions=reason.actions,
            resolved_default_values=reason.resolved_default_values,
            expiration_time=to_utc_timestamp(prepared.form.expiration_time),
            display_in_ui=prepared.form_token is not None,
            form_token=prepared.form_token.get_secret_value() if prepared.form_token is not None else None,
        )

    _truncator: BaseTruncator

    @classmethod
    def workflow_run_result_to_finish_response(
        cls,
        *,
        task_id: str,
        workflow_run: WorkflowRun,
        creator_user: Account | EndUser | None,
    ) -> WorkflowFinishStreamResponse:
        run_id = workflow_run.id
        elapsed_time = workflow_run.elapsed_time

        encoded_outputs = workflow_run.outputs_dict
        finished_at = workflow_run.finished_at
        assert finished_at is not None

        created_by: Mapping[str, object]
        user = creator_user
        match user:
            case None:
                created_by = {"id": workflow_run.created_by}
            case Account():
                created_by = {
                    "id": user.id,
                    "name": user.name,
                    "email": user.email,
                }
            case _:
                created_by = {
                    "id": user.id,
                    "user": user.session_id,
                }

        return WorkflowFinishStreamResponse(
            task_id=task_id,
            workflow_run_id=run_id,
            data=WorkflowFinishStreamResponse.Data(
                id=run_id,
                workflow_id=workflow_run.workflow_id,
                status=workflow_run.status,
                outputs=encoded_outputs,
                error=workflow_run.error,
                elapsed_time=elapsed_time,
                total_tokens=workflow_run.total_tokens,
                total_steps=workflow_run.total_steps,
                created_by=created_by,
                created_at=int(workflow_run.created_at.timestamp()),
                finished_at=int(finished_at.timestamp()),
                files=cls.fetch_files_from_node_outputs(encoded_outputs),
                exceptions_count=workflow_run.exceptions_count,
            ),
        )

    @classmethod
    def fetch_files_from_node_outputs(cls, outputs_dict: Mapping[str, Any] | None) -> Sequence[Mapping[str, Any]]:
        """
        Fetch files from node outputs
        :param outputs_dict: node outputs dict
        :return:
        """
        if not outputs_dict:
            return []

        files = [cls._fetch_files_from_variable_value(output_value) for output_value in outputs_dict.values()]
        # Remove None
        files = [file for file in files if file]
        # Flatten list
        # Flatten the list of sequences into a single list of mappings
        flattened_files = [file for sublist in files if sublist for file in sublist]

        # Convert to tuple to match Sequence type
        return tuple(flattened_files)

    @classmethod
    def _fetch_files_from_variable_value(
        cls, value: dict | list | Segment | File | None
    ) -> Sequence[Mapping[str, Any]]:
        """
        Fetch files from variable value
        :param value: variable value
        :return:
        """
        if not value:
            return []

        files: list[Mapping[str, Any]] = []
        match value:
            case FileSegment():
                files.append(value.value.to_dict())
            case ArrayFileSegment():
                files.extend([i.to_dict() for i in value.value])
            case File():
                files.append(value.to_dict())
            case list():
                for item in value:
                    file = cls._get_file_var_from_value(item)
                    if file:
                        files.append(file)
            case dict():
                file = cls._get_file_var_from_value(value)
                if file:
                    files.append(file)
            case _:
                pass

        return files

    @classmethod
    def _get_file_var_from_value(cls, value: object) -> Mapping[str, Any] | None:
        """
        Get file var from value
        :param value: variable value
        :return:
        """
        if not value:
            return None

        match value:
            case dict() if value.get("dify_model_identity") == FILE_MODEL_IDENTITY:
                return value
            case File():
                return value.to_dict()

        return None
