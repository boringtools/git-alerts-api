"""The tool names and argument names are the public interface of this server.
MCP clients and saved prompts refer to them, so a rename or removal is a
breaking change and must show up here."""
import asyncio

import main

EXPECTED_TOOLS = {
    "list_all_scans": {"page", "page_size"},
    "fetch_scan_details": {"id"},
    "create_scan": {"type", "value"},
    "delete_scan": {"id"},
    "get_scan_findings": {"id", "page", "page_size"},
    "list_all_findings": {
        "type",
        "repository",
        "email",
        "validated",
        "scan_id",
        "search",
        "page",
        "page_size",
        "kind",
        "severity",
    },
    "get_finding_details": {"id"},
    "update_finding": {"id", "validated"},
    "delete_finding": {"id"},
    "list_ignore_types": set(),
    "create_ignore_type": {"type"},
    "delete_ignore_type": {"id"},
    "list_ignore_domains": set(),
    "create_ignore_domain": {"domain"},
    "delete_ignore_domain": {"id"},
    "list_assets": {
        "domain",
        "state",
        "http_status",
        "scan_id",
        "search",
        "page",
        "page_size",
    },
    "list_asset_domains": {"search", "page", "page_size"},
    "list_finding_sources": {"search", "page", "page_size"},
    "delete_asset_domain": {"domain"},
    "get_settings": set(),
    "update_settings": {"skip_recent_days", "verified_only", "org_repos_only"},
    "list_integrations": set(),
    "validate_integration": {"id"},
    "health_check": set(),
}


def registered_tools():
    return {tool.name: tool for tool in asyncio.run(main.mcp.list_tools())}


def test_server_exposes_exactly_the_expected_tools():
    assert set(registered_tools()) == set(EXPECTED_TOOLS)


def test_tool_arguments_are_stable():
    actual = {
        name: set(tool.parameters.get("properties", {}))
        for name, tool in registered_tools().items()
    }

    assert actual == EXPECTED_TOOLS


def test_every_tool_has_a_description():
    for name, tool in registered_tools().items():
        assert tool.description and tool.description.strip(), f"{name} has no description"
