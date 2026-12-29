import dataclasses

import pytest

from shopping_list.config import ConfigError, Settings

POSITIVE_INTS = [
    "max_body_bytes",
    "item_limit",
    "prompt_max_length",
    "rate_limit_general_per_minute",
    "rate_limit_ai_per_minute",
    "ollama_timeout_seconds",
    "ollama_max_output_tokens",
]


def test_defaults_are_safe():
    settings = Settings.from_env({})

    assert settings.auth_disabled is False
    assert settings.ai_disabled is False
    assert settings.ollama_think is None
    assert settings.google_cloud_project is None
    assert settings.ollama_url.startswith("http")
    assert settings.ollama_model


def test_defaults_match_the_defaults_of_the_class():
    assert Settings.from_env({}) == Settings()


@pytest.mark.parametrize("field", POSITIVE_INTS)
def test_default_limits_are_positive(field):
    assert getattr(Settings.from_env({}), field) > 0


@pytest.mark.parametrize("field", POSITIVE_INTS)
def test_positive_int_is_read(field):
    assert getattr(Settings.from_env({field.upper(): "17"}), field) == 17


@pytest.mark.parametrize("field", POSITIVE_INTS)
def test_one_is_the_smallest_valid_int(field):
    assert getattr(Settings.from_env({field.upper(): "1"}), field) == 1


@pytest.mark.parametrize("field", POSITIVE_INTS)
@pytest.mark.parametrize("value", ["0", "-1", "abc", "1.5"])
def test_invalid_int_is_rejected(field, value):
    with pytest.raises(ConfigError, match=field.upper()):
        Settings.from_env({field.upper(): value})


@pytest.mark.parametrize("field", ["auth_disabled", "ai_disabled", "ollama_think"])
@pytest.mark.parametrize(("value", "expected"), [("true", True), ("false", False)])
def test_bool_is_read(field, value, expected):
    assert getattr(Settings.from_env({field.upper(): value}), field) is expected


@pytest.mark.parametrize("field", ["auth_disabled", "ai_disabled", "ollama_think"])
def test_invalid_bool_is_rejected(field):
    with pytest.raises(ConfigError, match=field.upper()):
        Settings.from_env({field.upper(): "maybe"})


def test_empty_think_option_means_unset():
    assert Settings.from_env({"OLLAMA_THINK": ""}).ollama_think is None


@pytest.mark.parametrize("field", ["google_cloud_project", "firestore_database", "ollama_model"])
def test_string_is_read(field):
    assert getattr(Settings.from_env({field.upper(): "some-value"}), field) == "some-value"


@pytest.mark.parametrize("url", ["http://ollama.example:1234", "https://ollama.example"])
def test_ollama_url_is_read(url):
    assert Settings.from_env({"OLLAMA_URL": url}).ollama_url == url


@pytest.mark.parametrize(
    "url", ["ftp://ollama.example", "ollama.example", "file:///etc", "http://"]
)
def test_invalid_ollama_url_is_rejected(url):
    with pytest.raises(ConfigError, match="OLLAMA_URL"):
        Settings.from_env({"OLLAMA_URL": url})


def test_cors_origins_are_a_comma_separated_list():
    env = {"CORS_ALLOWED_ORIGINS": "https://a.example, https://b.example"}

    origins = Settings.from_env(env).cors_allowed_origins

    assert origins == ("https://a.example", "https://b.example")


def test_log_level_is_read():
    assert Settings.from_env({"LOG_LEVEL": "WARNING"}).log_level == "WARNING"


def test_invalid_log_level_is_rejected():
    with pytest.raises(ConfigError, match="LOG_LEVEL"):
        Settings.from_env({"LOG_LEVEL": "LOUD"})


def test_process_environment_is_used_by_default(monkeypatch):
    monkeypatch.setenv("OLLAMA_MODEL", "model-from-environment")

    assert Settings.from_env().ollama_model == "model-from-environment"


def test_settings_are_immutable():
    with pytest.raises(dataclasses.FrozenInstanceError):
        Settings().auth_disabled = True
