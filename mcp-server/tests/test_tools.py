"""Each MCP tool must call the right GitAlerts API route with the right body.

The table below is the contract between the MCP server and the REST API. If an
API route changes, the matching row here must change with it.
"""
import pytest
import responses

from tests.conftest import API_BASE_URL
from tools import (
    asset_tools,
    finding_tools,
    integration_tools,
    scan_tools,
    server_tools,
    settings_tools,
)
from utils.api_client import GitAlertsAPIClient

SCAN = {"id": 7, "type": "org_repos", "value": "acme", "status": "queued"}
FINDING = {"id": 3, "type": "AWS", "validated": False}
ASSET = {"id": 5, "host": "app.example.com", "state": "live"}
ASSET_DOMAIN = {"domain": "example.com", "total": 3, "live": 1}
FINDING_SOURCE = {"repository": "https://github.com/acme/app", "total": 2, "unvalidated": 1}


def api_page(results, count=None, has_next=False):
    """One page as the GitAlerts API returns it for scans and findings."""
    return {
        "count": len(results) if count is None else count,
        "next": "http://gitalerts.test/?page=2" if has_next else None,
        "previous": None,
        "results": results,
    }


@pytest.fixture
def api(monkeypatch):
    """Replace the HTTP layer. `api.calls` records requests, `api.result` is returned."""

    class Recorder:
        calls = []
        result = None
        error = None

    def fake_request(self, method, path, **kwargs):
        Recorder.calls.append({"method": method, "path": path, **kwargs})
        if Recorder.error:
            raise Recorder.error
        return Recorder.result

    Recorder.calls = []
    monkeypatch.setattr(GitAlertsAPIClient, "request", fake_request)
    return Recorder


# (tool, arguments, API response, expected request, expected return value)
TOOL_CONTRACT = [
    (
        scan_tools.list_all_scans, {}, api_page([SCAN]),
        {"method": "GET", "path": "/scans/", "params": {"page": 1}},
        {"scans": [SCAN], "count": 1, "page": 1, "next_page": None},
    ),
    (
        scan_tools.fetch_scan_details, {"id": 7}, SCAN,
        {"method": "GET", "path": "/scans/7/"},
        SCAN,
    ),
    (
        scan_tools.create_scan, {"type": "org_repos", "value": "acme"}, SCAN,
        {"method": "POST", "path": "/scans/", "json": {"type": "org_repos", "value": "acme"}},
        SCAN,
    ),
    (
        scan_tools.delete_scan, {"id": 7}, None,
        {"method": "DELETE", "path": "/scans/7/"},
        {"success": True, "message": "Scan 7 deleted successfully"},
    ),
    (
        scan_tools.get_scan_findings, {"id": 7}, api_page([FINDING]),
        {"method": "GET", "path": "/scans/7/findings/", "params": {"page": 1}},
        {"findings": [FINDING], "count": 1, "page": 1, "next_page": None},
    ),
    (
        finding_tools.list_all_findings, {}, api_page([FINDING]),
        {"method": "GET", "path": "/findings/", "params": {"page": 1}},
        {"findings": [FINDING], "count": 1, "page": 1, "next_page": None},
    ),
    (
        finding_tools.list_finding_sources, {"search": "acme"}, api_page([FINDING_SOURCE]),
        {"method": "GET", "path": "/findings/sources/", "params": {"page": 1, "search": "acme"}},
        {"sources": [FINDING_SOURCE], "count": 1, "page": 1, "next_page": None},
    ),
    (
        asset_tools.list_assets, {}, api_page([ASSET]),
        {"method": "GET", "path": "/assets/", "params": {"page": 1}},
        {"assets": [ASSET], "count": 1, "page": 1, "next_page": None},
    ),
    (
        asset_tools.list_asset_domains, {"search": "exam"}, api_page([ASSET_DOMAIN]),
        {"method": "GET", "path": "/assets/domains/", "params": {"page": 1, "search": "exam"}},
        {"domains": [ASSET_DOMAIN], "count": 1, "page": 1, "next_page": None},
    ),
    (
        asset_tools.delete_asset_domain, {"domain": "example.com"}, None,
        {"method": "DELETE", "path": "/assets/domains/example.com/"},
        {"success": True, "message": "Assets of example.com deleted successfully"},
    ),
    (
        finding_tools.get_finding_details, {"id": 3}, FINDING,
        {"method": "GET", "path": "/findings/3/"},
        FINDING,
    ),
    (
        finding_tools.update_finding, {"id": 3, "validated": True}, FINDING,
        {"method": "PATCH", "path": "/findings/3/", "json": {"validated": True}},
        FINDING,
    ),
    (
        finding_tools.delete_finding, {"id": 3}, None,
        {"method": "DELETE", "path": "/findings/3/"},
        {"success": True, "message": "Finding 3 deleted successfully"},
    ),
    (
        finding_tools.list_ignore_types, {}, [{"id": 1, "type": "AWS"}],
        {"method": "GET", "path": "/finding-ignores/types/"},
        {"ignore_types": [{"id": 1, "type": "AWS"}]},
    ),
    (
        finding_tools.create_ignore_type, {"type": "AWS"}, {"id": 1, "type": "AWS"},
        {"method": "POST", "path": "/finding-ignores/types/", "json": {"type": "AWS"}},
        {"id": 1, "type": "AWS"},
    ),
    (
        finding_tools.delete_ignore_type, {"id": 1}, None,
        {"method": "DELETE", "path": "/finding-ignores/types/1"},
        {"success": True, "message": "Ignore type 1 deleted successfully"},
    ),
    (
        finding_tools.list_ignore_domains, {}, [{"id": 2, "domain": "acme.test"}],
        {"method": "GET", "path": "/finding-ignores/domains/"},
        {"ignore_domains": [{"id": 2, "domain": "acme.test"}]},
    ),
    (
        finding_tools.create_ignore_domain, {"domain": "acme.test"},
        {"id": 2, "domain": "acme.test"},
        {"method": "POST", "path": "/finding-ignores/domains/", "json": {"domain": "acme.test"}},
        {"id": 2, "domain": "acme.test"},
    ),
    (
        finding_tools.delete_ignore_domain, {"id": 2}, None,
        {"method": "DELETE", "path": "/finding-ignores/domains/2"},
        {"success": True, "message": "Ignore domain 2 deleted successfully"},
    ),
    (
        settings_tools.get_settings, {}, {"skip_recent_days": 15},
        {"method": "GET", "path": "/settings/"},
        {"skip_recent_days": 15},
    ),
    (
        settings_tools.update_settings, {"skip_recent_days": 30, "verified_only": False},
        {"skip_recent_days": 30},
        {
            "method": "PATCH",
            "path": "/settings/",
            "json": {"skip_recent_days": 30, "verified_only": False},
        },
        {"skip_recent_days": 30},
    ),
    (
        integration_tools.list_integrations, {}, [{"id": 4, "provider": "github"}],
        {"method": "GET", "path": "/integrations/"},
        {"integrations": [{"id": 4, "provider": "github"}]},
    ),
    (
        integration_tools.validate_integration, {"id": 4}, {"status": "pending"},
        {"method": "POST", "path": "/integrations/4/validate/"},
        {"status": "pending"},
    ),
]


@pytest.mark.parametrize(
    "tool, arguments, api_response, expected_request, expected_return",
    TOOL_CONTRACT,
    ids=[row[0].__name__ for row in TOOL_CONTRACT],
)
def test_tool_calls_the_api_and_shapes_the_result(
    api, tool, arguments, api_response, expected_request, expected_return
):
    api.result = api_response

    result = tool(**arguments)

    assert api.calls == [expected_request]
    assert result == expected_return


@pytest.mark.parametrize(
    "tool, arguments", [(row[0], row[1]) for row in TOOL_CONTRACT],
    ids=[row[0].__name__ for row in TOOL_CONTRACT],
)
def test_tool_reports_api_failures_with_context(api, tool, arguments):
    api.error = RuntimeError("503 Server Error")

    with pytest.raises(Exception, match="Failed to .*503 Server Error"):
        tool(**arguments)


class TestCreateScan:
    @pytest.mark.parametrize(
        "scan_type",
        [
            "org_repos",
            "org_users",
            "search_code",
            "search_commits",
            "search_issues",
            "search_repos",
            "search_users",
            "js_bundles",
            "js_domain",
            "gitlab_group",
            "gitlab_instance",
            "gitlab_search_projects",
            "domain_hosts",
            "domain_exposures",
            "postman_search",
            "postman_workspace",
        ],
    )
    def test_accepts_every_scan_type_the_api_supports(self, api, scan_type):
        scan_tools.create_scan(type=scan_type, value="acme")

        assert api.calls[0]["json"] == {"type": scan_type, "value": "acme"}

    @pytest.mark.parametrize("scan_type", ["search_gists", "", "ORG_REPOS"])
    def test_rejects_an_unknown_type_before_calling_the_api(self, api, scan_type):
        with pytest.raises(ValueError, match="Invalid scan type"):
            scan_tools.create_scan(type=scan_type, value="acme")

        assert api.calls == []


class TestListAllFindings:
    def test_maps_every_filter_to_its_query_parameter(self, api):
        api.result = api_page([])

        finding_tools.list_all_findings(
            type="AWS",
            repository="https://github.com/acme/app",
            email="dev@acme.test",
            validated=True,
            scan_id=7,
            search="billing",
            kind="exposure",
            severity="high",
        )

        assert api.calls[0]["params"] == {
            "page": 1,
            "type": "AWS",
            "repository": "https://github.com/acme/app",
            "email": "dev@acme.test",
            "validated": True,
            "scan": 7,
            "search": "billing",
            "kind": "exposure",
            "severity": "high",
        }

    def test_asset_filters_map_to_their_query_parameters(self, api):
        api.result = api_page([])

        asset_tools.list_assets(
            domain="example.com", state="live", http_status=200, scan_id=7, search="admin"
        )

        assert api.calls[0]["params"] == {
            "page": 1,
            "domain": "example.com",
            "state": "live",
            "http_status": 200,
            "scan": 7,
            "search": "admin",
        }

    def test_validated_false_is_sent_and_not_dropped(self, api):
        api.result = api_page([])

        finding_tools.list_all_findings(validated=False)

        assert api.calls[0]["params"] == {"page": 1, "validated": False}


PAGED_TOOLS = [
    (scan_tools.list_all_scans, {}, "scans"),
    (scan_tools.get_scan_findings, {"id": 7}, "findings"),
    (finding_tools.list_all_findings, {}, "findings"),
    (asset_tools.list_assets, {}, "assets"),
    (asset_tools.list_asset_domains, {}, "domains"),
]


@pytest.mark.parametrize(
    "tool, arguments, key", PAGED_TOOLS, ids=[row[0].__name__ for row in PAGED_TOOLS]
)
class TestPaging:
    def test_asks_for_the_requested_page_and_size(self, api, tool, arguments, key):
        api.result = api_page([])

        tool(**arguments, page=3, page_size=50)

        assert api.calls[0]["params"]["page"] == 3
        assert api.calls[0]["params"]["page_size"] == 50

    def test_page_size_is_left_to_the_api_by_default(self, api, tool, arguments, key):
        api.result = api_page([])

        tool(**arguments)

        assert "page_size" not in api.calls[0]["params"]

    def test_reports_the_total_and_the_next_page(self, api, tool, arguments, key):
        api.result = api_page([{"id": 1}, {"id": 2}], count=60, has_next=True)

        result = tool(**arguments, page=2)

        assert result == {key: [{"id": 1}, {"id": 2}], "count": 60, "page": 2, "next_page": 3}

    def test_last_page_has_no_next_page(self, api, tool, arguments, key):
        api.result = api_page([{"id": 1}], count=26, has_next=False)

        assert tool(**arguments, page=2)["next_page"] is None

    @pytest.mark.parametrize(
        "paging",
        [{"page": 0}, {"page": -1}, {"page_size": 0}, {"page_size": 101}],
    )
    def test_rejects_invalid_paging_before_calling_the_api(
        self, api, tool, arguments, key, paging
    ):
        with pytest.raises(ValueError, match="page"):
            tool(**arguments, **paging)

        assert api.calls == []


class TestUpdateSettings:
    def test_sends_only_the_given_fields(self, api):
        settings_tools.update_settings(org_repos_only=True)

        assert api.calls[0]["json"] == {"org_repos_only": True}

    def test_false_and_zero_are_sent_and_not_dropped(self, api):
        settings_tools.update_settings(skip_recent_days=0, verified_only=False)

        assert api.calls[0]["json"] == {"skip_recent_days": 0, "verified_only": False}

    def test_rejects_a_negative_skip_window(self, api):
        with pytest.raises(ValueError, match="0 or greater"):
            settings_tools.update_settings(skip_recent_days=-1)

        assert api.calls == []

    def test_rejects_a_call_with_nothing_to_update(self, api):
        with pytest.raises(ValueError, match="At least one parameter"):
            settings_tools.update_settings()

        assert api.calls == []


class TestHealthCheck:
    def test_healthy_when_the_api_answers(self, api):
        api.result = {"name": "GitAlerts API", "version": "1.0.0", "status": "healthy"}

        result = server_tools.health_check()

        assert api.calls == [{"method": "GET", "path": "/"}]
        assert result["status"] == "healthy"
        assert result["api"] == api.result
        assert result["mcp_server"] == {"name": "GitAlerts MCP Server", "version": "1.0.0"}
        assert "api_error" not in result
        assert "timestamp" in result

    def test_degraded_when_the_api_is_down(self, api):
        api.error = ConnectionError("connection refused")

        result = server_tools.health_check()

        assert result["status"] == "degraded"
        assert result["api_error"] == "connection refused"
        assert "api" not in result

    def test_degraded_when_configuration_is_missing(self, monkeypatch):
        monkeypatch.delenv("GITALERTS_PASSWORD")

        result = server_tools.health_check()

        assert result["status"] == "degraded"
        assert "GITALERTS_PASSWORD" in result["api_error"]


def test_consecutive_tool_calls_reuse_one_login():
    with responses.RequestsMock() as http:
        http.post(f"{API_BASE_URL}/api/token/", json={"access": "a", "refresh": "r"})
        empty_page = {"count": 0, "next": None, "previous": None, "results": []}
        http.get(f"{API_BASE_URL}/scans/", json=empty_page)
        http.get(f"{API_BASE_URL}/findings/", json=empty_page)

        scan_tools.list_all_scans()
        finding_tools.list_all_findings()

        logins = [c for c in http.calls if c.request.url.endswith("/api/token/")]
        assert len(logins) == 1


@pytest.mark.parametrize("domain", ["", "example.com/../../scans/7", "example.com?x=1", "a#b"])
def test_delete_asset_domain_rejects_anything_that_could_change_the_route(api, domain):
    with pytest.raises(ValueError, match="bare domain name"):
        asset_tools.delete_asset_domain(domain)

    assert api.calls == []
