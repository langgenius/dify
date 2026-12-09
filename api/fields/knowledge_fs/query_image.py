from pydantic import AliasChoices, Field

from fields.base import ResponseModel


class KnowledgeFSQueryImageResponse(ResponseModel):
    """One query image a retrieval run was asked with, enriched for console display.

    The gateway persists only the UploadFile reference and static metadata; the console fills in
    the file name and a short-lived signed preview URL for files the caller still owns.
    """

    # The camelCase spellings are read by the transports that still parse KnowledgeFS replies with this model.
    upload_file_id: str = Field(validation_alias=AliasChoices("upload_file_id", "uploadFileId"))
    byte_size: int | None = Field(default=None, ge=0, validation_alias=AliasChoices("byte_size", "byteSize"))
    mime_type: str | None = Field(default=None, validation_alias=AliasChoices("mime_type", "mimeType"))
    name: str | None = None
    preview_url: str | None = None
