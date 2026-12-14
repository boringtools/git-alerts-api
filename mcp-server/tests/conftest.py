"""Shared fixtures for the MCP server test suite."""
import pytest

API_BASE_URL = "http://gitalerts.test"


@pytest.fixture(autouse=True)
def mcp_env(monkeypatch):
    """Every test gets a complete, fake environment and never a real API."""
    monkeypatch.setenv("GITALERTS_API_BASE_URL", API_BASE_URL)
    monkeypatch.setenv("GITALERTS_USERNAME", "mcp-user")
    monkeypatch.setenv("GITALERTS_PASSWORD", "mcp-pass-123")
