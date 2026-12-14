"""End-to-end behaviour of a scan: which repositories are discovered, which are
skipped, how findings are filtered and how the scan counters end up.

The orchestrator takes its GitHub and TruffleHog clients as arguments, so the
tests pass in small fakes. Nothing here touches the network or a subprocess.
"""
from datetime import timedelta
from types import SimpleNamespace

import pytest
from django.utils import timezone

from core.clients.github_client import GitHubAPIError, GitHubClient
from core.models import RepoScanHistory, SystemSettings
from core.services.scan_orchestrator import ScanOrchestrator
from findings.models import Finding, IgnoreFindingDomain, IgnoreFindingType
from scans.models import Scan

pytestmark = pytest.mark.django_db

APP = "https://github.com/acme/app"
LIB = "https://github.com/acme/lib"
DOTFILES = "https://github.com/alice/dotfiles"


def repo(url, owner_type="Organization"):
    return {"html_url": url, "owner": {"type": owner_type}}


def nested_repo(url, owner_type="Organization"):
    """Shape of a code or commit search hit."""
    return {"repository": repo(url, owner_type)}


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


class FakeGitHub:
    """Stands in for GitHubClient. Every discovery method returns `self.repos`."""

    base_url = "https://api.github.com"
    is_organization_repo = staticmethod(GitHubClient.is_organization_repo)

    def __init__(self, repos=None, error=None, repo_lookup=None):
        self.repos = repos or []
        self.error = error
        self.repo_lookup = repo_lookup or {}
        self.calls = []
        self.requests = []

    def _discover(self, name, value):
        self.calls.append((name, value))
        if self.error:
            raise self.error
        return self.repos

    def get_org_repos(self, value):
        return self._discover("get_org_repos", value)

    def get_org_members_repos(self, value):
        return self._discover("get_org_members_repos", value)

    def search_code(self, value):
        return self._discover("search_code", value)

    def search_commits(self, value):
        return self._discover("search_commits", value)

    def search_issues(self, value):
        return self._discover("search_issues", value)

    def search_repositories(self, value):
        return self._discover("search_repositories", value)

    def search_users(self, value):
        return self._discover("search_users", value)

    def _request(self, method, url):
        self.requests.append((method, url))
        result = self.repo_lookup[url]
        if isinstance(result, Exception):
            raise result
        return SimpleNamespace(json=lambda: result)


class FakeTruffleHog:
    """Stands in for TruffleHogClient. `results` maps repo URL to findings or an Exception."""

    def __init__(self, results=None):
        self.results = results or {}
        self.calls = []

    def scan_repository(self, repository_url, only_verified=True):
        self.calls.append((repository_url, only_verified))
        result = self.results.get(repository_url, [])
        if isinstance(result, Exception):
            raise result
        return result

    @property
    def scanned(self):
        return {url for url, _ in self.calls}


@pytest.fixture
def system_settings():
    return SystemSettings.get_settings()


def run_scan(scan, repos=None, results=None, github=None):
    github = github or FakeGitHub(repos)
    trufflehog = FakeTruffleHog(results)
    ScanOrchestrator(scan, github, trufflehog).run()
    scan.refresh_from_db()
    return github, trufflehog


def history(repository, status, days_ago):
    completed_at = None if days_ago is None else timezone.now() - timedelta(days=days_ago)
    return RepoScanHistory.objects.create(
        repository=repository, status=status, completed_at=completed_at
    )


class TestDiscovery:
    @pytest.mark.parametrize(
        "scan_type, method, hit",
        [
            (Scan.ScanTypes.ORG_REPOS, "get_org_repos", repo(APP)),
            (Scan.ScanTypes.ORG_USERS, "get_org_members_repos", repo(APP)),
            (Scan.ScanTypes.SEARCH_CODE, "search_code", nested_repo(APP)),
            (Scan.ScanTypes.SEARCH_COMMITS, "search_commits", nested_repo(APP)),
            (Scan.ScanTypes.SEARCH_ISSUES, "search_issues", {"html_url": f"{APP}/issues/7"}),
            (Scan.ScanTypes.SEARCH_REPOS, "search_repositories", repo(APP)),
            (Scan.ScanTypes.SEARCH_USERS, "search_users", repo(APP)),
        ],
    )
    def test_each_scan_type_uses_its_github_method(self, user, make_scan, scan_type, method, hit):
        scan = make_scan(user, type=scan_type, value="acme")

        github, trufflehog = run_scan(scan, repos=[hit])

        assert github.calls == [(method, "acme")]
        assert trufflehog.scanned == {APP}

    def test_github_failure_is_raised_to_the_task(self, scan):
        github = FakeGitHub(error=GitHubAPIError("GitHub API error in pagination: 404"))

        with pytest.raises(GitHubAPIError):
            run_scan(scan, github=github)

    def test_no_repositories_is_a_valid_empty_scan(self, scan):
        _, trufflehog = run_scan(scan, repos=[])

        assert trufflehog.calls == []
        assert scan.total_repositories == 0
        assert scan.scanned_repositories == 0

    def test_unknown_scan_type_fails_with_a_clear_error(self, user, make_scan):
        scan = make_scan(user, type="search_gists")

        with pytest.raises(ValueError, match="Unsupported scan type: search_gists"):
            run_scan(scan, repos=[repo(APP)])


class TestExtractRepoUrl:
    @pytest.mark.parametrize(
        "scan_type",
        [
            Scan.ScanTypes.ORG_REPOS,
            Scan.ScanTypes.ORG_USERS,
            Scan.ScanTypes.SEARCH_REPOS,
            Scan.ScanTypes.SEARCH_USERS,
        ],
    )
    def test_repository_results_use_html_url(self, scan_type):
        assert ScanOrchestrator.extract_repo_url_from_response(scan_type, repo(APP)) == APP

    @pytest.mark.parametrize(
        "scan_type", [Scan.ScanTypes.SEARCH_CODE, Scan.ScanTypes.SEARCH_COMMITS]
    )
    def test_code_and_commit_hits_use_the_nested_repository(self, scan_type):
        assert ScanOrchestrator.extract_repo_url_from_response(scan_type, nested_repo(APP)) == APP

    @pytest.mark.parametrize(
        "html_url",
        [
            f"{APP}/issues/7",
            f"{APP}/pull/12",
            f"{APP}/issues/7#issuecomment-1",
            f"{APP}/discussions",
        ],
    )
    def test_issue_hits_are_trimmed_to_the_repository(self, html_url):
        result = ScanOrchestrator.extract_repo_url_from_response(
            Scan.ScanTypes.SEARCH_ISSUES, {"html_url": html_url}
        )

        assert result == APP


class TestCounters:
    def test_counts_unique_repositories(self, scan):
        _, trufflehog = run_scan(scan, repos=[repo(APP), repo(LIB), repo(APP)])

        assert scan.total_repositories == 2
        assert scan.scanned_repositories == 2
        assert trufflehog.scanned == {APP, LIB}
        assert len(trufflehog.calls) == 2  # the duplicate is scanned once

    def test_recently_scanned_repository_counts_as_ignored(self, scan):
        history(LIB, RepoScanHistory.ScanStatus.COMPLETED, days_ago=1)

        run_scan(scan, repos=[repo(APP), repo(LIB)])

        assert scan.total_repositories == 2
        assert scan.scanned_repositories == 1
        assert scan.ignored_repositories == 1

    def test_duplicate_hits_are_not_counted_as_ignored(self, user, make_scan):
        scan = make_scan(user, type=Scan.ScanTypes.SEARCH_CODE, value="acme")

        run_scan(scan, repos=[nested_repo(APP)] * 5)

        assert scan.total_repositories == 1
        assert scan.ignored_repositories == 0

    def test_counters_add_up_with_duplicates_and_a_skipped_repository(self, user, make_scan):
        history(LIB, RepoScanHistory.ScanStatus.COMPLETED, days_ago=1)
        scan = make_scan(user, type=Scan.ScanTypes.SEARCH_CODE, value="acme")

        run_scan(scan, repos=[nested_repo(APP)] * 3 + [nested_repo(LIB)] * 4)

        assert scan.total_repositories == 2
        assert scan.scanned_repositories == 1
        assert scan.ignored_repositories == 1
        assert scan.total_repositories == scan.scanned_repositories + scan.ignored_repositories


class TestSkipWindow:
    def test_recently_completed_repository_is_skipped(self, scan):
        history(APP, RepoScanHistory.ScanStatus.COMPLETED, days_ago=1)

        _, trufflehog = run_scan(scan, repos=[repo(APP)])

        assert trufflehog.calls == []
        assert RepoScanHistory.objects.filter(
            repository=APP, status=RepoScanHistory.ScanStatus.SKIPPED
        ).count() == 1

    def test_repository_outside_the_window_is_scanned_again(self, scan):
        history(APP, RepoScanHistory.ScanStatus.COMPLETED, days_ago=16)

        _, trufflehog = run_scan(scan, repos=[repo(APP)])

        assert trufflehog.scanned == {APP}

    def test_window_follows_the_system_setting(self, scan, system_settings):
        system_settings.skip_recent_days = 30
        system_settings.save()
        history(APP, RepoScanHistory.ScanStatus.COMPLETED, days_ago=16)

        _, trufflehog = run_scan(scan, repos=[repo(APP)])

        assert trufflehog.calls == []

    def test_zero_days_disables_the_window(self, scan, system_settings):
        system_settings.skip_recent_days = 0
        system_settings.save()
        history(APP, RepoScanHistory.ScanStatus.COMPLETED, days_ago=0)

        _, trufflehog = run_scan(scan, repos=[repo(APP)])

        assert trufflehog.scanned == {APP}

    def test_never_scanned_repository_is_scanned_and_recorded(self, scan):
        run_scan(scan, repos=[repo(APP)])

        record = RepoScanHistory.objects.get(repository=APP)
        assert record.status == RepoScanHistory.ScanStatus.COMPLETED
        assert record.completed_at is not None

    def test_a_skip_does_not_renew_the_window(self, scan):
        history(APP, RepoScanHistory.ScanStatus.COMPLETED, days_ago=16)
        history(APP, RepoScanHistory.ScanStatus.SKIPPED, days_ago=2)

        _, trufflehog = run_scan(scan, repos=[repo(APP)])

        assert trufflehog.scanned == {APP}

    def test_a_failed_scan_does_not_start_the_window(self, scan):
        history(APP, RepoScanHistory.ScanStatus.FAILED, days_ago=1)

        _, trufflehog = run_scan(scan, repos=[repo(APP)])

        assert trufflehog.scanned == {APP}

    def test_a_stale_started_row_does_not_hide_a_recent_scan(self, scan):
        history(APP, RepoScanHistory.ScanStatus.COMPLETED, days_ago=1)
        history(APP, RepoScanHistory.ScanStatus.STARTED, days_ago=None)

        _, trufflehog = run_scan(scan, repos=[repo(APP)])

        assert trufflehog.calls == []

    def test_history_is_shared_between_users(self, user, other_user, make_scan):
        """B11 (pinned, design question): RepoScanHistory has no owner. After one
        user scans a repository, another user's scan skips it and that user gets
        no findings for it. Decide whether history should be per user."""
        results = {APP: [th_finding()]}
        first = make_scan(user)
        second = make_scan(other_user)

        run_scan(first, repos=[repo(APP)], results=results)
        _, trufflehog = run_scan(second, repos=[repo(APP)], results=results)

        assert first.total_findings == 1
        assert trufflehog.calls == []
        assert second.total_findings == 0


class TestOrganizationFilter:
    @pytest.fixture(autouse=True)
    def org_repos_only(self, system_settings):
        system_settings.org_repos_only = True
        system_settings.save()

    def test_repository_search_keeps_only_organization_repos(self, user, make_scan):
        scan = make_scan(user, type=Scan.ScanTypes.SEARCH_REPOS)

        _, trufflehog = run_scan(scan, repos=[repo(APP), repo(DOTFILES, "User")])

        assert trufflehog.scanned == {APP}
        assert scan.total_repositories == 1

    @pytest.mark.parametrize(
        "scan_type", [Scan.ScanTypes.SEARCH_CODE, Scan.ScanTypes.SEARCH_COMMITS]
    )
    def test_code_and_commit_search_read_the_nested_owner(self, user, make_scan, scan_type):
        scan = make_scan(user, type=scan_type)

        _, trufflehog = run_scan(
            scan, repos=[nested_repo(APP), nested_repo(DOTFILES, "User")]
        )

        assert trufflehog.scanned == {APP}

    def test_issue_search_looks_up_each_repository_owner(self, user, make_scan):
        scan = make_scan(user, type=Scan.ScanTypes.SEARCH_ISSUES)
        api_app = "https://api.github.com/repos/acme/app"
        api_dotfiles = "https://api.github.com/repos/alice/dotfiles"
        github = FakeGitHub(
            repos=[
                {"html_url": f"{APP}/issues/1", "repository_url": api_app},
                {"html_url": f"{DOTFILES}/issues/2", "repository_url": api_dotfiles},
            ],
            repo_lookup={
                api_app: {"owner": {"type": "Organization"}},
                api_dotfiles: {"owner": {"type": "User"}},
            },
        )

        _, trufflehog = run_scan(scan, github=github)

        assert github.requests == [("GET", api_app), ("GET", api_dotfiles)]
        assert trufflehog.scanned == {APP}

    def test_issue_whose_owner_lookup_fails_is_dropped(self, user, make_scan):
        scan = make_scan(user, type=Scan.ScanTypes.SEARCH_ISSUES)
        api_app = "https://api.github.com/repos/acme/app"
        api_lib = "https://api.github.com/repos/acme/lib"
        github = FakeGitHub(
            repos=[
                {"html_url": f"{APP}/issues/1", "repository_url": api_app},
                {"html_url": f"{LIB}/issues/2", "repository_url": api_lib},
            ],
            repo_lookup={
                api_app: GitHubAPIError("Network error"),
                api_lib: {"owner": {"type": "Organization"}},
            },
        )

        _, trufflehog = run_scan(scan, github=github)

        assert trufflehog.scanned == {LIB}

    @pytest.mark.parametrize(
        "scan_type",
        [Scan.ScanTypes.ORG_REPOS, Scan.ScanTypes.ORG_USERS, Scan.ScanTypes.SEARCH_USERS],
    )
    def test_filter_does_not_apply_to_org_and_user_scans(self, user, make_scan, scan_type):
        scan = make_scan(user, type=scan_type)

        _, trufflehog = run_scan(scan, repos=[repo(APP), repo(DOTFILES, "User")])

        assert trufflehog.scanned == {APP, DOTFILES}

    def test_filter_is_off_by_default(self, user, make_scan, system_settings):
        system_settings.org_repos_only = False
        system_settings.save()
        scan = make_scan(user, type=Scan.ScanTypes.SEARCH_REPOS)

        _, trufflehog = run_scan(scan, repos=[repo(APP), repo(DOTFILES, "User")])

        assert trufflehog.scanned == {APP, DOTFILES}


class TestRepositoryFailure:
    def test_failed_clone_is_recorded_as_failed_and_retried_next_time(self, user, make_scan):
        """End to end for B9: a repository TruffleHog could not scan must not be
        marked clean, and must not be skipped by the next scan."""
        from core.clients.trufflehog_client import TruffleHogError

        first = make_scan(user, value="first")
        run_scan(first, repos=[repo(APP)], results={APP: TruffleHogError("exit 1")})
        assert RepoScanHistory.objects.get(repository=APP).status == (
            RepoScanHistory.ScanStatus.FAILED
        )

        second = make_scan(user, value="second")
        _, trufflehog = run_scan(second, repos=[repo(APP)], results={APP: [th_finding()]})

        assert trufflehog.scanned == {APP}
        assert second.total_findings == 1

    def test_one_failing_repository_does_not_stop_the_scan(self, scan):
        results = {APP: RuntimeError("trufflehog crashed"), LIB: [th_finding(repository=LIB)]}

        run_scan(scan, repos=[repo(APP), repo(LIB)], results=results)

        failed = RepoScanHistory.objects.get(repository=APP)
        completed = RepoScanHistory.objects.get(repository=LIB)
        assert failed.status == RepoScanHistory.ScanStatus.FAILED
        assert failed.completed_at is not None
        assert completed.status == RepoScanHistory.ScanStatus.COMPLETED
        assert scan.scanned_repositories == 2
        assert scan.total_findings == 1


class TestFindings:
    def test_finding_is_saved_with_every_field(self, scan):
        run_scan(scan, repos=[repo(APP)], results={APP: [th_finding()]})

        saved = Finding.objects.get()
        assert saved.scan == scan
        assert saved.repository == APP
        assert saved.type == "AWS"
        assert saved.value == "AKIAEXAMPLEEXAMPLE00"
        assert saved.description == "AWS access key"
        assert saved.file == "config/settings.py"
        assert saved.line == 12
        assert saved.email == "Dev One <dev@acme.test>"
        assert saved.commit_hash == "a" * 40
        assert saved.commit_url == f"{APP}/commit/{'a' * 40}"
        assert saved.validated is False
        assert scan.total_findings == 1
        assert scan.ignored_findings == 0

    def test_ignored_type_is_not_saved(self, scan):
        IgnoreFindingType.objects.create(type="AWS")
        findings = [th_finding(type="AWS"), th_finding(type="Github")]

        run_scan(scan, repos=[repo(APP)], results={APP: findings})

        assert list(Finding.objects.values_list("type", flat=True)) == ["Github"]
        assert scan.total_findings == 1
        assert scan.ignored_findings == 1

    def test_ignored_author_domain_is_not_saved(self, scan):
        IgnoreFindingDomain.objects.create(domain="acme.test")
        findings = [
            th_finding(author="Dev One <dev@ACME.test>"),
            th_finding(author="Other <other@elsewhere.test>"),
        ]

        run_scan(scan, repos=[repo(APP)], results={APP: findings})

        assert list(Finding.objects.values_list("email", flat=True)) == [
            "Other <other@elsewhere.test>"
        ]
        assert scan.ignored_findings == 1

    def test_ignore_rules_match_exactly(self, scan):
        IgnoreFindingType.objects.create(type="AWS")
        IgnoreFindingDomain.objects.create(domain="acme.test")
        findings = [
            th_finding(type="AWSSessionKey", author="Dev <dev@notacme.test>"),
            th_finding(type="aws", author="Dev <dev@sub.acme.test>"),
        ]

        run_scan(scan, repos=[repo(APP)], results={APP: findings})

        assert Finding.objects.count() == 2

    def test_verified_only_setting_reaches_trufflehog(self, scan, system_settings):
        system_settings.verified_only = False
        system_settings.save()

        _, trufflehog = run_scan(scan, repos=[repo(APP)])

        assert trufflehog.calls == [(APP, False)]

    def test_verified_only_is_the_default(self, scan):
        _, trufflehog = run_scan(scan, repos=[repo(APP)])

        assert trufflehog.calls == [(APP, True)]

    def test_finding_without_an_author_does_not_fail_the_scan(self, scan):
        findings = [th_finding(author=None), th_finding(value="second-secret")]

        run_scan(scan, repos=[repo(APP)], results={APP: findings})

        assert Finding.objects.filter(value="second-secret").exists()
        assert scan.total_findings == 2

    def test_finding_without_an_author_is_still_saved(self, scan):
        """A leaked secret matters even when TruffleHog has no author for it."""
        run_scan(scan, repos=[repo(APP)], results={APP: [th_finding(author=None)]})

        saved = Finding.objects.get()
        assert saved.email == ""
        assert saved.value == "AKIAEXAMPLEEXAMPLE00"

    def test_finding_without_an_author_is_not_hidden_by_a_domain_rule(self, scan):
        IgnoreFindingDomain.objects.create(domain="acme.test")

        run_scan(scan, repos=[repo(APP)], results={APP: [th_finding(author=None)]})

        assert Finding.objects.count() == 1
        assert scan.ignored_findings == 0

    def test_finding_without_an_author_still_honours_a_type_rule(self, scan):
        IgnoreFindingType.objects.create(type="AWS")

        run_scan(scan, repos=[repo(APP)], results={APP: [th_finding(author=None)]})

        assert Finding.objects.count() == 0
        assert scan.ignored_findings == 1

    def test_finding_without_any_git_metadata_is_saved(self, scan):
        """Matches what TruffleHogClient returns when SourceMetadata is absent."""
        bare = {
            "repository": None,
            "commit": None,
            "file": None,
            "line": None,
            "author": None,
            "type": "AWS",
            "description": None,
            "value": "AKIAEXAMPLEEXAMPLE00",
        }

        run_scan(scan, repos=[repo(APP)], results={APP: [bare]})

        saved = Finding.objects.get()
        assert saved.repository == APP  # falls back to the repository being scanned
        assert saved.value == "AKIAEXAMPLEEXAMPLE00"
        assert saved.file == ""
        assert saved.line is None
        assert saved.email == ""
        assert saved.commit_hash == ""
        assert saved.commit_url is None  # no link is better than a broken one
        assert saved.description == ""

    def test_bare_email_is_not_matched_by_a_domain_rule(self, scan):
        """B4 (pinned, open question): extract_domain only understands
        `Name <user@domain>`. A bare `user@domain` yields no domain, so an
        ignore rule for that domain does not apply. Confirm what TruffleHog
        emits before changing this."""
        IgnoreFindingDomain.objects.create(domain="acme.test")

        run_scan(scan, repos=[repo(APP)], results={APP: [th_finding(author="dev@acme.test")]})

        assert Finding.objects.count() == 1


class TestExtractDomain:
    @pytest.mark.parametrize(
        "author, domain",
        [
            ("Dev One <dev@acme.test>", "acme.test"),
            ("Dev One <dev@ACME.Test>", "acme.test"),
            ("<dev@acme.test>", "acme.test"),
            ("Dev One <dev+tag@mail.acme.test>", "mail.acme.test"),
            ("dev@acme.test", ""),  # B4, see above
            ("Dev One", ""),
            ("", ""),
            (None, ""),
        ],
    )
    def test_extracts_the_lowercased_domain(self, author, domain):
        assert ScanOrchestrator.extract_domain(author) == domain
