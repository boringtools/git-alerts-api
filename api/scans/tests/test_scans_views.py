"""Scan endpoints: what a user can create, see and delete, and proof that one
user can never reach another user's scans."""
from unittest import mock

import pytest

from findings.models import Finding
from integrations.models import UserIntegration
from scans.models import Scan

pytestmark = pytest.mark.django_db


@pytest.fixture
def queue():
    """Capture the Celery dispatch so no broker is needed."""
    with mock.patch("scans.views.run_scan_task.delay") as delay:
        yield delay


class TestCreate:
    def test_creates_a_queued_scan_and_dispatches_the_task(
        self, auth_client, user, connected_github_integration, queue
    ):
        response = auth_client.post(
            "/scans/", {"type": "org_repos", "value": "acme"}, format="json"
        )

        assert response.status_code == 201
        scan = Scan.objects.get()
        assert scan.user == user
        assert scan.status == Scan.ScanStatus.QUEUED
        assert response.json()["id"] == scan.id
        assert response.json()["user"] == "alice"
        queue.assert_called_once_with(scan.id)

    def test_server_controlled_fields_cannot_be_set_by_the_client(
        self, auth_client, user, other_user, connected_github_integration, queue
    ):
        response = auth_client.post(
            "/scans/",
            {
                "type": "org_repos",
                "value": "acme",
                "user": other_user.id,
                "status": "completed",
                "total_findings": 99,
                "total_repositories": 99,
                "scanned_repositories": 99,
                "completed_at": "2020-01-01T00:00:00Z",
            },
            format="json",
        )

        assert response.status_code == 201
        scan = Scan.objects.get()
        assert scan.user == user
        assert scan.status == Scan.ScanStatus.QUEUED
        assert scan.total_findings == 0
        assert scan.total_repositories == 0
        assert scan.scanned_repositories == 0
        assert scan.completed_at is None

    def test_needs_a_github_integration(self, auth_client, queue):
        response = auth_client.post(
            "/scans/", {"type": "org_repos", "value": "acme"}, format="json"
        )

        assert response.status_code == 400
        assert "GitHub integration is not connected" in str(response.json())
        assert Scan.objects.count() == 0
        queue.assert_not_called()

    @pytest.mark.parametrize(
        "status",
        [
            UserIntegration.Status.DISCONNECTED,
            UserIntegration.Status.PENDING,
            UserIntegration.Status.FAILED,
        ],
    )
    def test_needs_the_integration_to_be_connected(
        self, auth_client, user, make_integration, queue, status
    ):
        make_integration(user, status=status)

        response = auth_client.post(
            "/scans/", {"type": "org_repos", "value": "acme"}, format="json"
        )

        assert response.status_code == 400
        queue.assert_not_called()

    def test_another_users_integration_does_not_count(
        self, auth_client, other_user, make_integration, queue
    ):
        make_integration(other_user)

        response = auth_client.post(
            "/scans/", {"type": "org_repos", "value": "acme"}, format="json"
        )

        assert response.status_code == 400

    def test_a_slack_integration_does_not_count(self, auth_client, user, make_integration, queue):
        make_integration(user, provider=UserIntegration.Provider.SLACK)

        response = auth_client.post(
            "/scans/", {"type": "org_repos", "value": "acme"}, format="json"
        )

        assert response.status_code == 400

    @pytest.mark.parametrize("active", [Scan.ScanStatus.QUEUED, Scan.ScanStatus.INPROGRESS])
    def test_duplicate_of_an_active_scan_is_rejected(
        self, auth_client, user, make_scan, connected_github_integration, queue, active
    ):
        make_scan(user, type="org_repos", value="acme", status=active)

        response = auth_client.post(
            "/scans/", {"type": "org_repos", "value": "acme"}, format="json"
        )

        assert response.status_code == 400
        assert "already queued or in progress" in str(response.json())
        queue.assert_not_called()

    @pytest.mark.parametrize("finished", [Scan.ScanStatus.COMPLETED, Scan.ScanStatus.FAILED])
    def test_same_target_can_be_scanned_again_once_finished(
        self, auth_client, user, make_scan, connected_github_integration, queue, finished
    ):
        make_scan(user, type="org_repos", value="acme", status=finished)

        response = auth_client.post(
            "/scans/", {"type": "org_repos", "value": "acme"}, format="json"
        )

        assert response.status_code == 201

    def test_another_users_active_scan_does_not_block(
        self, auth_client, other_user, make_scan, connected_github_integration, queue
    ):
        make_scan(other_user, type="org_repos", value="acme")

        response = auth_client.post(
            "/scans/", {"type": "org_repos", "value": "acme"}, format="json"
        )

        assert response.status_code == 201

    @pytest.mark.parametrize(
        "payload",
        [
            {"type": "search_gists", "value": "acme"},
            {"type": "org_repos"},
            {"type": "org_repos", "value": ""},
            {"type": "org_repos", "value": "a" * 256},
        ],
    )
    def test_invalid_input_is_rejected(
        self, auth_client, connected_github_integration, queue, payload
    ):
        response = auth_client.post("/scans/", payload, format="json")

        assert response.status_code == 400
        queue.assert_not_called()

    @pytest.mark.parametrize("scan_type", [choice for choice, _ in Scan.ScanTypes.choices])
    def test_every_scan_type_is_accepted(
        self, auth_client, user, connected_github_integration, make_integration, queue, scan_type
    ):
        from django.utils import timezone

        from assets.models import Asset

        # A website, domain or GitLab instance scan takes a hostname, the rest
        # take free text. An exposure scan also needs the domain's saved hosts.
        takes_hostname = scan_type.startswith(("js_", "domain_")) or scan_type == "gitlab_instance"
        Asset.objects.create(
            user=user, domain="acme.example.com", host="acme.example.com",
            last_seen=timezone.now(),
        )
        value = "acme.example.com" if takes_hostname else "acme"
        # A Postman scan needs the Postman integration, and a workspace scan
        # takes a workspace id.
        make_integration(user, provider="postman", token="PMAK-example-key-0123456789")
        if scan_type == "postman_workspace":
            value = "11111111-1111-4111-8111-111111111111"
        response = auth_client.post(
            "/scans/", {"type": scan_type, "value": value}, format="json"
        )

        assert response.status_code == 201


class TestList:
    def test_lists_only_the_callers_scans(self, auth_client, user, other_user, make_scan):
        mine = make_scan(user, value="mine")
        make_scan(other_user, value="theirs")

        response = auth_client.get("/scans/")

        assert response.status_code == 200
        assert [row["id"] for row in response.json()["results"]] == [mine.id]
        assert response.json()["count"] == 1

    def test_newest_scan_comes_first(self, auth_client, user, make_scan):
        first = make_scan(user, value="first")
        second = make_scan(user, value="second")

        ids = [row["id"] for row in auth_client.get("/scans/").json()["results"]]

        assert ids == [second.id, first.id]

    def test_response_is_paginated(self, auth_client, scan):
        body = auth_client.get("/scans/").json()

        assert set(body) == {"count", "next", "previous", "results"}
        assert body["count"] == 1
        assert body["next"] is None
        assert body["previous"] is None

    def test_pages_hold_25_scans_by_default(self, auth_client, user, make_scan):
        for index in range(30):
            make_scan(user, value=f"org-{index}")

        first = auth_client.get("/scans/").json()
        second = auth_client.get("/scans/?page=2").json()

        assert first["count"] == 30
        assert len(first["results"]) == 25
        assert first["next"].endswith("/scans/?page=2")
        assert len(second["results"]) == 5
        assert second["next"] is None
        seen = [row["id"] for row in first["results"] + second["results"]]
        assert len(set(seen)) == 30  # no scan is repeated or lost between pages

    def test_page_size_can_be_chosen_up_to_the_maximum(self, auth_client, user, make_scan):
        for index in range(105):
            make_scan(user, value=f"org-{index}")

        assert len(auth_client.get("/scans/?page_size=5").json()["results"]) == 5
        assert len(auth_client.get("/scans/?page_size=1000").json()["results"]) == 100

    def test_filters_are_kept_in_the_next_link(self, auth_client, user, make_scan):
        for index in range(30):
            make_scan(user, value=f"org-{index}", status=Scan.ScanStatus.COMPLETED)

        body = auth_client.get("/scans/?status=completed").json()

        assert "status=completed" in body["next"]
        assert "page=2" in body["next"]

    def test_a_page_past_the_end_is_404(self, auth_client, scan):
        assert auth_client.get("/scans/?page=2").status_code == 404

    def test_count_never_includes_another_users_scans(
        self, auth_client, user, other_user, make_scan
    ):
        make_scan(user)
        for index in range(3):
            make_scan(other_user, value=f"theirs-{index}")

        assert auth_client.get("/scans/").json()["count"] == 1

    @pytest.mark.parametrize(
        "query, expected",
        [
            ("status=completed", {"done"}),
            ("type=search_code", {"code"}),
            ("value=done", {"done"}),
            ("status=completed&type=search_code", set()),
        ],
    )
    def test_filters(self, auth_client, user, make_scan, query, expected):
        make_scan(user, value="done", status=Scan.ScanStatus.COMPLETED)
        make_scan(user, value="code", type=Scan.ScanTypes.SEARCH_CODE)

        rows = auth_client.get(f"/scans/?{query}").json()["results"]

        assert {row["value"] for row in rows} == expected

    def test_search(self, auth_client, user, make_scan):
        make_scan(user, value="acme")
        make_scan(user, value="globex")

        rows = auth_client.get("/scans/?search=glob").json()["results"]

        assert [row["value"] for row in rows] == ["globex"]

    def test_search_also_matches_the_scan_type(self, auth_client, user, make_scan):
        make_scan(user, value="acme", type=Scan.ScanTypes.ORG_REPOS)
        make_scan(user, value="globex", type=Scan.ScanTypes.SEARCH_CODE)

        rows = auth_client.get("/scans/?search=search_code").json()["results"]

        assert [row["value"] for row in rows] == ["globex"]

    def test_ordering(self, auth_client, user, make_scan):
        make_scan(user, value="b", status=Scan.ScanStatus.QUEUED)
        make_scan(user, value="a", status=Scan.ScanStatus.COMPLETED)
        make_scan(user, value="c", status=Scan.ScanStatus.FAILED)

        ascending = auth_client.get("/scans/?ordering=status").json()["results"]
        descending = auth_client.get("/scans/?ordering=-status").json()["results"]

        assert [row["status"] for row in ascending] == ["completed", "failed", "queued"]
        assert [row["status"] for row in descending] == ["queued", "failed", "completed"]

    def test_ordering_by_a_field_that_is_not_allowed_is_ignored(
        self, auth_client, user, make_scan
    ):
        first = make_scan(user, value="first")
        second = make_scan(user, value="second")

        rows = auth_client.get("/scans/?ordering=user__password").json()["results"]

        assert [row["id"] for row in rows] == [second.id, first.id]  # default order


class TestDetail:
    def test_owner_can_read_a_scan(self, auth_client, scan):
        response = auth_client.get(f"/scans/{scan.id}/")

        assert response.status_code == 200
        assert response.json()["id"] == scan.id
        assert response.json()["value"] == "acme"

    def test_owner_can_delete_a_scan_and_its_findings(self, auth_client, scan, finding):
        response = auth_client.delete(f"/scans/{scan.id}/")

        assert response.status_code == 204
        assert not Scan.objects.filter(id=scan.id).exists()
        assert not Finding.objects.filter(id=finding.id).exists()

    @pytest.mark.parametrize("method", ["put", "patch"])
    def test_a_scan_cannot_be_edited(self, auth_client, scan, method):
        response = getattr(auth_client, method)(
            f"/scans/{scan.id}/", {"status": "completed"}, format="json"
        )

        assert response.status_code == 405
        scan.refresh_from_db()
        assert scan.status == Scan.ScanStatus.QUEUED

    def test_unknown_scan_is_404(self, auth_client):
        assert auth_client.get("/scans/999999/").status_code == 404


class TestScanFindings:
    def test_lists_the_findings_of_that_scan_only(self, auth_client, user, make_scan, make_finding):
        first = make_scan(user, value="first")
        second = make_scan(user, value="second")
        wanted = make_finding(first)
        make_finding(second)

        response = auth_client.get(f"/scans/{first.id}/findings/")

        assert response.status_code == 200
        assert [row["id"] for row in response.json()["results"]] == [wanted.id]

    def test_findings_of_a_scan_are_paginated(self, auth_client, scan, make_finding):
        for index in range(30):
            make_finding(scan, value=f"secret-{index}")

        first = auth_client.get(f"/scans/{scan.id}/findings/").json()
        second = auth_client.get(f"/scans/{scan.id}/findings/?page=2").json()

        assert first["count"] == 30
        assert len(first["results"]) == 25
        assert len(second["results"]) == 5

    def test_scan_without_findings_gives_an_empty_list(self, auth_client, scan):
        assert auth_client.get(f"/scans/{scan.id}/findings/").json()["results"] == []


class TestTenantIsolation:
    """`other_client` is signed in as a different user than the scan owner."""

    def test_cannot_read_another_users_scan(self, other_client, scan):
        assert other_client.get(f"/scans/{scan.id}/").status_code == 404

    def test_cannot_delete_another_users_scan(self, other_client, scan):
        assert other_client.delete(f"/scans/{scan.id}/").status_code == 404
        assert Scan.objects.filter(id=scan.id).exists()

    def test_cannot_list_findings_of_another_users_scan(self, other_client, scan, finding):
        response = other_client.get(f"/scans/{scan.id}/findings/")

        assert response.status_code == 404
        assert finding.value not in response.content.decode()

    def test_filtering_cannot_reveal_another_users_scans(self, other_client, scan):
        assert other_client.get(f"/scans/?value={scan.value}").json()["results"] == []

    def test_search_cannot_reveal_another_users_scans(self, other_client, scan):
        assert other_client.get(f"/scans/?search={scan.value}").json()["results"] == []
