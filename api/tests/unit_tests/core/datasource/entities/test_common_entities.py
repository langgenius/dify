from core.datasource.entities.common_entities import I18nObject


def test_i18n_object_fallback() -> None:
    # Only en_US provided
    obj = I18nObject(en_US="Hello")
    assert obj.en_US == "Hello"
    assert obj.zh_Hans == "Hello"
    assert obj.pt_BR == "Hello"
    assert obj.ja_JP == "Hello"
    assert obj.fr_FR == "Hello"

    # Some fields provided
    obj = I18nObject(en_US="Hello", zh_Hans="你好")
    assert obj.en_US == "Hello"
    assert obj.zh_Hans == "你好"
    assert obj.pt_BR == "Hello"
    assert obj.ja_JP == "Hello"
    assert obj.fr_FR == "Hello"


def test_i18n_object_all_fields() -> None:
    obj = I18nObject(en_US="Hello", zh_Hans="你好", pt_BR="Olá", ja_JP="こんにちは", fr_FR="Bonjour")
    assert obj.en_US == "Hello"
    assert obj.zh_Hans == "你好"
    assert obj.pt_BR == "Olá"
    assert obj.ja_JP == "こんにちは"
    assert obj.fr_FR == "Bonjour"


def test_i18n_object_to_dict() -> None:
    obj = I18nObject(en_US="Hello", zh_Hans="你好", pt_BR="Olá", ja_JP="こんにちは", fr_FR="Bonjour")
    expected_dict = {"en_US": "Hello", "zh_Hans": "你好", "pt_BR": "Olá", "ja_JP": "こんにちは", "fr_FR": "Bonjour"}
    assert obj.to_dict() == expected_dict


def test_i18n_object_fr_fr_from_payload() -> None:
    obj = I18nObject.model_validate({"en_US": "Weather", "fr_FR": "Météo"})
    assert obj.fr_FR == "Météo"
    assert obj.pt_BR == "Weather"


def test_i18n_object_empty_fr_fr_falls_back_to_en_us() -> None:
    obj = I18nObject.model_validate({"en_US": "Weather", "fr_FR": ""})
    assert obj.fr_FR == "Weather"


def test_i18n_object_fr_fr_round_trips_through_json() -> None:
    obj = I18nObject(en_US="Weather", fr_FR="Météo")
    assert I18nObject.model_validate_json(obj.model_dump_json()) == obj
    assert obj.to_dict()["fr_FR"] == "Météo"
