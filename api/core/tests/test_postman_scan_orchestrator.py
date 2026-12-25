"""Postman scan: which workspaces are scanned and what is saved as findings.
Postman and TruffleHog are replaced by fakes."""
import pytest

from core.clients.postman_client import PostmanAuthError
from core.clients.trufflehog_client import TruffleHogError
from core.models import SystemSettings
from core.services.postman_scan_orchestrator import (
    PostmanScanError,
    PostmanScanOrchestrator,
)
from findings.models import Finding, IgnoreFindingType
from scans.models import Scan

pytestmark = pytest.mark.django_db

KEY = "PMAK-example-key-0123456789"
ID_1 = "11111111-1111-4111-8111-111111111111"
ID_2 = "22222222-2222-4222-8222-222222222222"


def finding(**overrides):
    data = {
        "link": "https://go.postman.co/request/123-abc",
        "workspace_name": "Acme Public",
        "location": "request header",
        "type": "Stripe",
        "description": "Stripe secret key",
        "value": "sk_live_example",
    }
    data.update(overrides)
    return data


class FakePostman:
    def __init__(self, ids=(), error=None):
        self.ids = list(ids)
        self.error = error
        self.calls = []

    def search_public_workspaces(self, term, limit):
        self.calls.append((term, limit))
        if self.error:
            raise self.error
        return [{"id": item, "name": "x"} for item in self.ids]


class FakeTruffleHog:
    """`results` maps a workspace id to its findings or to an error."""

    def __init__(self, results=None):
        self.results = results or {}
        self.calls = []

    def scan_postman_workspace(self, workspace_id, token, only_verified):
        self.calls.append((workspace_id, token, only_verified))
        result = self.results.get(workspace_id, [])
        if isinstance(result, Exception):
            raise result
        return list(result)


def run(scan, postman=None, trufflehog=None):
    postman = postman or FakePostman()
    trufflehog = trufflehog or FakeTruffleHog()
    PostmanScanOrchestrator(
        scan=scan, postman_client=postman, trufflehog_client=trufflehog, token=KEY
    ).run()
    scan.refresh_from_db()
    return postman, trufflehog


@pytest.fixture
def workspace_scan(user, make_scan):
    return make_scan(user, type=Scan.ScanTypes.POSTMAN_WORKSPACE, value=ID_1)


@pytest.fixture
def search_scan(user, make_scan):
    return make_scan(user, type=Scan.ScanTypes.POSTMAN_SEARCH, value="acme")


class TestWorkspaceScan:
    def test_scans_the_named_workspace_without_a_search(self, workspace_scan):
        postman, trufflehog = run(
            workspace_scan, trufflehog=FakeTruffleHog({ID_1: [finding()]})
        )

        assert postman.calls == []
        assert trufflehog.calls == [(ID_1, KEY, True)]
        assert workspace_scan.total_repositories == 1
        assert workspace_scan.scanned_repositories == 1
        assert workspace_scan.ignored_repositories == 0
        assert workspace_scan.total_findings == 1

        saved = Finding.objects.get()
        assert saved.kind == Finding.Kind.SECRET
        assert saved.severity == ""
        assert saved.repository == f"https://go.postman.co/workspace/{ID_1}"
        assert saved.file == "https://go.postman.co/request/123-abc"
        assert saved.type == "Stripe"
        assert saved.value == "sk_live_example"
        assert saved.description == (
            "Stripe secret key | Workspace: Acme Public | Found in: request header"
        )
        assert saved.email == "" and saved.commit_hash == "" and saved.commit_url is None
        assert KEY not in str(Finding.objects.values().get())

    def test_unverified_setting_is_passed_on(self, workspace_scan):
        settings = SystemSettings.get_settings()
        settings.verified_only = False
        settings.save()

        _, trufflehog = run(workspace_scan)

        assert trufflehog.calls == [(ID_1, KEY, False)]

    def test_unreadable_workspace_fails_the_scan(self, workspace_scan):
        trufflehog = FakeTruffleHog({ID_1: TruffleHogError("could not read")})

        with pytest.raises(PostmanScanError, match="could be read"):
            run(workspace_scan, trufflehog=trufflehog)

        workspace_scan.refresh_from_db()
        assert workspace_scan.scanned_repositories == 0
        assert workspace_scan.ignored_repositories == 1

    def test_other_scan_types_are_refused(self, user, make_scan):
        scan = make_scan(user, type=Scan.ScanTypes.ORG_REPOS, value="acme")

        with pytest.raises(ValueError, match="Unsupported"):
            run(scan)


class TestSearchScan:
    def test_scans_each_workspace_found(self, search_scan):
        postman, trufflehog = run(
            search_scan,
            postman=FakePostman([ID_1, ID_2]),
            trufflehog=FakeTruffleHog({ID_2: [finding()]}),
        )

        assert postman.calls == [("acme", 50)]
        assert [call[0] for call in trufflehog.calls] == [ID_1, ID_2]
        assert search_scan.total_repositories == 2
        assert search_scan.scanned_repositories == 2
        assert Finding.objects.get().repository == f"https://go.postman.co/workspace/{ID_2}"

    def test_no_workspaces_is_a_completed_scan(self, search_scan):
        _, trufflehog = run(search_scan)

        assert trufflehog.calls == []
        assert search_scan.total_repositories == 0

    def test_one_unreadable_workspace_is_counted_and_the_rest_scanned(self, search_scan):
        run(
            search_scan,
            postman=FakePostman([ID_1, ID_2]),
            trufflehog=FakeTruffleHog({ID_1: TruffleHogError("timed out"), ID_2: [finding()]}),
        )

        assert search_scan.scanned_repositories == 1
        assert search_scan.ignored_repositories == 1
        assert search_scan.total_findings == 1

    def test_every_workspace_unreadable_fails_the_scan(self, search_scan):
        error = TruffleHogError("could not read")

        with pytest.raises(PostmanScanError):
            run(
                search_scan,
                postman=FakePostman([ID_1, ID_2]),
                trufflehog=FakeTruffleHog({ID_1: error, ID_2: error}),
            )

    def test_search_failure_fails_the_scan(self, search_scan):
        with pytest.raises(PostmanAuthError):
            run(search_scan, postman=FakePostman(error=PostmanAuthError("refused")))

        assert Finding.objects.count() == 0

    def test_same_secret_in_two_workspaces_is_saved_once(self, search_scan):
        run(
            search_scan,
            postman=FakePostman([ID_1, ID_2]),
            trufflehog=FakeTruffleHog({ID_1: [finding(), finding()], ID_2: [finding()]}),
        )

        assert Finding.objects.count() == 1
        assert search_scan.total_findings == 1


class TestSaving:
    def test_ignored_type_is_counted_not_saved(self, workspace_scan):
        IgnoreFindingType.objects.create(type="Stripe")

        run(workspace_scan, trufflehog=FakeTruffleHog({ID_1: [finding()]}))

        assert Finding.objects.count() == 0
        assert workspace_scan.ignored_findings == 1

    def test_finding_without_a_value_is_dropped(self, workspace_scan):
        run(workspace_scan, trufflehog=FakeTruffleHog({ID_1: [finding(value=None)]}))

        assert Finding.objects.count() == 0

    @pytest.mark.parametrize(
        "link",
        [None, "javascript:alert(1)", "https://evil.example.com/x", "https://go.postman.co/a b"],
    )
    def test_link_that_is_not_a_postman_link_falls_back_to_the_workspace(
        self, workspace_scan, link
    ):
        run(workspace_scan, trufflehog=FakeTruffleHog({ID_1: [finding(link=link)]}))

        assert Finding.objects.get().file == f"https://go.postman.co/workspace/{ID_1}"

    def test_untrusted_names_are_cleaned_and_cut(self, workspace_scan):
        run(
            workspace_scan,
            trufflehog=FakeTruffleHog(
                {
                    ID_1: [
                        finding(
                            type="Stripe\x1b[31m",
                            workspace_name="Acme\r\nevent=fake " + "x" * 500,
                            location=None,
                            description=None,
                        )
                    ]
                }
            ),
        )

        saved = Finding.objects.get()
        assert "\n" not in saved.description and "\r" not in saved.description
        assert "\x1b" not in saved.type
        assert len(saved.description) <= 512
        assert saved.description.startswith("Workspace: Acme event=fake")
