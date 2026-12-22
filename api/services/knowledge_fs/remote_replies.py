"""Reading KnowledgeFS reply bodies into the records the use cases take.

Each slice keeps its own reply schemas and names what it read in the error; this module holds
the decoding every slice shares.
"""

from pydantic import AliasChoices, AliasGenerator, BaseModel, ConfigDict, TypeAdapter, ValidationError
from pydantic.alias_generators import to_camel

from services.knowledge_fs.errors import KnowledgeFSRemoteReplyInvalidError

# A page of items: KnowledgeFS releases name the list ``data`` or ``items``.
ITEMS_OR_DATA = AliasChoices("data", "items")


def either_spelling(name: str) -> AliasChoices:
    """Accept a field under its snake_case or camelCase name.

    KnowledgeFS releases differ in spelling; when a reply carries both, the snake_case one counts.
    """
    return AliasChoices(name, to_camel(name))


class KnowledgeFSReply(BaseModel):
    """A KnowledgeFS reply body: snake_case or camelCase keys, unknown fields ignored."""

    model_config = ConfigDict(alias_generator=AliasGenerator(validation_alias=either_spelling), extra="ignore")


def read_reply[RecordT](reply: type[BaseModel], record: TypeAdapter[RecordT], body: object, *, subject: str) -> RecordT:
    """Validate ``body`` against ``reply`` and return it as ``record``.

    Raises ``KnowledgeFSRemoteReplyInvalidError`` naming ``subject`` when the body does not fit.
    """
    try:
        return record.validate_python(reply.model_validate(body).model_dump(by_alias=False))
    except ValidationError as error:
        raise KnowledgeFSRemoteReplyInvalidError(f"KnowledgeFS returned an invalid {subject} reply") from error


def check_reply(reply: type[BaseModel], body: object, *, subject: str) -> None:
    """Validate ``body`` against ``reply`` when only its shape matters, not its content.

    Raises ``KnowledgeFSRemoteReplyInvalidError`` naming ``subject`` when the body does not fit.
    """
    try:
        reply.model_validate(body)
    except ValidationError as error:
        raise KnowledgeFSRemoteReplyInvalidError(f"KnowledgeFS returned an invalid {subject} reply") from error


class ReplyReader:
    """``read_reply`` bound to the subject one slice names in its errors."""

    def __init__(self, subject: str) -> None:
        self._subject = subject

    def __call__[RecordT](self, reply: type[BaseModel], record: TypeAdapter[RecordT], body: object) -> RecordT:
        return read_reply(reply, record, body, subject=self._subject)
