"""A GitLab scan: which projects are listed, which URLs are trusted enough to
scan, and that findings link to GitLab's commit page.

Both clients are fakes. Nothing here touches the network or a subprocess.
"""
import pytest

from core.clients.gitlab_client import GitLabClient, GitLabNotFoundError
from core.models import RepoScanHistory
from core.services.gitlab_scan_orchestrator import GitLabScanOrchestrator
from core.services.scan_orchestrator import ScanOrchestrator
from findings.models import Finding
from scans.models import Scan

pytestmark = pytest.mark.django_db

HOST = "gitlab.example.com"
APP = f"https://{HOST}/acme/app"
LIB = f"https://{HOST}/acme/platform/lib"


class FakeGitLab:
    """Stands in for GitLabClient. Listing returns `projects`; URL checks are the real ones."""

    def __init__(self, projects=None, error=None, host=HOST):
        self.projects = projects or []
        self.error = error
        self.calls = []
        self._real = GitLabClient(host=host, http_client=object())

    def get_group_projects(self, group_path, limit):
        return self._list("get_group_projects", group_path, limit)

    def get_public_projects(self, limit):
        return self._list("get_public_projects", None, limit)

    def search_projects(self, query, limit):
        return self._list("search_projects", query, limit)

    def _list(self, method, value, limit):
        self.calls.append((method, value, limit))
        if self.error:
            raise self.error
        return self.projects

    def repository_url(self, project):
        return self._real.repository_url(project)


class FakeTruffleHog:
    def __init__(self, results=None):
        self.results = results or {}
        self.calls = []

    def scan_repository(self, repository_url, only_verified=True):
        self.calls.append(repository_url)
        return self.results.get(repository_url, [])


def th_finding(**overrides):
    finding = {
        "repository": APP,
        "commit": "a" * 40,
        "file": "config/settings.py",
        "line": 12,
        "author": "Dev One <dev@acme.test>",
        "type": "AWS",
        "description": "AWS access key",
        "value": "AKIAEXAMPLEEXAMPLE00",
    }
    finding.update(overrides)
    return finding


def run_scan(scan, projects=None, results=None, gitlab=None):
    gitlab = gitlab or FakeGitLab(projects)
    trufflehog = FakeTruffleHog(results)
    GitLabScanOrchestrator(scan, gitlab, trufflehog).run()
    scan.refresh_from_db()
    return gitlab, trufflehog


@pytest.fixture
def group_scan(user, make_scan):
    return make_scan(
        user, type=Scan.ScanTypes.GITLAB_GROUP, value=f"https://{HOST}/acme/platform"
    )


@pytest.fixture
def instance_scan(user, make_scan):
    return make_scan(user, type=Scan.ScanTypes.GITLAB_INSTANCE, value=HOST)


class TestDiscovery:
    def test_group_scan_lists_the_group_path(self, group_scan):
        gitlab, trufflehog = run_scan(group_scan, [{"web_url": APP}, {"web_url": LIB}])

        assert gitlab.calls == [
            ("get_group_projects", "acme/platform", GitLabScanOrchestrator.max_group_projects)
        ]
        assert set(trufflehog.calls) == {APP, LIB}
        assert group_scan.total_repositories == 2
        assert group_scan.scanned_repositories == 2

    def test_gitlab_com_group_is_stored_as_a_bare_path(self, user, make_scan):
        scan = make_scan(user, type=Scan.ScanTypes.GITLAB_GROUP, value="acme/platform")
        gitlab = FakeGitLab([{"web_url": "https://gitlab.com/acme/platform/lib"}], host="gitlab.com")

        _, trufflehog = run_scan(scan, gitlab=gitlab)

        assert gitlab.calls[0][:2] == ("get_group_projects", "acme/platform")
        assert trufflehog.calls == ["https://gitlab.com/acme/platform/lib"]

    def test_instance_scan_lists_every_public_project(self, instance_scan):
        gitlab, trufflehog = run_scan(instance_scan, [{"web_url": APP}])

        assert gitlab.calls == [
            ("get_public_projects", None, GitLabScanOrchestrator.max_instance_projects)
        ]
        assert trufflehog.calls == [APP]

    def test_search_scan_passes_the_query(self, user, make_scan):
        scan = make_scan(user, type=Scan.ScanTypes.GITLAB_SEARCH_PROJECTS, value="topic:ansible")
        gitlab = FakeGitLab([{"web_url": "https://gitlab.com/acme/deploy"}], host="gitlab.com")

        _, trufflehog = run_scan(scan, gitlab=gitlab)

        assert gitlab.calls == [
            ("search_projects", "topic:ansible", GitLabScanOrchestrator.max_search_projects)
        ]
        assert trufflehog.calls == ["https://gitlab.com/acme/deploy"]

    def test_the_same_project_twice_is_scanned_once(self, instance_scan):
        _, trufflehog = run_scan(instance_scan, [{"web_url": APP}, {"web_url": APP + "/"}])

        assert trufflehog.calls == [APP]
        assert instance_scan.total_repositories == 1

    def test_no_projects_is_a_valid_empty_scan(self, group_scan):
        _, trufflehog = run_scan(group_scan, [])

        assert trufflehog.calls == []
        assert group_scan.total_repositories == 0

    def test_listing_failure_is_raised_to_the_task(self, group_scan):
        gitlab = FakeGitLab(error=GitLabNotFoundError("not found"))

        with pytest.raises(GitLabNotFoundError):
            run_scan(group_scan, gitlab=gitlab)

    def test_other_scan_types_are_refused(self, scan):
        with pytest.raises(ValueError, match="Unsupported scan type: org_repos"):
            run_scan(scan, [{"web_url": APP}])

    def test_no_github_client_is_held(self, group_scan):
        orchestrator = GitLabScanOrchestrator(group_scan, FakeGitLab(), FakeTruffleHog())

        assert orchestrator.github_client is None


class TestUntrustedProjectUrls:
    """The project list comes from a host the user picked. Its URLs go to
    `trufflehog git`, so only plain https URLs on that host may pass."""

    @pytest.mark.parametrize(
        "web_url",
        [
            "file:///etc/passwd",
            "http://gitlab.example.com/acme/app",
            "ssh://git@gitlab.example.com/acme/app",
            "ext::sh -c id",
            "https://evil.example.com/acme/app",
            "https://169.254.169.254/acme/app",
            "https://user:pass@gitlab.example.com/acme/app",
            "https://gitlab.example.com/acme/--upload-pack=id",
            None,
        ],
    )
    def test_refused_url_never_reaches_trufflehog(self, instance_scan, web_url):
        _, trufflehog = run_scan(instance_scan, [{"web_url": web_url}, {"web_url": APP}])

        assert trufflehog.calls == [APP]
        assert instance_scan.total_repositories == 1
        assert RepoScanHistory.objects.count() == 1


class TestFindings:
    def test_commit_link_uses_the_gitlab_form(self, instance_scan):
        run_scan(instance_scan, [{"web_url": APP}], results={APP: [th_finding()]})

        finding = Finding.objects.get()
        assert finding.repository == APP
        assert finding.commit_url == f"{APP}/-/commit/{'a' * 40}"
        assert instance_scan.total_findings == 1

    def test_github_commit_link_is_unchanged(self):
        repo = "https://github.com/acme/app"

        assert ScanOrchestrator.commit_url(repo, "abc") == f"{repo}/commit/abc"
        assert GitLabScanOrchestrator.commit_url(APP, "abc") == f"{APP}/-/commit/abc"
