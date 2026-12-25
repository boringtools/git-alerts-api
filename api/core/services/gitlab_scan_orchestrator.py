from logging import getLogger

from core.clients.gitlab_client import parse_group_target
from core.services.scan_orchestrator import ScanOrchestrator
from scans.models import Scan

logger = getLogger(__name__)


class GitLabScanOrchestrator(ScanOrchestrator):
    """Runs a GitLab scan: list public projects, then scan each one like a GitHub repository

    Only the first step differs from a GitHub scan. The skip window, the ignore
    lists and how findings are saved are the ones in ScanOrchestrator.
    """

    # Projects scanned in one scan. A group or instance with more is cut here.
    max_group_projects = 5000
    max_instance_projects = 2000
    max_search_projects = 500

    def __init__(self, scan: Scan, gitlab_client, trufflehog_client):
        super().__init__(scan, github_client=None, trufflehog_client=trufflehog_client)
        self.gitlab_client = gitlab_client

    def handle_scan(self):
        """List the projects, keep the ones with a trusted URL, scan them"""
        if self.scan.type == Scan.ScanTypes.GITLAB_GROUP:
            _, group_path = parse_group_target(self.scan.value)
            projects = self.gitlab_client.get_group_projects(
                group_path, limit=self.max_group_projects
            )

        elif self.scan.type == Scan.ScanTypes.GITLAB_INSTANCE:
            projects = self.gitlab_client.get_public_projects(
                limit=self.max_instance_projects
            )

        elif self.scan.type == Scan.ScanTypes.GITLAB_SEARCH_PROJECTS:
            projects = self.gitlab_client.search_projects(
                self.scan.value, limit=self.max_search_projects
            )

        else:
            raise ValueError(f"Unsupported scan type: {self.scan.type}")

        unique_repos_to_scan = set()
        refused = 0
        for project in projects:
            repo_url = self.gitlab_client.repository_url(project)
            if repo_url:
                unique_repos_to_scan.add(repo_url)
            else:
                refused += 1

        logger.info(
            f"event=gitlab_scan_projects_fetched scan_id={self.scan.id} "
            f"project_count={len(projects)} refused_urls={refused}"
        )

        self.scan_repositories(unique_repos_to_scan)

    @staticmethod
    def commit_url(repo_url: str, commit: str) -> str:
        """Web URL of a commit in a GitLab project"""
        return f"{repo_url}/-/commit/{commit}"
