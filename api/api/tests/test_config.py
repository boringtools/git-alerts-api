"""Environment parsing used by settings.py. A wrong value here changes how the
whole service boots, so every branch is pinned."""
import pytest

from api.config import Config, ConfigError

KEY = "GITALERTS_TEST_VALUE"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv(KEY, raising=False)


class TestGetEnv:
    def test_returns_the_value(self, monkeypatch):
        monkeypatch.setenv(KEY, "hello")
        assert Config.get_env(KEY) == "hello"

    def test_missing_required_value_raises(self):
        with pytest.raises(ConfigError, match=KEY):
            Config.get_env(KEY)

    def test_empty_required_value_raises(self, monkeypatch):
        monkeypatch.setenv(KEY, "")
        with pytest.raises(ConfigError):
            Config.get_env(KEY)

    def test_missing_optional_value_returns_none(self):
        assert Config.get_env(KEY, required=False) is None


class TestGetBool:
    @pytest.mark.parametrize("raw", ["True", "true", "TRUE"])
    def test_true_values(self, monkeypatch, raw):
        monkeypatch.setenv(KEY, raw)
        assert Config.get_bool(KEY) is True

    @pytest.mark.parametrize("raw", ["False", "false", "FALSE"])
    def test_false_values(self, monkeypatch, raw):
        monkeypatch.setenv(KEY, raw)
        assert Config.get_bool(KEY) is False

    def test_missing_value_uses_the_default(self):
        assert Config.get_bool(KEY) is False
        assert Config.get_bool(KEY, default=True) is True

    @pytest.mark.xfail(
        strict=True,
        reason="B1: get_bool builds ConfigError but never raises it, so a bad "
        "DEBUG value silently becomes None",
    )
    @pytest.mark.parametrize("raw", ["maybe", "enabled", "2", "tru"])
    def test_invalid_value_raises(self, monkeypatch, raw):
        monkeypatch.setenv(KEY, raw)
        with pytest.raises(ConfigError, match=KEY):
            Config.get_bool(KEY)


class TestGetInt:
    def test_parses_an_integer(self, monkeypatch):
        monkeypatch.setenv(KEY, "5432")
        assert Config.get_int(KEY) == 5432

    def test_missing_value_uses_the_default(self):
        assert Config.get_int(KEY) is None
        assert Config.get_int(KEY, default=7) == 7

    def test_invalid_value_raises(self, monkeypatch):
        monkeypatch.setenv(KEY, "five")
        with pytest.raises(ConfigError, match=KEY):
            Config.get_int(KEY)


class TestGetList:
    def test_splits_on_commas(self, monkeypatch):
        monkeypatch.setenv(KEY, "localhost,127.0.0.1,api")
        assert Config.get_list(KEY) == ["localhost", "127.0.0.1", "api"]

    def test_single_value(self, monkeypatch):
        monkeypatch.setenv(KEY, "localhost")
        assert Config.get_list(KEY) == ["localhost"]

    def test_missing_value_returns_an_empty_list(self):
        assert Config.get_list(KEY) == []

    def test_missing_value_uses_the_default(self):
        assert Config.get_list(KEY, default=["a"]) == ["a"]


class TestRequireExecutable:
    def test_passes_when_the_binary_is_on_path(self, monkeypatch):
        monkeypatch.setattr("shutil.which", lambda name: f"/usr/bin/{name}")
        Config.require_executable("trufflehog")

    def test_raises_when_the_binary_is_missing(self, monkeypatch):
        monkeypatch.setattr("shutil.which", lambda name: None)
        with pytest.raises(ConfigError, match="trufflehog"):
            Config.require_executable("trufflehog")
