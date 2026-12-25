"""Asset API: listing, filtering, and that one user never sees another's hosts."""
import pytest
from django.utils import timezone

from assets.models import Asset

pytestmark = pytest.mark.django_db


@pytest.fixture
def make_asset(db):
    def _make(owner, host, **kwargs):
        kwargs.setdefault("domain", ".".join(host.split(".")[-2:]))
        kwargs.setdefault("last_seen", timezone.now())
        return Asset.objects.create(user=owner, host=host, **kwargs)

    return _make


class TestList:
    def test_lists_only_the_users_own_assets(self, auth_client, user, other_user, make_asset):
        make_asset(user, "app.example.com", state="live", http_status=200, title="App")
        make_asset(other_user, "secret.other.net", state="live")

        response = auth_client.get("/assets/")

        assert response.status_code == 200
        body = response.json()
        assert body["count"] == 1
        (row,) = body["results"]
        assert row["host"] == "app.example.com"
        assert row["domain"] == "example.com"
        assert row["state"] == "live"
        assert row["http_status"] == 200
        assert row["title"] == "App"
        assert "user" not in row

    def test_filter_by_state_and_domain(self, auth_client, user, make_asset):
        make_asset(user, "app.example.com", state="live")
        make_asset(user, "old.example.com", state="unresolved")
        make_asset(user, "app.example.org", state="live")

        response = auth_client.get("/assets/?state=live&domain=example.com")

        assert [row["host"] for row in response.json()["results"]] == ["app.example.com"]

    def test_filter_by_scan(self, auth_client, user, make_asset, make_scan):
        scan = make_scan(user, type="domain_hosts", value="example.com")
        make_asset(user, "app.example.com", scan=scan)
        make_asset(user, "app.example.org")

        response = auth_client.get(f"/assets/?scan={scan.id}")

        assert [row["host"] for row in response.json()["results"]] == ["app.example.com"]

    def test_search_matches_host_and_title(self, auth_client, user, make_asset):
        make_asset(user, "jenkins.example.com", title="Dashboard")
        make_asset(user, "ci.example.com", title="Jenkins login")
        make_asset(user, "www.example.com", title="Home")

        response = auth_client.get("/assets/?search=jenkins")

        assert {row["host"] for row in response.json()["results"]} == {
            "jenkins.example.com", "ci.example.com",
        }

    def test_search_matches_the_cname(self, auth_client, user, make_asset):
        make_asset(user, "shop.example.com", cname="gone-app.herokuapp.com")
        make_asset(user, "www.example.com", cname="example.cdn.net")

        response = auth_client.get("/assets/?search=herokuapp")

        (row,) = response.json()["results"]
        assert row["host"] == "shop.example.com"
        assert row["cname"] == "gone-app.herokuapp.com"

    def test_requires_login(self, anon_client):
        assert anon_client.get("/assets/").status_code == 401


class TestDetails:
    def test_get_and_delete_own_asset(self, auth_client, user, make_asset):
        asset = make_asset(user, "app.example.com")

        assert auth_client.get(f"/assets/{asset.id}/").json()["host"] == "app.example.com"
        assert auth_client.delete(f"/assets/{asset.id}/").status_code == 204
        assert Asset.objects.count() == 0

    def test_another_users_asset_is_not_found(self, other_client, user, make_asset):
        asset = make_asset(user, "app.example.com")

        assert other_client.get(f"/assets/{asset.id}/").status_code == 404
        assert other_client.delete(f"/assets/{asset.id}/").status_code == 404
        assert Asset.objects.count() == 1

    @pytest.mark.parametrize("method", ["post", "put", "patch"])
    def test_assets_cannot_be_written_over_the_api(self, auth_client, user, make_asset, method):
        asset = make_asset(user, "app.example.com", state="unresolved")

        list_response = auth_client.post("/assets/", {"host": "x.example.com"}, format="json")
        detail_response = getattr(auth_client, method)(
            f"/assets/{asset.id}/", {"state": "live"}, format="json"
        )

        assert list_response.status_code == 405
        assert detail_response.status_code == 405
        asset.refresh_from_db()
        assert asset.state == "unresolved"


def test_same_host_is_stored_once_per_user(user, other_user, make_asset):
    from django.db import IntegrityError, transaction

    make_asset(user, "app.example.com")
    make_asset(other_user, "app.example.com")

    with pytest.raises(IntegrityError), transaction.atomic():
        make_asset(user, "app.example.com")


class TestDomains:
    def test_one_row_per_domain_with_counts_per_state(self, auth_client, user, make_asset):
        make_asset(user, "example.com", state="live")
        make_asset(user, "app.example.com", state="live")
        make_asset(user, "old.example.com", state="unresolved")
        make_asset(user, "db.example.com", state="unreachable")
        make_asset(user, "vpn.example.com", state="internal")
        make_asset(user, "x.example.com")
        make_asset(user, "app.example.org", state="unresolved")

        response = auth_client.get("/assets/domains/")

        assert response.status_code == 200
        body = response.json()
        assert body["count"] == 2
        first, second = body["results"]
        assert {key: first[key] for key in first if key != "last_seen"} == {
            "domain": "example.com",
            "total": 6,
            "live": 2,
            "unreachable": 1,
            "unresolved": 1,
            "internal": 1,
            "unprobed": 1,
        }
        assert second["domain"] == "example.org"
        assert second["total"] == 1
        assert second["live"] == 0

    def test_last_seen_is_the_newest_host(self, auth_client, user, make_asset):
        from datetime import datetime, timedelta

        now = timezone.now()
        make_asset(user, "a.example.com", last_seen=now - timedelta(days=5))
        make_asset(user, "b.example.com", last_seen=now)

        (row,) = auth_client.get("/assets/domains/").json()["results"]

        assert datetime.fromisoformat(row["last_seen"]) == now

    def test_another_users_hosts_are_not_counted(
        self, auth_client, user, other_user, make_asset
    ):
        make_asset(user, "app.example.com", state="live")
        make_asset(other_user, "api.example.com", state="live")
        make_asset(other_user, "secret.other.net", state="live")

        body = auth_client.get("/assets/domains/").json()

        assert body["count"] == 1
        assert body["results"][0]["domain"] == "example.com"
        assert body["results"][0]["total"] == 1

    def test_search_and_ordering(self, auth_client, user, make_asset):
        make_asset(user, "a.example.com")
        make_asset(user, "a.example.org")
        make_asset(user, "b.example.org")
        make_asset(user, "a.other.net")

        searched = auth_client.get("/assets/domains/?search=example").json()
        ordered = auth_client.get("/assets/domains/?ordering=-total").json()

        assert [row["domain"] for row in searched["results"]] == ["example.com", "example.org"]
        assert ordered["results"][0]["domain"] == "example.org"

    def test_is_paginated(self, auth_client, user, make_asset):
        for index in range(30):
            make_asset(user, f"app.site{index:02d}.com")

        body = auth_client.get("/assets/domains/").json()

        assert body["count"] == 30
        assert len(body["results"]) == 25
        assert body["next"] is not None

    def test_requires_login_and_is_read_only(self, anon_client, auth_client):
        assert anon_client.get("/assets/domains/").status_code == 401
        assert auth_client.post("/assets/domains/", {}, format="json").status_code == 405


class TestDeleteDomain:
    def test_deletes_every_host_of_the_domain_and_nothing_else(
        self, auth_client, user, make_asset
    ):
        make_asset(user, "example.com")
        make_asset(user, "app.example.com")
        make_asset(user, "app.example.org")

        response = auth_client.delete("/assets/domains/example.com/")

        assert response.status_code == 204
        assert list(Asset.objects.values_list("host", flat=True)) == ["app.example.org"]

    def test_scans_are_kept(self, auth_client, user, make_asset, make_scan):
        from scans.models import Scan

        scan = make_scan(user, type="domain_hosts", value="example.com")
        make_asset(user, "app.example.com", scan=scan)

        assert auth_client.delete("/assets/domains/example.com/").status_code == 204
        assert Scan.objects.filter(id=scan.id).exists()

    def test_another_users_domain_is_not_found_and_not_deleted(
        self, other_client, user, make_asset
    ):
        make_asset(user, "app.example.com")

        response = other_client.delete("/assets/domains/example.com/")

        assert response.status_code == 404
        assert Asset.objects.count() == 1

    def test_same_domain_of_two_users_only_loses_the_callers_rows(
        self, auth_client, user, other_user, make_asset
    ):
        make_asset(user, "app.example.com")
        make_asset(other_user, "app.example.com")

        assert auth_client.delete("/assets/domains/example.com/").status_code == 204
        assert list(Asset.objects.values_list("user__username", flat=True)) == ["mallory"]

    def test_unknown_domain_is_not_found(self, auth_client):
        assert auth_client.delete("/assets/domains/nothing.example/").status_code == 404

    def test_a_sub_domain_does_not_match_its_parent(self, auth_client, user, make_asset):
        make_asset(user, "app.example.com")

        assert auth_client.delete("/assets/domains/app.example.com/").status_code == 404
        assert auth_client.delete("/assets/domains/com/").status_code == 404
        assert Asset.objects.count() == 1

    @pytest.mark.parametrize("method", ["get", "post", "put", "patch"])
    def test_only_delete_is_allowed(self, auth_client, user, make_asset, method):
        make_asset(user, "app.example.com")

        response = getattr(auth_client, method)("/assets/domains/example.com/")

        assert response.status_code == 405
        assert Asset.objects.count() == 1

    def test_requires_login(self, anon_client, user, make_asset):
        make_asset(user, "app.example.com")

        assert anon_client.delete("/assets/domains/example.com/").status_code == 401
        assert Asset.objects.count() == 1
