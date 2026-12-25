"""Finding and ignore-rule endpoints. Findings hold the leaked secret values,
so the isolation tests here matter most."""
import pytest

from findings.models import Finding, IgnoreFindingDomain, IgnoreFindingType

pytestmark = pytest.mark.django_db

SECRET = "AKIAEXAMPLEEXAMPLE00"


class TestList:
    def test_lists_only_findings_from_the_callers_scans(
        self, auth_client, user, other_user, make_scan, make_finding
    ):
        mine = make_finding(make_scan(user))
        make_finding(make_scan(other_user), value="other-users-secret")

        response = auth_client.get("/findings/")

        assert response.status_code == 200
        assert [row["id"] for row in response.json()["results"]] == [mine.id]
        assert response.json()["count"] == 1
        assert "other-users-secret" not in response.content.decode()

    def test_returns_the_fields_the_ui_and_mcp_server_read(self, auth_client, finding, scan):
        row = auth_client.get("/findings/").json()["results"][0]

        assert set(row) == {
            "id",
            "scan",
            "scan_type",
            "kind",
            "severity",
            "repository",
            "type",
            "value",
            "description",
            "file",
            "line",
            "email",
            "commit_hash",
            "commit_url",
            "validated",
            "created_at",
            "updated_at",
        }
        assert row["scan"] == scan.id
        assert row["scan_type"] == scan.type
        assert row["value"] == SECRET
        # A finding from the secret scanner is a secret and is not rated.
        assert row["kind"] == "secret"
        assert row["severity"] == ""

    def test_filter_by_kind_and_severity(self, auth_client, scan, make_finding):
        make_finding(scan)
        high = make_finding(
            scan, kind="exposure", severity="high", type="git-config",
            repository="https://app.example.com", file="https://app.example.com/.git/config",
            value="[core]", email="", commit_hash="", commit_url=None,
        )
        low = make_finding(
            scan, kind="exposure", severity="low", type="robots-txt",
            repository="https://app.example.com", email="", commit_hash="",
        )

        def ids(query):
            return {row["id"] for row in auth_client.get(f"/findings/?{query}").json()["results"]}

        assert ids("kind=exposure") == {high.id, low.id}
        assert ids("kind=exposure&severity=high") == {high.id}
        assert len(ids("kind=secret")) == 1
        assert auth_client.get("/findings/?kind=nonsense").status_code == 400

    def test_response_is_paginated(self, auth_client, scan, make_finding):
        for index in range(30):
            make_finding(scan, value=f"secret-{index}")

        first = auth_client.get("/findings/").json()
        second = auth_client.get("/findings/?page=2").json()

        assert set(first) == {"count", "next", "previous", "results"}
        assert first["count"] == 30
        assert len(first["results"]) == 25
        assert len(second["results"]) == 5
        assert second["previous"].endswith("/findings/")

    def test_page_size_is_capped(self, auth_client, scan, make_finding):
        for index in range(105):
            make_finding(scan, value=f"secret-{index}")

        assert len(auth_client.get("/findings/?page_size=1000").json()["results"]) == 100

    @pytest.mark.parametrize(
        "query, expected",
        [
            ("type=Github", {"gh"}),
            ("validated=true", {"gh"}),
            ("validated=false", {"aws"}),
            ("repository=https://github.com/acme/lib", {"gh"}),
            ("email=Dev One <dev@acme.test>", {"aws"}),
            ("type=Slack", set()),
        ],
    )
    def test_filters(self, auth_client, scan, make_finding, query, expected):
        make_finding(scan, value="aws")
        make_finding(
            scan,
            value="gh",
            type="Github",
            validated=True,
            repository="https://github.com/acme/lib",
            email="Other <other@acme.test>",
        )

        rows = auth_client.get(f"/findings/?{query}").json()["results"]

        assert {row["value"] for row in rows} == expected

    def test_filter_by_scan(self, auth_client, user, make_scan, make_finding):
        first = make_scan(user, value="first")
        second = make_scan(user, value="second")
        make_finding(first, value="one")
        make_finding(second, value="two")

        rows = auth_client.get(f"/findings/?scan={second.id}").json()["results"]

        assert [row["value"] for row in rows] == ["two"]

    def test_search(self, auth_client, scan, make_finding):
        make_finding(scan, value="one", repository="https://github.com/acme/app")
        make_finding(scan, value="two", repository="https://github.com/acme/billing")

        rows = auth_client.get("/findings/?search=billing").json()["results"]

        assert [row["value"] for row in rows] == ["two"]

    @pytest.mark.parametrize(
        "term",
        ["acme/billing", "other@acme.test", "Stripe live key", "sk_live_example", "bbbbbbbb"],
        ids=["repository", "email", "description", "value", "commit_hash"],
    )
    def test_search_covers_every_declared_field(self, auth_client, scan, make_finding, term):
        make_finding(scan, value="noise")
        wanted = make_finding(
            scan,
            value="sk_live_example",
            repository="https://github.com/acme/billing",
            email="Other <other@acme.test>",
            description="Stripe live key",
            commit_hash="b" * 40,
        )

        rows = auth_client.get("/findings/", {"search": term}).json()["results"]

        assert [row["id"] for row in rows] == [wanted.id]

    def test_search_combines_with_filters(self, auth_client, scan, make_finding):
        make_finding(scan, value="one", repository="https://github.com/acme/billing")
        make_finding(
            scan, value="two", repository="https://github.com/acme/billing", validated=True
        )

        rows = auth_client.get("/findings/?search=billing&validated=true").json()["results"]

        assert [row["value"] for row in rows] == ["two"]

    def test_ordering(self, auth_client, scan, make_finding):
        make_finding(scan, value="one", type="Stripe")
        make_finding(scan, value="two", type="AWS")
        make_finding(scan, value="three", type="Github")

        ascending = auth_client.get("/findings/?ordering=type").json()["results"]
        descending = auth_client.get("/findings/?ordering=-type").json()["results"]

        assert [row["type"] for row in ascending] == ["AWS", "Github", "Stripe"]
        assert [row["type"] for row in descending] == ["Stripe", "Github", "AWS"]

    def test_ordering_by_a_field_that_is_not_allowed_is_ignored(
        self, auth_client, scan, make_finding
    ):
        first = make_finding(scan, value="zzz")
        second = make_finding(scan, value="aaa")

        rows = auth_client.get("/findings/?ordering=value").json()["results"]

        assert [row["id"] for row in rows] == [second.id, first.id]  # default order


class TestDetail:
    def test_owner_can_read_a_finding(self, auth_client, finding):
        response = auth_client.get(f"/findings/{finding.id}/")

        assert response.status_code == 200
        assert response.json()["value"] == SECRET

    def test_owner_can_mark_a_finding_validated(self, auth_client, finding):
        response = auth_client.patch(
            f"/findings/{finding.id}/", {"validated": True}, format="json"
        )

        assert response.status_code == 200
        finding.refresh_from_db()
        assert finding.validated is True

    def test_only_validated_can_be_changed(self, auth_client, finding, user, make_scan):
        another_scan = make_scan(user, value="another")
        original = Finding.objects.filter(id=finding.id).values().get()

        response = auth_client.patch(
            f"/findings/{finding.id}/",
            {
                "validated": True,
                "kind": "exposure",
                "severity": "critical",
                "value": "tampered",
                "repository": "https://github.com/evil/repo",
                "type": "tampered",
                "email": "tampered@evil.test",
                "file": "tampered.py",
                "line": 1,
                "commit_hash": "f" * 40,
                "commit_url": "https://evil.test/",
                "description": "tampered",
                "scan": another_scan.id,
            },
            format="json",
        )

        assert response.status_code == 200
        current = Finding.objects.filter(id=finding.id).values().get()
        changed = {key for key in current if current[key] != original[key]}
        assert changed == {"validated", "updated_at"}

    def test_owner_can_delete_a_finding(self, auth_client, finding):
        assert auth_client.delete(f"/findings/{finding.id}/").status_code == 204
        assert not Finding.objects.filter(id=finding.id).exists()

    def test_unknown_finding_is_404(self, auth_client):
        assert auth_client.get("/findings/999999/").status_code == 404


class TestTenantIsolation:
    """`other_client` is signed in as a different user than the finding's owner."""

    def test_cannot_read_another_users_finding(self, other_client, finding):
        response = other_client.get(f"/findings/{finding.id}/")

        assert response.status_code == 404
        assert SECRET not in response.content.decode()

    @pytest.mark.parametrize("method", ["patch", "put"])
    def test_cannot_change_another_users_finding(self, other_client, finding, method):
        response = getattr(other_client, method)(
            f"/findings/{finding.id}/", {"validated": True}, format="json"
        )

        assert response.status_code == 404
        finding.refresh_from_db()
        assert finding.validated is False

    def test_cannot_delete_another_users_finding(self, other_client, finding):
        assert other_client.delete(f"/findings/{finding.id}/").status_code == 404
        assert Finding.objects.filter(id=finding.id).exists()

    @pytest.mark.parametrize(
        "query",
        [
            "",
            "scan={scan}",
            "value=AKIAEXAMPLEEXAMPLE00",
            "repository=https://github.com/acme/app",
            "search=AKIAEXAMPLE",
            "search=acme",
            "ordering=-created_at",
        ],
    )
    def test_filters_cannot_reveal_another_users_findings(self, other_client, finding, query):
        response = other_client.get("/findings/?" + query.format(scan=finding.scan_id))

        assert response.status_code == 200
        assert response.json()["results"] == []
        assert response.json()["count"] == 0


@pytest.mark.parametrize(
    "base, model, field",
    [
        ("/finding-ignores/types/", IgnoreFindingType, "type"),
        ("/finding-ignores/domains/", IgnoreFindingDomain, "domain"),
    ],
)
class TestIgnoreRules:
    def test_create_and_list(self, auth_client, base, model, field):
        created = auth_client.post(base, {field: "acme.test"}, format="json")

        assert created.status_code == 201
        assert created.json()[field] == "acme.test"
        assert [row[field] for row in auth_client.get(base).json()] == ["acme.test"]

    def test_duplicate_is_rejected(self, auth_client, base, model, field):
        model.objects.create(**{field: "acme.test"})

        response = auth_client.post(base, {field: "acme.test"}, format="json")

        assert response.status_code == 400
        assert model.objects.count() == 1

    def test_empty_value_is_rejected(self, auth_client, base, model, field):
        assert auth_client.post(base, {field: ""}, format="json").status_code == 400

    def test_list_is_sorted_by_name(self, auth_client, base, model, field):
        for value in ["zeta", "alpha", "mid"]:
            model.objects.create(**{field: value})

        assert [row[field] for row in auth_client.get(base).json()] == ["alpha", "mid", "zeta"]

    def test_read_and_delete_by_id(self, auth_client, base, model, field):
        rule = model.objects.create(**{field: "acme.test"})

        assert auth_client.get(f"{base}{rule.id}").json()[field] == "acme.test"
        assert auth_client.delete(f"{base}{rule.id}").status_code == 204
        assert model.objects.count() == 0

    def test_detail_url_has_no_trailing_slash(self, auth_client, base, model, field):
        """The UI and the MCP server both call `<base><id>` without a slash."""
        rule = model.objects.create(**{field: "acme.test"})

        assert auth_client.get(f"{base}{rule.id}").status_code == 200
        assert auth_client.get(f"{base}{rule.id}/").status_code == 404

    def test_a_rule_cannot_be_edited(self, auth_client, base, model, field):
        rule = model.objects.create(**{field: "acme.test"})

        response = auth_client.patch(f"{base}{rule.id}", {field: "changed"}, format="json")

        assert response.status_code == 405

    def test_rules_are_shared_by_all_users(self, auth_client, other_client, base, model, field):
        """B12 (pinned, design question): ignore rules are global. Any signed-in
        user can add a rule that hides findings for everyone, and can delete a
        rule another user created. Decide whether rules should be per user or
        admin-only."""
        created = auth_client.post(base, {field: "acme.test"}, format="json").json()

        assert [row[field] for row in other_client.get(base).json()] == ["acme.test"]
        assert other_client.delete(f"{base}{created['id']}").status_code == 204
        assert model.objects.count() == 0


class TestSources:
    URL = "/findings/sources/"

    def test_groups_findings_by_where_they_were_found(
        self, auth_client, user, scan, make_scan, make_finding
    ):
        site_scan = make_scan(user, type="js_domain", value="example.com")
        make_finding(scan, repository="https://github.com/acme/app", value="a")
        make_finding(scan, repository="https://github.com/acme/app", value="b", validated=True)
        make_finding(site_scan, repository="https://app.example.com", value="c")
        make_finding(
            site_scan, repository="https://app.example.com", value="d",
            kind="exposure", severity="low",
        )
        make_finding(site_scan, repository="https://app.example.com", value="e")

        body = auth_client.get(self.URL).json()

        assert body["count"] == 2
        rows = {row["repository"]: row for row in body["results"]}
        repo = rows["https://github.com/acme/app"]
        assert set(repo) == {
            "repository", "scan_type", "total", "unvalidated", "secrets", "exposures", "last_found",
        }
        assert (repo["total"], repo["unvalidated"], repo["secrets"], repo["exposures"]) == (2, 1, 2, 0)
        assert repo["scan_type"] == scan.type
        site = rows["https://app.example.com"]
        assert (site["total"], site["unvalidated"], site["secrets"], site["exposures"]) == (3, 3, 2, 1)
        assert site["scan_type"] == "js_domain"
        assert "value" not in str(body["results"][0].keys())

    def test_newest_source_is_first_by_default(self, auth_client, scan, make_finding):
        make_finding(scan, repository="https://github.com/acme/old")
        make_finding(scan, repository="https://github.com/acme/new")

        rows = auth_client.get(self.URL).json()["results"]

        assert [row["repository"] for row in rows] == [
            "https://github.com/acme/new", "https://github.com/acme/old",
        ]

    def test_search_filter_and_ordering(self, auth_client, scan, make_finding):
        make_finding(scan, repository="https://github.com/acme/app")
        make_finding(scan, repository="https://github.com/acme/app", value="b")
        make_finding(scan, repository="https://github.com/other/tool", validated=True)
        make_finding(scan, repository="old.example.com", kind="exposure", severity="low")

        def repos(query):
            return [r["repository"] for r in auth_client.get(self.URL + query).json()["results"]]

        assert repos("?search=acme") == ["https://github.com/acme/app"]
        assert repos("?kind=exposure") == ["old.example.com"]
        assert repos("?validated=true") == ["https://github.com/other/tool"]
        assert repos("?ordering=-total")[0] == "https://github.com/acme/app"
        assert repos("?ordering=repository")[0] == "https://github.com/acme/app"

    def test_counts_follow_the_filter(self, auth_client, scan, make_finding):
        make_finding(scan, repository="https://github.com/acme/app")
        make_finding(scan, repository="https://github.com/acme/app", value="b", validated=True)

        (row,) = auth_client.get(self.URL + "?validated=false").json()["results"]

        assert row["total"] == 1

    def test_another_users_findings_are_not_counted(
        self, auth_client, other_client, scan, make_finding
    ):
        make_finding(scan, repository="https://github.com/acme/app")

        assert other_client.get(self.URL).json()["count"] == 0
        assert auth_client.get(self.URL).json()["count"] == 1

    def test_needs_a_signed_in_user(self, anon_client):
        assert anon_client.get(self.URL).status_code == 401
