"""Postman client: parsing a target, and searching public workspaces.
HTTP is replaced by `responses`, no request leaves the machine."""
import json

import pytest
import requests
import responses

from core.clients.postman_client import (
    PostmanAuthError,
    PostmanClient,
    PostmanError,
    parse_search_term,
    parse_workspace_target,
    workspace_url,
)

SEARCH = "https://api.postman.com/search"
KEY = "PMAK-example-key-0123456789"
ID_1 = "11111111-1111-4111-8111-111111111111"
ID_2 = "22222222-2222-4222-8222-222222222222"
ID_3 = "33333333-3333-4333-8333-333333333333"


@pytest.fixture
def http():
    with responses.RequestsMock() as mock:
        yield mock


def page(ids, cursor=None):
    return {
        "meta": {"nextCursor": cursor, "total": len(ids)},
        "data": [{"id": item, "name": f"ws {item[:4]}"} for item in ids],
    }


class TestParseWorkspaceTarget:
    @pytest.mark.parametrize(
        "value",
        [
            ID_1,
            f"  {ID_1.upper()}  ",
            f"https://go.postman.co/workspace/{ID_1}",
            f"https://go.postman.co/workspace/{ID_1}/collection/123-abc?x=1",
            f"https://www.postman.com/acme/workspace/{ID_1}",
            f"https://acme.postman.co/workspace/Acme~{ID_1}/overview".replace("Acme~", ""),
        ],
    )
    def test_accepts_an_id_or_a_link_with_the_id(self, value):
        assert parse_workspace_target(value) == ID_1

    @pytest.mark.parametrize(
        "value",
        [
            "",
            None,
            "acme",
            "https://www.postman.com/acme/acme-public",
            f"http://go.postman.co/workspace/{ID_1}",
            f"https://evil.example.com/workspace/{ID_1}",
            f"https://go.postman.co.evil.example.com/workspace/{ID_1}",
            f"{ID_1} --token=x",
            f"--workspace-id={ID_1}",
            ID_1[:-1],
        ],
    )
    def test_rejects_anything_else(self, value):
        with pytest.raises(ValueError):
            parse_workspace_target(value)


class TestParseSearchTerm:
    def test_trims_and_joins_spaces(self):
        assert parse_search_term("  Acme   Pay ") == "Acme Pay"

    @pytest.mark.parametrize("value", ["", None, "a", "x" * 101, "acme\x00pay", "acme\npay"])
    def test_rejects_a_bad_term(self, value):
        with pytest.raises(ValueError):
            parse_search_term(value)


def test_workspace_url():
    assert workspace_url(ID_1) == f"https://go.postman.co/workspace/{ID_1}"


class TestSearch:
    def test_asks_for_public_workspaces_of_other_teams(self, http):
        http.post(SEARCH, json=page([ID_1]))

        result = PostmanClient(KEY).search_public_workspaces("acme", limit=10)

        assert result == [{"id": ID_1, "name": "ws 1111"}]
        request = http.calls[0].request
        assert request.headers["X-Api-Key"] == KEY
        assert json.loads(request.body) == {
            "elementType": "workspaces",
            "q": "acme",
            "ownership": "external",
            "filters": {"$and": [{"visibility": {"$eq": "public"}}]},
        }
        assert KEY not in request.url

    def test_follows_the_cursor_and_keeps_each_workspace_once(self, http):
        http.post(SEARCH, json=page([ID_1, ID_2], cursor="next-1"))
        http.post(SEARCH, json=page([ID_2, ID_3]))

        result = PostmanClient(KEY).search_public_workspaces("acme", limit=10)

        assert [item["id"] for item in result] == [ID_1, ID_2, ID_3]
        assert "cursor=next-1" in http.calls[1].request.url

    def test_stops_at_the_limit(self, http):
        http.post(SEARCH, json=page([ID_1, ID_2, ID_3], cursor="next-1"))

        result = PostmanClient(KEY).search_public_workspaces("acme", limit=2)

        assert [item["id"] for item in result] == [ID_1, ID_2]
        assert len(http.calls) == 1

    def test_stops_when_the_cursor_does_not_move(self, http):
        http.post(SEARCH, json=page([ID_1], cursor="same"))
        http.post(SEARCH, json=page([ID_2], cursor="same"))

        result = PostmanClient(KEY).search_public_workspaces("acme", limit=10)

        assert len(result) == 2
        assert len(http.calls) == 2

    def test_rows_without_a_plain_id_are_dropped(self, http):
        http.post(
            SEARCH,
            json={
                "data": [
                    {"id": "--token=x", "name": "bad"},
                    {"name": "no id"},
                    None,
                    {"id": ID_1.upper(), "name": None},
                ],
                "meta": "not a dict",
            },
        )

        result = PostmanClient(KEY).search_public_workspaces("acme", limit=10)

        assert result == [{"id": ID_1, "name": ""}]

    @pytest.mark.parametrize("body", [{"data": []}, {"data": "nope"}, {}])
    def test_no_rows_means_no_workspaces(self, http, body):
        http.post(SEARCH, json=body)

        assert PostmanClient(KEY).search_public_workspaces("acme", limit=10) == []

    @pytest.mark.parametrize("status", [401, 403])
    def test_refused_key_is_an_auth_error(self, http, status):
        http.post(SEARCH, status=status)

        with pytest.raises(PostmanAuthError):
            PostmanClient(KEY).search_public_workspaces("acme", limit=10)

    @pytest.mark.parametrize(
        "status, message", [(429, "rate limit"), (500, "500"), (302, "302")]
    )
    def test_other_statuses_are_errors_not_empty_results(self, http, status, message):
        http.post(SEARCH, status=status, headers={"Location": "https://evil.example.com/"})

        with pytest.raises(PostmanError, match=message):
            PostmanClient(KEY).search_public_workspaces("acme", limit=10)
        assert len(http.calls) == 1

    def test_body_that_is_not_json_is_an_error(self, http):
        http.post(SEARCH, body="<html>")

        with pytest.raises(PostmanError, match="not JSON"):
            PostmanClient(KEY).search_public_workspaces("acme", limit=10)

    def test_json_that_is_not_an_object_is_an_error(self, http):
        http.post(SEARCH, json=[1])

        with pytest.raises(PostmanError, match="unexpected"):
            PostmanClient(KEY).search_public_workspaces("acme", limit=10)

    def test_network_error_does_not_carry_the_key(self, http):
        http.post(SEARCH, body=requests.ConnectionError(f"no route for {KEY}"))

        with pytest.raises(PostmanError) as error:
            PostmanClient(KEY).search_public_workspaces("acme", limit=10)

        assert KEY not in str(error.value)
        assert error.value.__cause__ is None
