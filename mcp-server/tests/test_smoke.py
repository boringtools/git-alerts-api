"""Proves the MCP server package imports with the test environment."""
from utils.api_client import GitAlertsAPIClient

from tests.conftest import API_BASE_URL


def test_client_reads_its_configuration_from_the_environment():
    client = GitAlertsAPIClient()

    assert client.base_url == API_BASE_URL
    assert client.username == "mcp-user"
    assert client.access_token is None
