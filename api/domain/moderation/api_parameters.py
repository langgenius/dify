"""API moderation retains legacy coercion and unconstrained extension input values."""

from pydantic import BaseModel, Field

# Apps define the input names; values remain open to native objects, including File
# objects, until the HTTP adapter serializes them.
ModerationInputs = dict[str, object]


class ModerationInputParams(BaseModel):
    app_id: str = ""
    inputs: ModerationInputs = Field(default_factory=dict)
    query: str = ""


class ModerationOutputParams(BaseModel):
    app_id: str = ""
    text: str
