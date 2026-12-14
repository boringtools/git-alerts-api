"""Environment parsing for the MCP server."""
import pytest

from config import Config, ConfigError

KEY = "GITALERTS_TEST_VALUE"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    monkeypatch.delenv(KEY, raising=False)


class TestGetEnv:
    def test_returns_the_value(self, monkeypatch):
        monkeypatch.setenv(KEY, "hello")
        assert Config.get_env(KEY) == "hello"

    @pytest.mark.parametrize("raw", [None, ""])
    def test_missing_or_empty_required_value_raises(self, monkeypatch, raw):
        if raw is not None:
            monkeypatch.setenv(KEY, raw)
        with pytest.raises(ConfigError, match=KEY):
            Config.get_env(KEY)

    def test_missing_optional_value_returns_none(self):
        assert Config.get_env(KEY, required=False) is None


class TestGetBool:
    @pytest.mark.parametrize("raw", ["true", "True", "1", "yes", "YES"])
    def test_true_values(self, monkeypatch, raw):
        monkeypatch.setenv(KEY, raw)
        assert Config.get_bool(KEY) is True

    @pytest.mark.parametrize("raw", ["false", "False", "0", "no", "NO"])
    def test_false_values(self, monkeypatch, raw):
        monkeypatch.setenv(KEY, raw)
        assert Config.get_bool(KEY) is False

    def test_missing_value_uses_the_default(self):
        assert Config.get_bool(KEY) is False
        assert Config.get_bool(KEY, default=True) is True

    @pytest.mark.parametrize("raw", ["maybe", "2", ""])
    def test_invalid_value_raises(self, monkeypatch, raw):
        monkeypatch.setenv(KEY, raw)
        with pytest.raises(ConfigError, match=KEY):
            Config.get_bool(KEY)


class TestGetInt:
    def test_parses_an_integer(self, monkeypatch):
        monkeypatch.setenv(KEY, "8000")
        assert Config.get_int(KEY) == 8000

    def test_missing_value_uses_the_default(self):
        assert Config.get_int(KEY) is None
        assert Config.get_int(KEY, default=7) == 7

    def test_invalid_value_raises(self, monkeypatch):
        monkeypatch.setenv(KEY, "eight")
        with pytest.raises(ConfigError, match=KEY):
            Config.get_int(KEY)


class TestGetList:
    def test_splits_on_commas(self, monkeypatch):
        monkeypatch.setenv(KEY, "a,b,c")
        assert Config.get_list(KEY) == ["a", "b", "c"]

    def test_missing_value(self):
        assert Config.get_list(KEY) == []
        assert Config.get_list(KEY, default=["a"]) == ["a"]
