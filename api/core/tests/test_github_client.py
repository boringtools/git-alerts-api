"""GitHub client contract: headers, errors, rate limits, pagination and the
URL each public method calls. No real network: `responses` intercepts requests."""
import time

import pytest
import requests
import responses

from core.clients.github_client import (
    GitHubAPIError,
    GitHubAuthError,
    GitHubClient,
    GitHubRateLimitError,
)

API = "https://api.github.com"
TOKEN = "ghp_exampletoken0123456789"


@pytest.fixture
def client():
    return GitHubClient(token=TOKEN)


@pytest.fixture
def http():
    with responses.RequestsMock(assert_all_requests_are_fired=False) as mock:
        yield mock


def rate_limited(resource="core", reset_in=0):
    return {
        "status": 403,
        "json": {"message": "API rate limit exceeded"},
        "headers": {
            "X-RateLimit-Remaining": "0",
            "X-RateLimit-Resource": resource,
            "X-RateLimit-Reset": str(int(time.time()) + reset_in),
        },
    }


class TestRequest:
    def test_sends_the_token_and_accept_header(self, client, http):
        http.get(f"{API}/user", json={})

        client._request("GET", f"{API}/user")

        sent = http.calls[0].request.headers
        assert sent["Authorization"] == f"Bearer {TOKEN}"
        assert sent["Accept"] == "application/vnd.github.v3+json"

    def test_401_raises_auth_error(self, client, http):
        http.get(f"{API}/user", status=401, json={"message": "Bad credentials"})

        with pytest.raises(GitHubAuthError):
            client._request("GET", f"{API}/user")

    def test_network_failure_raises_api_error(self, client, http):
        http.get(f"{API}/user", body=requests.ConnectionError("boom"))

        with pytest.raises(GitHubAPIError, match="Network error"):
            client._request("GET", f"{API}/user")

    def test_other_error_statuses_are_returned_to_the_caller(self, client, http):
        http.get(f"{API}/user", status=500)

        assert client._request("GET", f"{API}/user").status_code == 500

    def test_403_without_rate_limit_headers_is_not_retried(self, client, http, no_sleep):
        http.get(f"{API}/user", status=403, json={"message": "Forbidden"})

        assert client._request("GET", f"{API}/user").status_code == 403
        assert len(http.calls) == 1
        assert no_sleep == []


class TestRateLimits:
    def test_core_limit_waits_for_the_reset_then_retries(self, client, http, no_sleep):
        http.get(f"{API}/user", **rate_limited("core", reset_in=100))
        http.get(f"{API}/user", json={"login": "alice"})

        response = client._request("GET", f"{API}/user")

        assert response.status_code == 200
        assert len(http.calls) == 2
        assert len(no_sleep) == 1
        assert 97 <= no_sleep[0] <= 100

    def test_reset_time_in_the_past_does_not_sleep_negative(self, client, http, no_sleep):
        http.get(f"{API}/user", **rate_limited("core", reset_in=-50))
        http.get(f"{API}/user", json={})

        client._request("GET", f"{API}/user")

        assert no_sleep == [0]

    def test_core_limit_gives_up_after_three_retries(self, client, http, no_sleep):
        http.get(f"{API}/user", **rate_limited("core"))

        with pytest.raises(GitHubRateLimitError, match="core"):
            client._request("GET", f"{API}/user")

        assert len(http.calls) == 4  # first attempt + 3 retries

    def test_search_limit_gives_up_after_twenty_retries(self, client, http, no_sleep):
        http.get(f"{API}/search/code", **rate_limited("search"))

        with pytest.raises(GitHubRateLimitError, match="search"):
            client._request("GET", f"{API}/search/code")

        assert len(http.calls) == 21  # first attempt + 20 retries

    def test_retry_keeps_the_original_query_params(self, client, http, no_sleep):
        http.get(f"{API}/search/code", **rate_limited("search"))
        http.get(f"{API}/search/code", json={"items": []})

        client._request("GET", f"{API}/search/code", params={"q": "acme"})

        assert http.calls[1].request.url == f"{API}/search/code?q=acme"

    def test_secondary_rate_limit_is_not_retried(self, client, http, no_sleep):
        """B14 (pinned, design question): GitHub signals secondary limits with
        429 or 403 + Retry-After. Today neither is retried, so the scan fails."""
        http.get(f"{API}/orgs/acme/repos", status=429, headers={"Retry-After": "30"})

        with pytest.raises(GitHubAPIError):
            client.get_org_repos("acme")

        assert len(http.calls) == 1
        assert no_sleep == []


class TestGetAllPages:
    def test_single_page(self, client, http):
        http.get(f"{API}/orgs/acme/repos", json=[{"id": 1}, {"id": 2}])

        assert client._get_all_pages(f"{API}/orgs/acme/repos") == [{"id": 1}, {"id": 2}]
        assert http.calls[0].request.url == f"{API}/orgs/acme/repos?per_page=100"

    def test_follows_the_next_link_until_the_last_page(self, client, http):
        page2 = f"{API}/organizations/1/repos?per_page=100&page=2"
        page3 = f"{API}/organizations/1/repos?per_page=100&page=3"
        http.get(
            f"{API}/orgs/acme/repos",
            json=[{"id": 1}],
            headers={"Link": f'<{page2}>; rel="next", <{page3}>; rel="last"'},
        )
        http.get(page2, json=[{"id": 2}], headers={"Link": f'<{page3}>; rel="next"'})
        http.get(page3, json=[{"id": 3}])

        result = client._get_all_pages(f"{API}/orgs/acme/repos")

        assert result == [{"id": 1}, {"id": 2}, {"id": 3}]
        # The next URL is used exactly as GitHub returned it, with no params re-added.
        assert [call.request.url for call in http.calls[1:]] == [page2, page3]

    def test_error_status_raises(self, client, http):
        http.get(f"{API}/orgs/acme/repos", status=404, json={"message": "Not Found"})

        with pytest.raises(GitHubAPIError, match="404"):
            client._get_all_pages(f"{API}/orgs/acme/repos")

    def test_error_on_a_later_page_raises_instead_of_returning_partial_data(self, client, http):
        page2 = f"{API}/organizations/1/repos?page=2"
        http.get(
            f"{API}/orgs/acme/repos",
            json=[{"id": 1}],
            headers={"Link": f'<{page2}>; rel="next"'},
        )
        http.get(page2, status=502)

        with pytest.raises(GitHubAPIError, match="502"):
            client._get_all_pages(f"{API}/orgs/acme/repos")


class TestSearchAllPages:
    def test_collects_items_across_pages(self, client, http, no_sleep):
        page2 = f"{API}/search/repositories?q=acme&per_page=100&page=2"
        http.get(
            f"{API}/search/repositories",
            json={"total_count": 2, "items": [{"id": 1}]},
            headers={"Link": f'<{page2}>; rel="next"'},
        )
        http.get(page2, json={"total_count": 2, "items": [{"id": 2}]})

        result = client._search_all_pages(
            f"{API}/search/repositories", params={"q": "acme", "per_page": 100}
        )

        assert result == [{"id": 1}, {"id": 2}]
        assert no_sleep == []

    def test_waits_between_pages_when_a_delay_is_set(self, client, http, no_sleep):
        page2 = f"{API}/search/code?q=acme&page=2"
        http.get(
            f"{API}/search/code",
            json={"items": [{"id": 1}]},
            headers={"Link": f'<{page2}>; rel="next"'},
        )
        http.get(page2, json={"items": [{"id": 2}]})

        client._search_all_pages(f"{API}/search/code", delay_seconds=10, params={"q": "acme"})

        assert no_sleep == [10]  # once between two pages, not after the last

    def test_missing_items_key_gives_an_empty_result(self, client, http):
        http.get(f"{API}/search/code", json={"total_count": 0})

        assert client._search_all_pages(f"{API}/search/code") == []

    def test_error_status_raises(self, client, http):
        http.get(f"{API}/search/code", status=422, json={"message": "Validation Failed"})

        with pytest.raises(GitHubAPIError, match="422"):
            client._search_all_pages(f"{API}/search/code")


class TestIsOrganizationRepo:
    @pytest.mark.parametrize(
        "repo, expected",
        [
            ({"owner": {"type": "Organization"}}, True),
            ({"owner": {"type": "User"}}, False),
            ({"repository": {"owner": {"type": "Organization"}}}, True),
            ({"repository": {"owner": {"type": "User"}}}, False),
            ({"repository": {}}, False),
            ({}, False),
            ({"owner": None}, False),
        ],
    )
    def test_reads_the_owner_type(self, repo, expected):
        assert GitHubClient.is_organization_repo(repo) is expected


class TestPublicMethods:
    def test_get_org_repos(self, client, http):
        http.get(f"{API}/orgs/acme/repos", json=[{"html_url": "https://github.com/acme/app"}])

        assert client.get_org_repos("acme") == [{"html_url": "https://github.com/acme/app"}]

    def test_get_org_members_returns_logins(self, client, http):
        http.get(f"{API}/orgs/acme/members", json=[{"login": "alice"}, {"login": "bob"}])

        assert client.get_org_members("acme") == ["alice", "bob"]

    def test_get_user_repos(self, client, http):
        http.get(f"{API}/users/alice/repos", json=[{"id": 1}])

        assert client.get_user_repos("alice") == [{"id": 1}]

    def test_get_org_members_repos_fetches_each_member(self, client, http):
        http.get(f"{API}/orgs/acme/members", json=[{"login": "alice"}, {"login": "bob"}])
        http.get(f"{API}/users/alice/repos", json=[{"id": 1}])
        http.get(f"{API}/users/bob/repos", json=[{"id": 2}, {"id": 3}])

        assert client.get_org_members_repos("acme") == [{"id": 1}, {"id": 2}, {"id": 3}]

    @pytest.mark.parametrize(
        "method, path",
        [
            ("search_code", "/search/code"),
            ("search_commits", "/search/commits"),
            ("search_issues", "/search/issues"),
            ("search_repositories", "/search/repositories"),
        ],
    )
    def test_search_methods_send_the_query(self, client, http, no_sleep, method, path):
        http.get(f"{API}{path}", json={"items": [{"id": 1}]})

        result = getattr(client, method)("org:acme password")

        assert result == [{"id": 1}]
        request = http.calls[0].request
        assert request.url.startswith(f"{API}{path}?")
        assert request.params == {"q": "org:acme password", "per_page": "100"}

    def test_search_users_returns_the_repos_of_every_matched_user(self, client, http):
        http.get(f"{API}/search/users", json={"items": [{"login": "alice"}, {"login": "bob"}]})
        http.get(f"{API}/users/alice/repos", json=[{"id": 1}])
        http.get(f"{API}/users/bob/repos", json=[{"id": 2}])

        assert client.search_users("acme") == [{"id": 1}, {"id": 2}]
