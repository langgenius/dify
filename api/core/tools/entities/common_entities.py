from typing import TypedDict

from pydantic import BaseModel, Field, model_validator


class I18nObjectDict(TypedDict):
    zh_Hans: str | None
    en_US: str
    pt_BR: str | None
    ja_JP: str | None
    fr_FR: str | None


class I18nObject(BaseModel):
    """
    Model class for i18n object.
    """

    en_US: str  # noqa: N815  # Public field name.
    zh_Hans: str | None = Field(default=None)  # noqa: N815  # Public field name.
    pt_BR: str | None = Field(default=None)  # noqa: N815  # Public field name.
    ja_JP: str | None = Field(default=None)  # noqa: N815  # Public field name.
    fr_FR: str | None = Field(default=None)  # noqa: N815  # Public field name.

    @model_validator(mode="after")
    def _populate_missing_locales(self):
        """Fill every missing optional locale with the English text.

        Precondition: ``en_US`` passed field validation.
        Postcondition: each of ``zh_Hans``, ``pt_BR``, ``ja_JP`` and ``fr_FR`` keeps its
        provided value when non-empty and otherwise equals ``en_US``. Never raises.
        """
        self.zh_Hans = self.zh_Hans or self.en_US
        self.pt_BR = self.pt_BR or self.en_US
        self.ja_JP = self.ja_JP or self.en_US
        self.fr_FR = self.fr_FR or self.en_US
        return self

    def to_dict(self) -> I18nObjectDict:
        """Return the public locale mapping.

        Precondition: the instance was built through model validation.
        Postcondition: the result has exactly the keys of ``I18nObjectDict``,
        with the current field values. Never raises and does not mutate ``self``.
        """
        result: I18nObjectDict = {
            "zh_Hans": self.zh_Hans,
            "en_US": self.en_US,
            "pt_BR": self.pt_BR,
            "ja_JP": self.ja_JP,
            "fr_FR": self.fr_FR,
        }
        return result
