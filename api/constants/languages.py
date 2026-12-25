language_timezone_mapping = {
    "en-US": "America/New_York",
    "zh-Hans": "Asia/Shanghai",
    "zh-Hant": "Asia/Taipei",
    "pt-BR": "America/Sao_Paulo",
    "es-ES": "Europe/Madrid",
    "fr-FR": "Europe/Paris",
    "de-DE": "Europe/Berlin",
    "ja-JP": "Asia/Tokyo",
    "ko-KR": "Asia/Seoul",
    "ru-RU": "Europe/Moscow",
    "it-IT": "Europe/Rome",
    "vi-VN": "Asia/Ho_Chi_Minh",
    "ro-RO": "Europe/Bucharest",
    "pl-PL": "Europe/Warsaw",
    "tr-TR": "Europe/Istanbul",
    "th-TH": "Asia/Bangkok",
    "id-ID": "Asia/Jakarta",
    "ar-TN": "Africa/Tunis",
    "nl-NL": "Europe/Amsterdam",
}

languages = list(language_timezone_mapping.keys())

# Accounts, Sites and exported DSLs may still hold these codes. Never reuse one for something else.
_REMOVED_LANGUAGES = frozenset({"az-AZ", "fa-IR", "hi-IN", "lo-LA", "sl-SI", "uk-UA"})


def supported_language(lang: str) -> str:
    """Validate a language code received from a client or an imported DSL.

    Returns a member of ``languages``. A language Dify no longer ships becomes
    English, so saving a record that still holds one keeps working. Raises
    ``ValueError`` for any other code.
    """
    if lang in languages:
        return lang
    if lang in _REMOVED_LANGUAGES:
        return languages[0]

    error = f"{lang} is not a valid language."
    raise ValueError(error)


def get_valid_language(lang: str | None) -> str:
    if lang and lang in languages:
        return lang
    return languages[0]
