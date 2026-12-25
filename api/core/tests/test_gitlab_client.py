"""The GitLab client: how a group value is read, which API calls are made, how
paging and rate limits are handled, and which project URLs are trusted.

The HTTP client is a fake, so nothing here touches the network.
"""
import json
from urllib.parse import parse_qs, urlsplit

import pytest

from core.clients.gitlab_client import (
    GITLAB_COM,
    GitLabAuthError,
    GitLabClient,
    GitLabError,
    GitLabNotFoundError,
    format_group_target,
    format_project_search,
    parse_group_target,
    parse_project_search,
)
from core.clients.safe_http import FetchError, SafeResponse, UnsafeUrlError

SELF_HOSTED = "gitlab.example.com"
TOKEN = "glpat-exampletoken0123456789"


def answer(data, status=200, headers=None):
    body = data if isinstance(data, bytes) else json.dumps(data).encode()
    return SafeResponse(url="", status=status, headers=headers or {}, body=body)


def project(project_id, path="acme/app", host=GITLAB_COM):
    return {"id": project_id, "web_url": f"https://{host}/{path}"}


class FakeHttp:
    """Stands in for SafeHttpClient. Answers are given in order."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.calls = []

    def get(self, url, max_bytes, host_allowed=None, headers=None):
        self.calls.append(
            {"url": url, "max_bytes": max_bytes, "host_allowed": host_allowed, "headers": headers}
        )
        result = self.answers.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    @property
    def urls(self):
        return [call["url"] for call in self.calls]

    def query(self, index):
        return parse_qs(urlsplit(self.urls[index]).query)


@pytest.fixture
def no_sleep(monkeypatch):
    waits = []
    monkeypatch.setattr("core.clients.gitlab_client.time.sleep", waits.append)
    return waits


class TestParseGroupTarget:
    @pytest.mark.parametrize(
        "value, expected",
        [
            ("acme", (GITLAB_COM, "acme")),
            ("  acme/platform  ", (GITLAB_COM, "acme/platform")),
            ("/acme/platform/", (GITLAB_COM, "acme/platform")),
            ("groups/acme/platform", (GITLAB_COM, "acme/platform")),
            ("acme/platform/-/shared", (GITLAB_COM, "acme/platform")),
            ("https://gitlab.com/acme", (GITLAB_COM, "acme")),
            ("https://gitlab.com/groups/acme/-/group_members", (GITLAB_COM, "acme")),
            ("https://GitLab.Example.com/acme/platform", (SELF_HOSTED, "acme/platform")),
            ("https://gitlab.example.com:443/acme", (SELF_HOSTED, "acme")),
            ("HTTPS://gitlab.example.com/a_b/c.d-e", (SELF_HOSTED, "a_b/c.d-e")),
        ],
    )
    def test_accepted_forms(self, value, expected):
        assert parse_group_target(value) == expected

    @pytest.mark.parametrize(
        "value",
        [
            "",
            None,
            "   ",
            "/",
            "acme//platform",
            "acme/../other",
            "-acme",
            ".acme",
            "acme platform",
            "acme?x=1",
            "acme#frag",
            "acme/%2e%2e",
            "acme\nplatform",
            "a" * 256,
            "http://gitlab.example.com/acme",
            "file://gitlab.example.com/acme",
            "ssh://git@gitlab.example.com/acme",
            "https://user:pass@gitlab.example.com/acme",
            "https://token@gitlab.example.com/acme",
            "https://gitlab.example.com:8443/acme",
            "https://gitlab.example.com:notaport/acme",
            "https://gitlab.example.com/acme?x=1",
            "https://gitlab.example.com/acme#frag",
            "https://gitlab.example.com",
            "https://gitlab.example.com/",
            "https:///acme",
            "https://localhost/acme",
            "https://127.0.0.1/acme",
            "https://169.254.169.254/acme",
            "https://[::1]/acme",
        ],
    )
    def test_refused_forms(self, value):
        with pytest.raises(ValueError):
            parse_group_target(value)

    @pytest.mark.parametrize(
        "host, path, stored",
        [
            (GITLAB_COM, "acme/platform", "acme/platform"),
            (SELF_HOSTED, "acme/platform", "https://gitlab.example.com/acme/platform"),
        ],
    )
    def test_stored_form_reads_back_the_same(self, host, path, stored):
        assert format_group_target(host, path) == stored
        assert parse_group_target(stored) == (host, path)


class TestToken:
    def test_token_is_sent_to_gitlab_com(self):
        http = FakeHttp(answer([]))

        GitLabClient(token=TOKEN, http_client=http).get_group_projects("acme", limit=10)

        assert http.calls[0]["headers"]["PRIVATE-TOKEN"] == TOKEN

    def test_host_is_compared_after_normalising(self):
        client = GitLabClient(host="GitLab.com.", token=TOKEN, http_client=FakeHttp())

        assert client.host == GITLAB_COM
        assert client.token == TOKEN

    @pytest.mark.parametrize(
        "host", [SELF_HOSTED, "gitlab.com.example.com", "notgitlab.com", "evil-gitlab.com"]
    )
    def test_token_is_never_kept_for_another_host(self, host):
        http = FakeHttp(answer([]))
        client = GitLabClient(host=host, token=TOKEN, http_client=http)

        client.get_public_projects(limit=10)

        assert client.token is None
        assert "PRIVATE-TOKEN" not in http.calls[0]["headers"]
        assert TOKEN not in str(http.calls)

    def test_no_token_means_no_token_header(self):
        http = FakeHttp(answer([]))

        GitLabClient(http_client=http).get_group_projects("acme", limit=10)

        assert http.calls[0]["headers"] == {
            "Accept": "application/json",
            "User-Agent": "GitAlerts/1.0",
        }

    def test_default_http_client_is_the_safe_one(self):
        from core.clients.safe_http import SafeHttpClient

        assert isinstance(GitLabClient().http, SafeHttpClient)


class TestRequest:
    def test_request_stays_on_the_api_of_the_host(self):
        http = FakeHttp(answer([]))

        GitLabClient(host=SELF_HOSTED, http_client=http).get_public_projects(limit=10)

        call = http.calls[0]
        assert call["url"].startswith("https://gitlab.example.com/api/v4/projects?")
        assert call["max_bytes"] == GitLabClient.max_response_bytes
        assert call["host_allowed"](SELF_HOSTED) is True
        assert call["host_allowed"]("gitlab.com") is False
        assert call["host_allowed"]("evil.example.com") is False

    @pytest.mark.parametrize("error", [FetchError("timed out"), UnsafeUrlError("private address")])
    def test_fetch_failure_becomes_a_gitlab_error(self, error):
        http = FakeHttp(error)

        with pytest.raises(GitLabError, match="could not reach the GitLab API on gitlab.com"):
            GitLabClient(http_client=http).get_group_projects("acme", limit=10)

    def test_rejected_token_is_an_auth_error(self):
        http = FakeHttp(answer({"message": "401 Unauthorized"}, status=401))

        with pytest.raises(GitLabAuthError):
            GitLabClient(token=TOKEN, http_client=http).get_group_projects("acme", limit=10)

    def test_401_without_a_token_is_not_an_auth_error(self):
        http = FakeHttp(answer({"message": "401 Unauthorized"}, status=401))

        with pytest.raises(GitLabError, match="does not allow anonymous API access") as raised:
            GitLabClient(host=SELF_HOSTED, http_client=http).get_public_projects(limit=10)

        assert not isinstance(raised.value, GitLabAuthError)

    def test_missing_group_is_not_found(self):
        http = FakeHttp(answer({"message": "404 Group Not Found"}, status=404))

        with pytest.raises(GitLabNotFoundError, match="not found on gitlab.com, or not public"):
            GitLabClient(http_client=http).get_group_projects("acme", limit=10)

    @pytest.mark.parametrize("status", [301, 403, 500, 503])
    def test_other_statuses_are_errors(self, status):
        http = FakeHttp(answer(b"", status=status))

        with pytest.raises(GitLabError, match=f"answered with status {status}"):
            GitLabClient(http_client=http).get_group_projects("acme", limit=10)

    def test_a_host_that_is_not_gitlab(self):
        http = FakeHttp(answer(b"<html>Welcome</html>"))

        with pytest.raises(GitLabError, match="did not answer like a GitLab API"):
            GitLabClient(host=SELF_HOSTED, http_client=http).get_public_projects(limit=10)

    def test_json_that_is_not_a_list(self):
        http = FakeHttp(answer({"projects": []}))

        with pytest.raises(GitLabError, match="unexpected answer"):
            GitLabClient(http_client=http).get_group_projects("acme", limit=10)

    def test_list_items_that_are_not_objects_are_dropped(self):
        http = FakeHttp(answer([project(1), "x", None, 7, [project(2)]]))

        projects = GitLabClient(http_client=http).get_group_projects("acme", limit=10)

        assert projects == [project(1)]


class TestRateLimit:
    def test_waits_for_retry_after_then_retries(self, no_sleep):
        http = FakeHttp(
            answer(b"", status=429, headers={"retry-after": "7"}),
            answer([project(1)]),
        )

        projects = GitLabClient(http_client=http).get_group_projects("acme", limit=10)

        assert projects == [project(1)]
        assert no_sleep == [7]
        assert len(http.calls) == 2

    @pytest.mark.parametrize(
        "header, waited",
        [("100000", 60), ("0", 1), ("-5", 1), ("soon", 30), (None, 30)],
    )
    def test_wait_is_bounded(self, no_sleep, header, waited):
        headers = {} if header is None else {"retry-after": header}
        http = FakeHttp(answer(b"", status=429, headers=headers), answer([]))

        GitLabClient(http_client=http).get_group_projects("acme", limit=10)

        assert no_sleep == [waited]

    def test_gives_up_after_the_retry_limit(self, no_sleep):
        limited = answer(b"", status=429, headers={"retry-after": "1"})
        http = FakeHttp(*[limited] * 4)

        with pytest.raises(GitLabError, match="rate limiting requests"):
            GitLabClient(http_client=http).get_group_projects("acme", limit=10)

        assert len(http.calls) == 1 + GitLabClient.max_retries
        assert no_sleep == [1] * GitLabClient.max_retries


class TestGroupProjects:
    def test_asks_for_public_projects_of_the_group_and_its_subgroups(self):
        http = FakeHttp(answer([project(1)]))

        GitLabClient(http_client=http).get_group_projects("acme/platform", limit=10)

        assert "/api/v4/groups/acme%2Fplatform/projects?" in http.urls[0]
        assert http.query(0) == {
            "include_subgroups": ["true"],
            "with_shared": ["false"],
            "visibility": ["public"],
            "simple": ["true"],
            "order_by": ["id"],
            "sort": ["asc"],
            "per_page": ["100"],
            "page": ["1"],
        }

    def test_reads_pages_until_a_short_one(self):
        http = FakeHttp(
            answer([project(1), project(2)]),
            answer([project(3), project(4)]),
            answer([project(5)]),
        )
        client = GitLabClient(http_client=http)
        client.per_page = 2

        projects = client.get_group_projects("acme", limit=100)

        assert [p["id"] for p in projects] == [1, 2, 3, 4, 5]
        assert [http.query(i)["page"] for i in range(3)] == [["1"], ["2"], ["3"]]

    def test_stops_at_the_limit(self):
        http = FakeHttp(
            answer([project(1), project(2)]),
            answer([project(3), project(4)]),
            answer([project(5), project(6)]),
        )
        client = GitLabClient(http_client=http)
        client.per_page = 2

        projects = client.get_group_projects("acme", limit=3)

        assert [p["id"] for p in projects] == [1, 2, 3]
        assert len(http.calls) == 2

    @pytest.mark.parametrize("path", ["", None, "../admin", "acme/../x", "acme?x=1", "a b"])
    def test_bad_group_path_makes_no_request(self, path):
        http = FakeHttp()

        with pytest.raises(GitLabError, match="not a valid group path"):
            GitLabClient(http_client=http).get_group_projects(path, limit=10)

        assert http.calls == []


class TestParseProjectSearch:
    @pytest.mark.parametrize(
        "value, expected, stored",
        [
            ("deploy", ("search", "deploy"), "deploy"),
            ("  deploy   scripts ", ("search", "deploy scripts"), "deploy scripts"),
            ("topic:ansible", ("topic", "ansible"), "topic:ansible"),
            ("Topic:  CI CD ", ("topic", "CI CD"), "topic:CI CD"),
            ("a" * 100, ("search", "a" * 100), "a" * 100),
        ],
    )
    def test_accepted_forms(self, value, expected, stored):
        assert parse_project_search(value) == expected
        assert format_project_search(*expected) == stored
        assert parse_project_search(stored) == expected

    @pytest.mark.parametrize(
        "value", ["", None, "  ", "ab", "topic:", "topic: ab", "a" * 101, "dep\x00loy", "dep\x1bloy"]
    )
    def test_refused_forms(self, value):
        with pytest.raises(ValueError):
            parse_project_search(value)


class TestSearchProjects:
    def test_searches_public_projects_newest_first(self):
        http = FakeHttp(answer([project(9)]))

        projects = GitLabClient(http_client=http).search_projects("deploy scripts", limit=10)

        assert projects == [project(9)]
        assert "/api/v4/projects?" in http.urls[0]
        assert http.query(0) == {
            "search": ["deploy scripts"],
            "visibility": ["public"],
            "simple": ["true"],
            "order_by": ["id"],
            "sort": ["desc"],
            "per_page": ["100"],
            "page": ["1"],
        }

    def test_topic_form_lists_by_topic(self):
        http = FakeHttp(answer([]))

        GitLabClient(http_client=http).search_projects("topic:ansible", limit=10)

        assert http.query(0)["topic"] == ["ansible"]
        assert "search" not in http.query(0)

    def test_term_cannot_add_api_parameters(self):
        http = FakeHttp(answer([]))

        GitLabClient(http_client=http).search_projects("x&visibility=private#y", limit=10)

        assert http.query(0)["search"] == ["x&visibility=private#y"]
        assert http.query(0)["visibility"] == ["public"]

    def test_reads_pages_up_to_the_limit(self):
        http = FakeHttp(
            answer([project(9), project(8)]),
            answer([project(7), project(6)]),
            answer([project(5), project(4)]),
        )
        client = GitLabClient(http_client=http)
        client.per_page = 2

        projects = client.search_projects("deploy", limit=3)

        assert [p["id"] for p in projects] == [9, 8, 7]
        assert len(http.calls) == 2

    @pytest.mark.parametrize("query", ["", "ab", "topic:", None])
    def test_bad_query_makes_no_request(self, query):
        http = FakeHttp()

        with pytest.raises(GitLabError, match="not a valid search term"):
            GitLabClient(http_client=http).search_projects(query, limit=10)

        assert http.calls == []


class TestPublicProjects:
    def test_first_page_has_no_cursor(self):
        http = FakeHttp(answer([project(1)]))

        GitLabClient(host=SELF_HOSTED, http_client=http).get_public_projects(limit=10)

        assert http.query(0) == {
            "visibility": ["public"],
            "simple": ["true"],
            "order_by": ["id"],
            "sort": ["asc"],
            "pagination": ["keyset"],
            "per_page": ["100"],
        }

    def test_next_page_starts_after_the_last_id(self):
        http = FakeHttp(
            answer([project(3), project(9)]),
            answer([project(12), project(40)]),
            answer([project(41)]),
        )
        client = GitLabClient(host=SELF_HOSTED, http_client=http)
        client.per_page = 2

        projects = client.get_public_projects(limit=100)

        assert [p["id"] for p in projects] == [3, 9, 12, 40, 41]
        assert "id_after" not in http.query(0)
        assert http.query(1)["id_after"] == ["9"]
        assert http.query(2)["id_after"] == ["40"]

    def test_stops_at_the_limit(self):
        http = FakeHttp(answer([project(1), project(2)]), answer([project(3), project(4)]))
        client = GitLabClient(host=SELF_HOSTED, http_client=http)
        client.per_page = 2

        projects = client.get_public_projects(limit=3)

        assert [p["id"] for p in projects] == [1, 2, 3]
        assert len(http.calls) == 2

    @pytest.mark.parametrize(
        "second_page",
        [
            [project(5), project(9)],
            [project(1), project(2)],
        ],
    )
    def test_a_host_that_never_moves_forward_cannot_loop_forever(self, second_page):
        http = FakeHttp(answer([project(3), project(9)]), answer(second_page))
        client = GitLabClient(host=SELF_HOSTED, http_client=http)
        client.per_page = 2

        projects = client.get_public_projects(limit=1000)

        assert len(projects) == 4
        assert len(http.calls) == 2

    @pytest.mark.parametrize("bad_id", [None, "9", 9.5, "9&visibility=private"])
    def test_an_id_that_is_not_a_number_ends_the_listing(self, bad_id):
        http = FakeHttp(answer([project(3), {"id": bad_id, "web_url": "https://x/y/z"}]))
        client = GitLabClient(host=SELF_HOSTED, http_client=http)
        client.per_page = 2

        client.get_public_projects(limit=1000)

        assert len(http.calls) == 1


class TestRepositoryUrl:
    @pytest.mark.parametrize(
        "web_url, expected",
        [
            ("https://gitlab.example.com/acme/app", "https://gitlab.example.com/acme/app"),
            ("https://gitlab.example.com/acme/sub/app/", "https://gitlab.example.com/acme/sub/app"),
            ("https://GITLAB.example.com/acme/app", "https://gitlab.example.com/acme/app"),
            ("https://gitlab.example.com:443/acme/app", "https://gitlab.example.com/acme/app"),
            ("https://gitlab.example.com/a_b/c.d-e", "https://gitlab.example.com/a_b/c.d-e"),
        ],
    )
    def test_plain_project_url_on_the_same_host(self, web_url, expected):
        client = GitLabClient(host=SELF_HOSTED, http_client=FakeHttp())

        assert client.repository_url({"web_url": web_url}) == expected

    @pytest.mark.parametrize(
        "web_url",
        [
            None,
            42,
            "",
            "acme/app",
            "file:///etc/passwd",
            "file://gitlab.example.com/acme/app",
            "http://gitlab.example.com/acme/app",
            "ssh://git@gitlab.example.com/acme/app",
            "git@gitlab.example.com:acme/app.git",
            "ext::sh -c id",
            "https://gitlab.com/acme/app",
            "https://evil.example.com/acme/app",
            "https://gitlab.example.com.evil.test/acme/app",
            "https://169.254.169.254/acme/app",
            "https://user:pass@gitlab.example.com/acme/app",
            "https://gitlab.example.com@evil.test/acme/app",
            "https://gitlab.example.com:8443/acme/app",
            "https://gitlab.example.com:port/acme/app",
            "https://gitlab.example.com/acme/app?x=1",
            "https://gitlab.example.com/acme/app#frag",
            "https://gitlab.example.com/acme",
            "https://gitlab.example.com/",
            "https://gitlab.example.com/acme/../../etc",
            "https://gitlab.example.com/acme/-app",
            "https://gitlab.example.com/acme/--upload-pack=id",
            "https://gitlab.example.com/acme/app name",
            "https://gitlab.example.com/acme/" + "a" * 260,
        ],
    )
    def test_anything_else_is_refused(self, web_url):
        client = GitLabClient(host=SELF_HOSTED, http_client=FakeHttp())

        assert client.repository_url({"web_url": web_url}) is None

    @pytest.mark.parametrize("value", [None, "https://gitlab.example.com/acme/app", [], {}])
    def test_a_project_without_a_url_is_refused(self, value):
        client = GitLabClient(host=SELF_HOSTED, http_client=FakeHttp())

        assert client.repository_url(value) is None
