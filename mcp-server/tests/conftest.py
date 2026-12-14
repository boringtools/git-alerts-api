"""Shared fixtures for the MCP server test suite."""
import pytest

from utils.api_client import get_client

API_BASE_URL = "http://gitalerts.test"


@pytest.fixture(autouse=True)
def mcp_env(monkeypatch):
    """Every test gets a complete, fake environment and never a real API."""
    monkeypatch.setenv("GITALERTS_API_BASE_URL", API_BASE_URL)
    monkeypatch.setenv("GITALERTS_USERNAME", "mcp-user")
    monkeypatch.setenv("GITALERTS_PASSWORD", "mcp-pass-123")


@pytest.fixture(autouse=True)
def fresh_client():
    """The tools share one cached client. Drop it so tests cannot affect each other."""
    get_client.cache_clear()
    yield
    get_client.cache_clear()
