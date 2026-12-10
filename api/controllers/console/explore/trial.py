import logging
from collections.abc import Callable, Mapping
from dataclasses import asdict
from datetime import datetime
from functools import wraps
from http import HTTPStatus
from typing import Any, Literal
from uuid import UUID

from flask import Response, request
from flask_restx import Resource
from pydantic import AliasChoices, BaseModel, Field, field_validator

import services
from configs import dify_config
from controllers.common.audio_response import audio_binary_response
from controllers.common.errors import (
    BlockedFileExtensionError,
    FilenameNotExistsError,
    FileTooLargeError,
    InternalServerError,
    NoFileUploadedError,
    NotFoundError,
    RemoteFileAccessDeniedError,
    RemoteFileInvalidResponseError,
    RemoteFileInvalidUrlError,
    RemoteFileNotFoundError,
    RemoteFileUnavailableError,
    RemoteFileUrlBlockedError,
    TooManyFilesError,
    UnauthorizedError,
    UnsupportedFileTypeError,
)
from controllers.common.fields import (
    AudioBinaryResponse,
    AudioTranscriptResponse,
    SimpleResultResponse,
)
from controllers.common.fields import Parameters as ParametersResponse
from controllers.common.fields import Site as SiteResponse
from controllers.common.schema import (
    JsonResponseWithStatus,
    query_params_from_model,
    register_response_schema_models,
    register_schema_models,
)
from controllers.console import console_ns
from controllers.console.app.error import (
    AppNotFoundError,
    AppUnavailableError,
    AudioTooLargeError,
    CompletionRequestError,
    ConversationCompletedError,
    NeedAddIdsError,
    NoAudioUploadedError,
    ProviderModelCurrentlyNotSupportError,
    ProviderNotInitializeError,
    ProviderNotSupportSpeechToTextError,
    ProviderNotSupportTextToSpeechError,
    ProviderQuotaExceededError,
    SpeechToTextDisabledError,
    UnsupportedAudioTypeError,
)
from controllers.console.app.preview_admission import get_preview_app
from controllers.console.explore.error import (
    AgentVersionNotFoundHTTPError,
    AppSuggestedQuestionsAfterAnswerDisabledError,
    NotChatAppError,
    NotCompletionAppError,
    NotWorkflowAppError,
)
from controllers.console.explore.error import (
    AppPreviewOwnerUnavailableError as AppPreviewOwnerUnavailableHttpError,
)
from controllers.console.explore.error import (
    AppPreviewSiteUnavailableError as AppPreviewSiteUnavailableHttpError,
)
from controllers.console.explore.trial_app_admission import get_trial_app, get_trial_app_for_stop
from controllers.console.files import FILE_UPLOAD_PARAMS, upload_file_from_request_context
from controllers.console.flask_admission import ConsoleTargetPolicy, console_account_admission
from controllers.console.remote_files import RemoteFileUploadPayload, upload_remote_file
from controllers.console.wraps import cloud_edition_billing_resource_check, model_validate
from controllers.web.error import InvokeRateLimitError as InvokeRateLimitHttpError
from core.app.apps.agent_app.errors import AgentAppGeneratorError
from core.app.entities.app_invoke_entities import InvokeFrom
from core.base.tts.audio_mime import SUPPORTED_TTS_AUDIO_MIME_TYPES
from core.errors.error import (
    AppInvokeQuotaExceededError,
    ModelCurrentlyNotSupportError,
    ProviderTokenNotInitError,
    QuotaExceededError,
)
from core.helper import encrypter
from core.workflow.llm_environment_variable import LLMEnvironmentVariable, dump_environment_variable
from enums.creator import CreatorUserRole
from extensions.ext_application_services import application_services
from fields.agent_fields import AgentAppComposerResponse
from fields.base import ResponseModel
from fields.conversation_variable_fields import WorkflowConversationVariableResponse
from fields.file_fields import FileResponse, FileWithSignedUrl
from fields.message_fields import SuggestedQuestionsResponse
from graphon.model_runtime.errors.invoke import InvokeError
from graphon.variables import SecretVariable, VariableBase
from libs import helper
from libs.exception import BaseHTTPException
from libs.external_api import error_responses
from libs.flask_restx_compat import BINARY_RESPONSE_MEDIA_TYPES_VENDOR_KEY
from libs.helper import dump_response, to_timestamp, uuid_value
from libs.stream import close_stream
from libs.url_utils import normalize_api_base_url
from machinery.context import RequestContext
from models.model import AppMode
from services.account_errors import AccountNotFoundError
from services.agent.errors import AgentVersionNotFoundError
from services.app_definition_query_service import AppDefinitionUnavailableError, AppExecutionUnavailableError
from services.app_preview_query_service import (
    AppPreviewOwnerUnavailableError,
    AppPreviewRef,
    AppPreviewSiteUnavailableError,
    AppPreviewUnavailableError,
)
from services.audio_types import AudioAppRef, AudioUpload
from services.entities.message_entities import MessageAccount
from services.entities.upload_file import FileUploadActor
from services.errors.audio import (
    AudioTooLargeServiceError,
    NoAudioUploadedServiceError,
    ProviderNotSupportSpeechToTextServiceError,
    ProviderNotSupportTextToSpeechServiceError,
    SpeechToTextDisabledServiceError,
    UnsupportedAudioTypeServiceError,
)
from services.errors.conversation import ConversationNotExistsError
from services.errors.llm import InvokeRateLimitError
from services.errors.message import (
    MessageActorNotFoundError,
    MessageNotExistsError,
    SuggestedQuestionsAfterAnswerDisabledError,
)
from services.trial_app_access_service import TrialAppRef
from services.trial_app_generation_service import (
    TrialAppNotChatError,
    TrialAppNotCompletionError,
    TrialAppNotWorkflowError,
)

logger = logging.getLogger(__name__)

_trial_account_admission = console_account_admission(target_policy=ConsoleTargetPolicy.CATALOG_USE)


class WorkflowRunRequest(BaseModel):
    inputs: dict
    files: list | None = Field(default=None)


class ChatRequest(BaseModel):
    inputs: dict
    query: str
    files: list | None = Field(default=None)
    conversation_id: str | None = None
    parent_message_id: str | None = None
    retriever_from: str = "explore_app"


class TextToSpeechRequest(BaseModel):
    message_id: str | None = None
    voice: str | None = None
    text: str | None = None
    streaming: bool | None = None


class CompletionRequest(BaseModel):
    inputs: dict
    query: str = ""
    files: list | None = Field(default=None)
    response_mode: Literal["blocking", "streaming"] | None = None
    retriever_from: str = "explore_app"


class TrialDatasetListQuery(BaseModel):
    page: int = Field(default=1, ge=1, description="Page number")
    limit: int = Field(default=20, ge=1, description="Number of items per page")
    ids: list[str] = Field(default_factory=list, description="Dataset IDs")


type TrialAppMode = Literal["chat", "agent-chat", "agent", "advanced-chat", "workflow", "completion"]
type TrialIconType = Literal["emoji", "image", "link"]
type JsonObject = dict[str, Any]


class TrialAppModel(ResponseModel):
    provider: str
    name: str
    mode: str | None = None
    completion_params: JsonObject = Field(default_factory=dict)


class TrialAppAgentMode(ResponseModel):
    enabled: bool | None = None
    strategy: str | None = None
    tools: list[JsonObject] = Field(default_factory=list)


class TrialAppModelConfigResponse(ResponseModel):
    opening_statement: str | None = None
    suggested_questions: list[str] = Field(
        default_factory=list,
        validation_alias=AliasChoices("suggested_questions_list", "suggested_questions"),
    )
    suggested_questions_after_answer: JsonObject | None = Field(
        default=None,
        validation_alias=AliasChoices("suggested_questions_after_answer_dict", "suggested_questions_after_answer"),
    )
    speech_to_text: JsonObject | None = Field(
        default=None, validation_alias=AliasChoices("speech_to_text_dict", "speech_to_text")
    )
    text_to_speech: JsonObject | None = Field(
        default=None, validation_alias=AliasChoices("text_to_speech_dict", "text_to_speech")
    )
    retriever_resource: JsonObject | None = Field(
        default=None, validation_alias=AliasChoices("retriever_resource_dict", "retriever_resource")
    )
    annotation_reply: JsonObject | None = Field(
        default=None, validation_alias=AliasChoices("annotation_reply_dict", "annotation_reply")
    )
    more_like_this: JsonObject | None = Field(
        default=None, validation_alias=AliasChoices("more_like_this_dict", "more_like_this")
    )
    sensitive_word_avoidance: JsonObject | None = Field(
        default=None, validation_alias=AliasChoices("sensitive_word_avoidance_dict", "sensitive_word_avoidance")
    )
    external_data_tools: list[JsonObject] = Field(
        default_factory=list, validation_alias=AliasChoices("external_data_tools_list", "external_data_tools")
    )
    model: TrialAppModel | None = Field(default=None, validation_alias=AliasChoices("model_dict", "model"))
    user_input_form: list[JsonObject] = Field(
        default_factory=list, validation_alias=AliasChoices("user_input_form_list", "user_input_form")
    )
    dataset_query_variable: str | None = None
    pre_prompt: str | None = None
    agent_mode: TrialAppAgentMode | None = Field(
        default=None,
        validation_alias=AliasChoices("agent_mode_dict", "agent_mode"),
    )
    prompt_type: str | None = None
    chat_prompt_config: JsonObject | None = Field(
        default=None, validation_alias=AliasChoices("chat_prompt_config_dict", "chat_prompt_config")
    )
    completion_prompt_config: JsonObject | None = Field(
        default=None, validation_alias=AliasChoices("completion_prompt_config_dict", "completion_prompt_config")
    )
    dataset_configs: JsonObject | None = Field(
        default=None,
        validation_alias=AliasChoices("dataset_configs_dict", "dataset_configs"),
    )
    file_upload: JsonObject | None = Field(
        default=None,
        validation_alias=AliasChoices("file_upload_dict", "file_upload"),
    )
    created_by: str | None = None
    created_at: int | None = None
    updated_by: str | None = None
    updated_at: int | None = None

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _normalize_timestamp(cls, value: datetime | int | None) -> int | None:
        return to_timestamp(value)


class TrialDeletedToolResponse(ResponseModel):
    type: str
    tool_name: str
    provider_id: str


class TrialTagResponse(ResponseModel):
    id: str
    name: str
    type: str


class TrialSiteResponse(ResponseModel):
    access_token: str | None = Field(default=None, validation_alias="code")
    code: str | None = None
    title: str
    icon_type: TrialIconType | None = None
    icon: str | None = None
    icon_background: str | None = None
    description: str | None = None
    default_language: str
    chat_color_theme: str | None = None
    chat_color_theme_inverted: bool | None = None
    customize_domain: str | None = None
    copyright: str | None = None
    privacy_policy: str | None = None
    input_placeholder: str | None = None
    custom_disclaimer: str | None = None
    customize_token_strategy: str | None = None
    prompt_public: bool | None = None
    app_base_url: str | None = None
    show_workflow_steps: bool | None = None
    use_icon_as_answer_icon: bool | None = None
    created_by: str | None = None
    created_at: int | None = None
    updated_by: str | None = None
    updated_at: int | None = None
    icon_url: str | None = None

    @field_validator("icon_type", mode="before")
    @classmethod
    def _normalize_icon_type(cls, value: Any) -> str | None:
        if hasattr(value, "value"):
            return value.value
        return value

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _normalize_timestamp(cls, value: datetime | int | None) -> int | None:
        return to_timestamp(value)


class TrialWorkflowPartialResponse(ResponseModel):
    id: str
    created_by: str | None = None
    created_at: int | None = None
    updated_by: str | None = None
    updated_at: int | None = None

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _normalize_timestamp(cls, value: datetime | int | None) -> int | None:
        return to_timestamp(value)


class TrialAppDetailResponse(ResponseModel):
    id: str
    name: str
    description: str | None = None
    mode: TrialAppMode = Field(validation_alias="mode_compatible_with_agent")
    icon_type: TrialIconType | None = None
    icon: str | None = None
    icon_background: str | None = None
    icon_url: str | None = None
    enable_site: bool
    enable_api: bool
    model_config_: TrialAppModelConfigResponse | None = Field(
        default=None,
        validation_alias=AliasChoices("app_model_config", "model_config"),
        alias="model_config",
    )
    workflow: TrialWorkflowPartialResponse | None = None
    api_base_url: str | None = None
    use_icon_as_answer_icon: bool | None = None
    max_active_requests: int | None = None
    created_by: str | None = None
    created_at: int | None = None
    updated_by: str | None = None
    updated_at: int | None = None
    deleted_tools: list[TrialDeletedToolResponse] = Field(default_factory=list)
    access_mode: str | None = None
    tags: list[TrialTagResponse] = Field(default_factory=list)
    permission_keys: list[str] = Field(default_factory=list)
    site: TrialSiteResponse

    @field_validator("icon_type", mode="before")
    @classmethod
    def _normalize_icon_type(cls, value: Any) -> str | None:
        if hasattr(value, "value"):
            return value.value
        return value

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _normalize_timestamp(cls, value: datetime | int | None) -> int | None:
        return to_timestamp(value)


class TrialDatasetResponse(ResponseModel):
    id: str
    name: str
    description: str | None = None
    permission: str | None = None
    data_source_type: str | None = None
    indexing_technique: str | None = None
    created_by: str | None = None
    created_at: int | None = None
    permission_keys: list[str] = Field(default_factory=list)

    @field_validator("created_at", mode="before")
    @classmethod
    def _normalize_timestamp(cls, value: datetime | int | None) -> int | None:
        return to_timestamp(value)


class TrialDatasetListResponse(ResponseModel):
    data: list[TrialDatasetResponse]
    has_more: bool
    limit: int
    total: int
    page: int


class TrialSimpleAccount(ResponseModel):
    id: str
    name: str | None = None
    email: str | None = None


class TrialWorkflowResponse(ResponseModel):
    id: str
    graph: JsonObject = Field(validation_alias=AliasChoices("graph_dict", "graph"))
    features: JsonObject = Field(default_factory=dict, validation_alias=AliasChoices("features_dict", "features"))
    hash: str | None = Field(default=None, validation_alias=AliasChoices("unique_hash", "hash"))
    version: str | None = None
    marked_name: str | None = None
    marked_comment: str | None = None
    created_by: TrialSimpleAccount | None = Field(
        default=None,
        validation_alias=AliasChoices("created_by_account", "created_by"),
    )
    created_at: int | None = None
    updated_by: TrialSimpleAccount | None = Field(
        default=None,
        validation_alias=AliasChoices("updated_by_account", "updated_by"),
    )
    updated_at: int | None = None
    tool_published: bool | None = None
    environment_variables: list[JsonObject] = Field(default_factory=list)
    conversation_variables: list[WorkflowConversationVariableResponse] = Field(default_factory=list)
    rag_pipeline_variables: list[JsonObject] = Field(default_factory=list)

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def _normalize_timestamp(cls, value: datetime | int | None) -> int | None:
        return to_timestamp(value)

    @field_validator("environment_variables", mode="before")
    @classmethod
    def _serialize_environment_variables(cls, value: Any) -> list[Any]:
        if value is None:
            return []

        result: list[Any] = []
        for item in value:
            if isinstance(item, Mapping):
                serialized = dict(item)
                if serialized.get("value_type") == "secret":
                    serialized["value"] = encrypter.full_mask_token()
                result.append(serialized)
            elif isinstance(item, SecretVariable):
                serialized = item.model_dump(mode="json")
                serialized["value"] = encrypter.full_mask_token()
                result.append(serialized)
            elif isinstance(item, LLMEnvironmentVariable):
                result.append(dump_environment_variable(item, mode="json"))
            elif isinstance(item, VariableBase):
                result.append(item.model_dump(mode="json"))
            else:
                result.append(item)
        return result


register_schema_models(
    console_ns,
    WorkflowRunRequest,
    ChatRequest,
    TextToSpeechRequest,
    CompletionRequest,
    TrialDatasetListQuery,
)
register_response_schema_models(
    console_ns,
    ParametersResponse,
    AudioBinaryResponse,
    AudioTranscriptResponse,
    SimpleResultResponse,
    SiteResponse,
    SuggestedQuestionsResponse,
    TrialAppDetailResponse,
    AgentAppComposerResponse,
    TrialDatasetListResponse,
    TrialWorkflowResponse,
)

simple_account_model = console_ns.models[TrialSimpleAccount.__name__]


@console_ns.route(
    "/trial-apps/<uuid:app_id>/files/upload",
    endpoint="trial_app_file_upload",
)
class TrialAppFileUploadApi(Resource):
    @error_responses(
        BlockedFileExtensionError,
        FilenameNotExistsError,
        FileTooLargeError,
        NoFileUploadedError,
        TooManyFilesError,
        UnsupportedFileTypeError,
    )
    @console_ns.doc(consumes=["multipart/form-data"], params=FILE_UPLOAD_PARAMS)
    @console_ns.response(HTTPStatus.CREATED, "File uploaded successfully", console_ns.models[FileResponse.__name__])
    @_trial_account_admission
    @get_trial_app
    @cloud_edition_billing_resource_check("documents")
    def post(self, request_context: RequestContext, trial_app: TrialAppRef) -> JsonResponseWithStatus:
        """Upload a file into the tenant that owns the trial app."""
        upload_file = upload_file_from_request_context(
            request_context=request_context,
            resource_tenant_id=trial_app.tenant_id,
        )
        return dump_response(FileResponse, upload_file), HTTPStatus.CREATED


@console_ns.route(
    "/trial-apps/<uuid:app_id>/remote-files/upload",
    endpoint="trial_app_remote_file_upload",
)
class TrialAppRemoteFileUploadApi(Resource):
    @error_responses(
        BlockedFileExtensionError,
        FileTooLargeError,
        RemoteFileAccessDeniedError,
        RemoteFileInvalidResponseError,
        RemoteFileInvalidUrlError,
        RemoteFileNotFoundError,
        RemoteFileUnavailableError,
        RemoteFileUrlBlockedError,
        UnsupportedFileTypeError,
    )
    @console_ns.expect(console_ns.models[RemoteFileUploadPayload.__name__])
    @console_ns.response(
        HTTPStatus.CREATED, "File uploaded successfully", console_ns.models[FileWithSignedUrl.__name__]
    )
    @_trial_account_admission
    @get_trial_app
    @cloud_edition_billing_resource_check("documents")
    @model_validate(RemoteFileUploadPayload)
    def post(
        self, payload: RemoteFileUploadPayload, request_context: RequestContext, trial_app: TrialAppRef
    ) -> JsonResponseWithStatus:
        """Upload a remote file into the tenant that owns the trial app."""
        remote_file = upload_remote_file(
            url=payload.url,
            actor=FileUploadActor(id=request_context.account_id, creator_role=CreatorUserRole.ACCOUNT),
            tenant_id=trial_app.tenant_id,
        )
        return dump_response(FileWithSignedUrl, remote_file), HTTPStatus.CREATED


@console_ns.route(
    "/trial-apps/<uuid:app_id>/workflows/run",
    endpoint="trial_app_workflow_run",
)
class TrialAppWorkflowRunApi(Resource):
    @error_responses(
        AppUnavailableError,
        CompletionRequestError,
        InvokeRateLimitHttpError,
        NotWorkflowAppError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
    )
    @console_ns.expect(console_ns.models[WorkflowRunRequest.__name__])
    @console_ns.response(HTTPStatus.OK, "Success")
    @_trial_account_admission
    @get_trial_app
    @model_validate(WorkflowRunRequest)
    def post(self, req_data: WorkflowRunRequest, request_context: RequestContext, trial_app: TrialAppRef) -> Response:
        """
        Run workflow
        """
        try:
            response = application_services().trial_apps.generation.generate_workflow(
                trial_app=trial_app,
                account_id=request_context.account_id,
                args=req_data.model_dump(),
            )
            # response-contract:ignore compact_generate_response
            return helper.compact_generate_response(response)
        except TrialAppNotWorkflowError as error:
            raise NotWorkflowAppError() from error
        except AppExecutionUnavailableError as error:
            raise AppNotFoundError() from error
        except AppDefinitionUnavailableError as error:
            raise AppUnavailableError() from error
        except AccountNotFoundError as error:
            raise UnauthorizedError("Account no longer exists.") from error
        except services.errors.app_model_config.AppModelConfigBrokenError as error:
            raise AppUnavailableError() from error
        except ProviderTokenNotInitError as ex:
            raise ProviderNotInitializeError(ex.description) from ex
        except QuotaExceededError as caught_error:
            raise ProviderQuotaExceededError() from caught_error
        except ModelCurrentlyNotSupportError as caught_error:
            raise ProviderModelCurrentlyNotSupportError() from caught_error
        except InvokeError as e:
            raise CompletionRequestError(e.description) from e
        except (AppInvokeQuotaExceededError, InvokeRateLimitError) as ex:
            raise InvokeRateLimitHttpError(ex.description) from ex
        except ValueError as e:
            raise e
        except Exception as caught_error:
            logger.exception("internal server error.")
            raise InternalServerError() from caught_error


@console_ns.route("/trial-apps/<uuid:app_id>/workflows/tasks/<string:task_id>/stop")
class TrialAppWorkflowTaskStopApi(Resource):
    @error_responses(NotWorkflowAppError)
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[SimpleResultResponse.__name__])
    @_trial_account_admission
    @get_trial_app
    def post(self, request_context: RequestContext, trial_app: TrialAppRef, task_id: str) -> dict[str, object]:
        """
        Stop workflow task
        """
        if trial_app.app_mode != "workflow":
            raise NotWorkflowAppError()

        application_services().app_tasks.stop_workflow_task(
            tenant_id=trial_app.tenant_id,
            app_id=trial_app.app_id,
            task_id=task_id,
            app_mode=AppMode.WORKFLOW,
            owner=None,
        )

        return dump_response(SimpleResultResponse, {"result": "success"})


@console_ns.route(
    "/trial-apps/<uuid:app_id>/chat-messages",
    endpoint="trial_app_chat_completion",
)
class TrialChatApi(Resource):
    @error_responses(
        AppUnavailableError,
        CompletionRequestError,
        InvokeRateLimitHttpError,
        NotChatAppError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
    )
    @console_ns.expect(console_ns.models[ChatRequest.__name__])
    @console_ns.response(HTTPStatus.OK, "Success")
    @_trial_account_admission
    @get_trial_app
    @model_validate(ChatRequest)
    def post(self, req_data: ChatRequest, request_context: RequestContext, trial_app: TrialAppRef) -> Response:
        args = req_data.model_dump()

        # Validate UUID values if provided
        if args.get("conversation_id"):
            args["conversation_id"] = uuid_value(args["conversation_id"])
        if args.get("parent_message_id"):
            args["parent_message_id"] = uuid_value(args["parent_message_id"])

        try:
            response = application_services().trial_apps.generation.generate_chat(
                trial_app=trial_app,
                account_id=request_context.account_id,
                args=args,
            )
            # response-contract:ignore compact_generate_response
            return helper.compact_generate_response(response)
        except TrialAppNotChatError as error:
            raise NotChatAppError() from error
        except AppExecutionUnavailableError as error:
            raise AppNotFoundError() from error
        except AppDefinitionUnavailableError as error:
            raise AppUnavailableError() from error
        except AccountNotFoundError as error:
            raise UnauthorizedError("Account no longer exists.") from error
        except services.errors.conversation.ConversationNotExistsError as caught_error:
            raise NotFoundError("Conversation Not Exists.") from caught_error
        except services.errors.conversation.ConversationCompletedError as caught_error:
            raise ConversationCompletedError() from caught_error
        except services.errors.app_model_config.AppModelConfigBrokenError as caught_error:
            logger.exception("App model config broken.")
            raise AppUnavailableError() from caught_error
        except AgentAppGeneratorError:
            raise AppUnavailableError() from None
        except ProviderTokenNotInitError as ex:
            raise ProviderNotInitializeError(ex.description) from ex
        except QuotaExceededError as caught_error:
            raise ProviderQuotaExceededError() from caught_error
        except ModelCurrentlyNotSupportError as caught_error:
            raise ProviderModelCurrentlyNotSupportError() from caught_error
        except InvokeError as e:
            raise CompletionRequestError(e.description) from e
        except (AppInvokeQuotaExceededError, InvokeRateLimitError) as ex:
            raise InvokeRateLimitHttpError(ex.description) from ex
        except ValueError as e:
            raise e
        except Exception as caught_error:
            logger.exception("internal server error.")
            raise InternalServerError() from caught_error


@console_ns.route(
    "/trial-apps/<uuid:app_id>/chat-messages/<string:task_id>/stop",
    endpoint="trial_app_stop_chat_completion",
)
class TrialChatTaskStopApi(Resource):
    @error_responses(NotChatAppError)
    @console_ns.response(200, "Success", console_ns.models[SimpleResultResponse.__name__])
    @_trial_account_admission
    @get_trial_app_for_stop
    def post(self, request_context: RequestContext, trial_app: TrialAppRef, task_id: str):
        if trial_app.app_mode not in {"chat", "agent-chat", "agent", "advanced-chat"}:
            raise NotChatAppError()

        app_mode = AppMode.value_of(trial_app.app_mode)
        if app_mode == AppMode.ADVANCED_CHAT:
            application_services().app_tasks.stop_workflow_task(
                tenant_id=trial_app.tenant_id,
                app_id=trial_app.app_id,
                task_id=task_id,
                app_mode=app_mode,
                owner=(CreatorUserRole.ACCOUNT, request_context.account_id),
            )
        else:
            application_services().app_tasks.stop_task(
                task_id=task_id,
                invoke_from=InvokeFrom.EXPLORE,
                user_id=request_context.account_id,
            )
        return SimpleResultResponse(result="success").model_dump(mode="json"), 200


@console_ns.route(
    "/trial-apps/<uuid:app_id>/messages/<uuid:message_id>/suggested-questions",
    endpoint="trial_app_suggested_question",
)
class TrialMessageSuggestedQuestionApi(Resource):
    @error_responses(
        AgentVersionNotFoundHTTPError,
        AppSuggestedQuestionsAfterAnswerDisabledError,
        AppUnavailableError,
        CompletionRequestError,
        NotChatAppError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
    )
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[SuggestedQuestionsResponse.__name__])
    @_trial_account_admission
    @get_trial_app
    def get(self, request_context: RequestContext, trial_app: TrialAppRef, message_id: UUID) -> dict[str, object]:
        if trial_app.app_mode not in {"chat", "agent-chat", "agent", "advanced-chat"}:
            raise NotChatAppError()

        try:
            questions = application_services().message_suggested_questions.get_suggested_questions(
                app_id=trial_app.app_id,
                app_owner_tenant_id=trial_app.tenant_id,
                expected_app_mode=trial_app.app_mode,
                actor=MessageAccount(account_id=request_context.account_id),
                invoke_from="explore",
                message_id=str(message_id),
            )
        except AppDefinitionUnavailableError as error:
            raise AppUnavailableError() from error
        except MessageActorNotFoundError as error:
            raise UnauthorizedError("Account no longer exists.") from error
        except MessageNotExistsError as caught_error:
            raise NotFoundError("Message not found") from caught_error
        except ConversationNotExistsError as caught_error:
            raise NotFoundError("Conversation not found") from caught_error
        except SuggestedQuestionsAfterAnswerDisabledError as caught_error:
            raise AppSuggestedQuestionsAfterAnswerDisabledError() from caught_error
        except ProviderTokenNotInitError as ex:
            raise ProviderNotInitializeError(ex.description) from ex
        except QuotaExceededError as caught_error:
            raise ProviderQuotaExceededError() from caught_error
        except ModelCurrentlyNotSupportError as caught_error:
            raise ProviderModelCurrentlyNotSupportError() from caught_error
        except InvokeError as e:
            raise CompletionRequestError(e.description) from e
        except AgentVersionNotFoundError as error:
            raise AgentVersionNotFoundHTTPError() from error
        except Exception as caught_error:
            logger.exception("internal server error.")
            raise InternalServerError() from caught_error

        return dump_response(SuggestedQuestionsResponse, {"data": questions})


def _trial_audio_errors[**P, R](view: Callable[P, R]) -> Callable[P, R]:
    @wraps(view)
    def decorated(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return view(*args, **kwargs)
        except (AppDefinitionUnavailableError, services.errors.app_model_config.AppModelConfigBrokenError) as error:
            raise AppUnavailableError() from error
        except NoAudioUploadedServiceError as error:
            raise NoAudioUploadedError() from error
        except AudioTooLargeServiceError as error:
            raise AudioTooLargeError(str(error)) from error
        except UnsupportedAudioTypeServiceError as error:
            raise UnsupportedAudioTypeError() from error
        except ProviderNotSupportSpeechToTextServiceError as error:
            raise ProviderNotSupportSpeechToTextError() from error
        except SpeechToTextDisabledServiceError as error:
            raise SpeechToTextDisabledError() from error
        except ProviderNotSupportTextToSpeechServiceError as error:
            raise ProviderNotSupportTextToSpeechError() from error
        except ProviderTokenNotInitError as error:
            raise ProviderNotInitializeError(error.description) from error
        except QuotaExceededError as error:
            raise ProviderQuotaExceededError() from error
        except ModelCurrentlyNotSupportError as error:
            raise ProviderModelCurrentlyNotSupportError() from error
        except InvokeError as error:
            raise CompletionRequestError(error.description) from error
        except AgentVersionNotFoundError as error:
            raise AgentVersionNotFoundHTTPError() from error
        except (BaseHTTPException, ValueError):
            raise
        except Exception as error:
            logger.exception("Trial audio operation failed")
            raise InternalServerError() from error

    return decorated


@console_ns.route(
    "/trial-apps/<uuid:app_id>/audio-to-text",
    endpoint="trial_app_audio",
)
class TrialChatAudioApi(Resource):
    @error_responses(
        AgentVersionNotFoundHTTPError,
        AppUnavailableError,
        AudioTooLargeError,
        CompletionRequestError,
        NoAudioUploadedError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderNotSupportSpeechToTextError,
        ProviderQuotaExceededError,
        SpeechToTextDisabledError,
        UnsupportedAudioTypeError,
    )
    @console_ns.doc(
        consumes=["multipart/form-data"],
        params={
            "file": {"description": "Audio file to transcribe", "in": "formData", "type": "file", "required": True}
        },
    )
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[AudioTranscriptResponse.__name__])
    @_trial_account_admission
    @get_trial_app
    def post(self, request_context: RequestContext, trial_app: TrialAppRef) -> dict[str, object]:
        # Let Flask handle multipart parsing errors before mapping audio operation failures.
        file = request.files.get("file")
        audio = AudioUpload(stream=file.stream, mime_type=file.mimetype) if file is not None else None
        return self._transcript_asr(request_context=request_context, trial_app=trial_app, audio=audio)

    @_trial_audio_errors
    def _transcript_asr(
        self, *, request_context: RequestContext, trial_app: TrialAppRef, audio: AudioUpload | None
    ) -> dict[str, object]:
        """Transcribe an upload; None lets the audio service report a missing file."""
        transcript = application_services().app_audio.transcript_asr(
            app=AudioAppRef(app_id=trial_app.app_id, tenant_id=trial_app.tenant_id, app_mode=trial_app.app_mode),
            audio=audio,
        )
        application_services().trial_apps.usage.record(app_id=trial_app.app_id, account_id=request_context.account_id)
        return dump_response(AudioTranscriptResponse, transcript)


@console_ns.route(
    "/trial-apps/<uuid:app_id>/text-to-audio",
    endpoint="trial_app_text",
)
class TrialChatTextApi(Resource):
    @error_responses(
        AgentVersionNotFoundHTTPError,
        AppUnavailableError,
        CompletionRequestError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderNotSupportTextToSpeechError,
        ProviderQuotaExceededError,
    )
    @console_ns.expect(console_ns.models[TextToSpeechRequest.__name__])
    @console_ns.doc(
        produces=list(SUPPORTED_TTS_AUDIO_MIME_TYPES),
        vendor={BINARY_RESPONSE_MEDIA_TYPES_VENDOR_KEY: list(SUPPORTED_TTS_AUDIO_MIME_TYPES)},
    )
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[AudioBinaryResponse.__name__])
    @_trial_account_admission
    @get_trial_app
    @model_validate(TextToSpeechRequest)
    @_trial_audio_errors
    def post(
        self, req_data: TextToSpeechRequest, request_context: RequestContext, trial_app: TrialAppRef
    ) -> Response | None:
        output = application_services().app_audio.transcript_tts(
            app=AudioAppRef(app_id=trial_app.app_id, tenant_id=trial_app.tenant_id, app_mode=trial_app.app_mode),
            account_id=request_context.account_id,
            text=req_data.text,
            voice=req_data.voice,
            message_id=req_data.message_id,
        )
        response = audio_binary_response(output)
        try:
            # Preserve usage after MIME inspection, including a missing message's
            # null response. Early provider/MIME failures do not consume a trial.
            application_services().trial_apps.usage.record(
                app_id=trial_app.app_id, account_id=request_context.account_id
            )
        except BaseException:
            if response is not None:
                close_stream(response)
            raise
        # response-contract:ignore audio_binary_response
        return response


@console_ns.route(
    "/trial-apps/<uuid:app_id>/completion-messages",
    endpoint="trial_app_completion",
)
class TrialCompletionApi(Resource):
    @error_responses(
        AppUnavailableError,
        CompletionRequestError,
        InvokeRateLimitHttpError,
        NotCompletionAppError,
        ProviderModelCurrentlyNotSupportError,
        ProviderNotInitializeError,
        ProviderQuotaExceededError,
    )
    @console_ns.expect(console_ns.models[CompletionRequest.__name__])
    @console_ns.response(HTTPStatus.OK, "Success")
    @_trial_account_admission
    @get_trial_app
    @model_validate(CompletionRequest)
    def post(self, req_data: CompletionRequest, request_context: RequestContext, trial_app: TrialAppRef) -> Response:
        try:
            response = application_services().trial_apps.generation.generate_completion(
                trial_app=trial_app,
                account_id=request_context.account_id,
                args=req_data.model_dump(),
            )
            # response-contract:ignore compact_generate_response
            return helper.compact_generate_response(response)
        except TrialAppNotCompletionError as error:
            raise NotCompletionAppError() from error
        except AppExecutionUnavailableError as error:
            raise AppNotFoundError() from error
        except AppDefinitionUnavailableError as error:
            raise AppUnavailableError() from error
        except AccountNotFoundError as error:
            raise UnauthorizedError("Account no longer exists.") from error
        except services.errors.conversation.ConversationNotExistsError as caught_error:
            raise NotFoundError("Conversation Not Exists.") from caught_error
        except services.errors.conversation.ConversationCompletedError as caught_error:
            raise ConversationCompletedError() from caught_error
        except services.errors.app_model_config.AppModelConfigBrokenError as caught_error:
            logger.exception("App model config broken.")
            raise AppUnavailableError() from caught_error
        except ProviderTokenNotInitError as ex:
            raise ProviderNotInitializeError(ex.description) from ex
        except QuotaExceededError as caught_error:
            raise ProviderQuotaExceededError() from caught_error
        except ModelCurrentlyNotSupportError as caught_error:
            raise ProviderModelCurrentlyNotSupportError() from caught_error
        except InvokeError as e:
            raise CompletionRequestError(e.description) from e
        except (AppInvokeQuotaExceededError, InvokeRateLimitError) as ex:
            raise InvokeRateLimitHttpError(ex.description) from ex
        except ValueError as e:
            raise e
        except Exception as caught_error:
            logger.exception("internal server error.")
            raise InternalServerError() from caught_error


@console_ns.route("/trial-apps/<uuid:app_id>/site")
class TrialSitApi(Resource):
    """Resource for trial app sites."""

    @error_responses(AppPreviewOwnerUnavailableHttpError, AppPreviewSiteUnavailableHttpError)
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[SiteResponse.__name__])
    @get_preview_app
    def get(self, app: AppPreviewRef) -> dict[str, object]:
        """Retrieve app site info.

        Returns the site configuration for the application including theme, icons, and text.
        """
        try:
            site = application_services().app_previews.get_site(app=app)
        except AppPreviewSiteUnavailableError as error:
            raise AppPreviewSiteUnavailableHttpError(str(error)) from error
        except AppPreviewOwnerUnavailableError as error:
            raise AppPreviewOwnerUnavailableHttpError(str(error)) from error
        return dump_response(SiteResponse, site)


@console_ns.route(
    "/trial-apps/<uuid:app_id>/parameters",
    endpoint="trial_app_parameters",
)
class TrialAppParameterApi(Resource):
    """Resource for app variables."""

    @error_responses(AppUnavailableError)
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[ParametersResponse.__name__])
    @get_preview_app
    def get(self, app: AppPreviewRef) -> dict[str, object]:
        """Retrieve app parameters."""

        try:
            parameters = application_services().app_definitions.get_public_parameters(app.app_id)
        except AppDefinitionUnavailableError:
            raise AppUnavailableError() from None

        return dump_response(ParametersResponse, parameters)


@console_ns.route("/trial-apps/<uuid:app_id>", endpoint="trial_app")
class AppApi(Resource):
    @error_responses(AppNotFoundError, AppPreviewSiteUnavailableHttpError, AppUnavailableError)
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[TrialAppDetailResponse.__name__])
    @_trial_account_admission
    @get_preview_app
    def get(self, app: AppPreviewRef, request_context: RequestContext) -> dict[str, object]:
        """Get app detail using the viewer's workspace for tool configuration."""
        try:
            detail = application_services().app_preview_details.get_detail(
                app=app,
                account_id=request_context.account_id,
                active_workspace_id=request_context.active_workspace_id,
            )
        except AppPreviewUnavailableError as error:
            raise AppNotFoundError() from error
        except AppDefinitionUnavailableError as error:
            raise AppUnavailableError() from error
        except AccountNotFoundError as error:
            raise UnauthorizedError("Account no longer exists.") from error
        except AppPreviewSiteUnavailableError as error:
            raise AppPreviewSiteUnavailableHttpError(str(error)) from error

        source = asdict(detail)
        source["api_base_url"] = normalize_api_base_url(dify_config.SERVICE_API_URL or request.host_url.rstrip("/"))
        source["site"] = {
            **asdict(detail.site),
            "app_base_url": dify_config.APP_WEB_URL or request.url_root.rstrip("/"),
        }
        return dump_response(TrialAppDetailResponse, source)


@console_ns.route("/trial-apps/<uuid:app_id>/agent-composer")
class TrialAgentComposerApi(Resource):
    @error_responses(AppUnavailableError)
    @console_ns.response(200, "Published Agent configuration", console_ns.models[AgentAppComposerResponse.__name__])
    @get_preview_app
    def get(self, app: AppPreviewRef):
        try:
            preview = application_services().app_previews.get_agent_composer(app=app)
        except AppDefinitionUnavailableError:
            raise AppUnavailableError() from None
        return dump_response(AgentAppComposerResponse, preview)


@console_ns.route(
    "/trial-apps/<uuid:app_id>/workflows",
    endpoint="trial_app_workflow",
)
class AppWorkflowApi(Resource):
    @error_responses(AppNotFoundError, AppUnavailableError)
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[TrialWorkflowResponse.__name__])
    @get_preview_app
    def get(self, app: AppPreviewRef) -> dict[str, object]:
        """Get a detached workflow definition after catalog preview admission."""
        try:
            workflow = application_services().app_preview_details.get_workflow(app=app)
        except AppPreviewUnavailableError as error:
            raise AppNotFoundError() from error
        except AppDefinitionUnavailableError as error:
            raise AppUnavailableError() from error
        return dump_response(TrialWorkflowResponse, workflow)


@console_ns.route(
    "/trial-apps/<uuid:app_id>/datasets",
    endpoint="trial_app_datasets",
)
class DatasetListApi(Resource):
    @error_responses(AppNotFoundError, NeedAddIdsError)
    @console_ns.doc(params=query_params_from_model(TrialDatasetListQuery))
    @console_ns.response(HTTPStatus.OK, "Success", console_ns.models[TrialDatasetListResponse.__name__])
    @get_preview_app
    def get(self, app: AppPreviewRef) -> dict[str, object]:
        # These legacy fields are response metadata: the query returns all
        # requested IDs without pagination. Keep their integer fallback and echo behavior.
        page = request.args.get("page", default=1, type=int)
        limit = request.args.get("limit", default=20, type=int)
        ids = request.args.getlist("ids")

        if not ids:
            raise NeedAddIdsError()
        try:
            datasets = application_services().app_previews.get_datasets(app=app, ids=ids)
        except AppPreviewUnavailableError as error:
            raise AppNotFoundError() from error

        response = {
            "data": datasets,
            "has_more": False,
            "limit": limit,
            "total": len(datasets),
            "page": page,
        }
        return dump_response(TrialDatasetListResponse, response)
