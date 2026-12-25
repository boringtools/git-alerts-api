"""Scan model defaults and choices. The UI and the MCP server hard-code these values."""
import pytest

from scans.models import Scan

pytestmark = pytest.mark.django_db


def test_scan_types_are_stable():
    assert {value for value, _ in Scan.ScanTypes.choices} == {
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
    }


def test_scan_statuses_are_stable():
    assert {value for value, _ in Scan.ScanStatus.choices} == {
        "queued",
        "in_progress",
        "completed",
        "failed",
    }


def test_new_scan_defaults(user):
    scan = Scan.objects.create(user=user, value="acme")

    assert scan.type == Scan.ScanTypes.ORG_REPOS
    assert scan.status == Scan.ScanStatus.QUEUED
    assert scan.total_repositories == 0
    assert scan.total_findings == 0
    assert scan.ignored_repositories == 0
    assert scan.ignored_findings == 0
    assert scan.scanned_repositories == 0
    assert scan.completed_at is None


def test_str(scan):
    assert str(scan) == "alice - org_repos - acme - queued"


def test_deleting_a_user_deletes_their_scans(user, scan):
    user.delete()

    assert Scan.objects.count() == 0
