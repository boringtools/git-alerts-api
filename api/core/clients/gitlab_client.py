"""Lists the public projects of a GitLab group or of a whole GitLab instance.

Works against gitlab.com and against self-hosted GitLab. Only public projects
are listed, so no token is needed. A token, when given, raises the gitlab.com
rate limit and is sent to gitlab.com only.

A self-hosted host is chosen by the user and its answers are not trusted: every
request goes through SafeHttpClient, and a project is only scanned when its URL
is an https URL on the same host.
"""
import json
import re
import time
from logging import getLogger
from urllib.parse import quote, urlsplit

from core.clients.safe_http import (
    FetchError,
    SafeHttpClient,
    UnsafeUrlError,
    normalize_hostname,
)

logger = getLogger(__name__)

GITLAB_COM = "gitlab.com"

# One path segment of a group or project: letters, digits, `_`, `-` and `.`,
# not starting with `-` or `.`.
_SEGMENT = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
_PATH_RE = re.compile(rf"^{_SEGMENT}(?:/{_SEGMENT})*$")
_MAX_PATH_LENGTH = 255

# GitLab refuses a search shorter than three characters.
_MIN_SEARCH_LENGTH = 3
_MAX_SEARCH_LENGTH = 100


class GitLabError(Exception):
    """Raised when the GitLab API could not be used"""


class GitLabAuthError(GitLabError):
    """Raised when gitlab.com rejects the configured token"""


class GitLabNotFoundError(GitLabError):
    """Raised when the group does not exist or is not public"""


def parse_group_target(value: str) -> tuple[str, str]:
    """Split a group scan value into (host, group path)

    `group/subgroup` means a group on gitlab.com. A self-hosted group is given
    as a URL: `https://gitlab.example.com/group/subgroup`.

    Raises:
        ValueError: the value is neither of the two forms
    """
    value = (value or "").strip()

    if "://" in value:
        try:
            parts = urlsplit(value)
            port = parts.port
        except ValueError:
            raise ValueError("not a valid URL")

        if parts.scheme.lower() != "https":
            raise ValueError("only https URLs are accepted")
        if parts.username or parts.password or port not in (None, 443):
            raise ValueError("the URL must not carry credentials or a port")
        if parts.query or parts.fragment:
            raise ValueError("the URL must not carry a query or a fragment")

        host = normalize_hostname(parts.hostname or "")
        path = parts.path
    else:
        host = GITLAB_COM
        path = value

    # Accept what a browser shows: `/groups/<path>` and a trailing `/-/...`.
    path = path.split("/-/", 1)[0].strip("/")
    if path.startswith("groups/"):
        path = path[len("groups/"):]

    if not path or len(path) > _MAX_PATH_LENGTH or not _PATH_RE.match(path):
        raise ValueError("not a valid group path")

    return host, path


def parse_project_search(value: str) -> tuple[str, str]:
    """Split a project search value into (kind, term)

    `topic:<name>` lists the projects carrying that topic. Anything else is
    matched against project names, paths and descriptions.

    Raises:
        ValueError: the term is shorter than GitLab accepts, too long, or not plain text
    """
    term = " ".join((value or "").split())
    kind = "search"
    if term.lower().startswith("topic:"):
        kind = "topic"
        term = term[len("topic:"):].strip()

    if not _MIN_SEARCH_LENGTH <= len(term) <= _MAX_SEARCH_LENGTH or not term.isprintable():
        raise ValueError("not a valid search term")

    return kind, term


def format_project_search(kind: str, term: str) -> str:
    """The stored form of a project search value"""
    return f"topic:{term}" if kind == "topic" else term


def format_group_target(host: str, path: str) -> str:
    """The stored form of a group scan value"""
    return path if host == GITLAB_COM else f"https://{host}/{path}"


class GitLabClient:
    """Reads public projects from the GitLab REST API (v4)"""

    per_page = 100
    max_response_bytes = 20 * 1024 * 1024

    # Waits for a rate limit are capped, and a request is retried this often.
    max_retries = 3
    max_wait_seconds = 60

    def __init__(self, host: str = GITLAB_COM, token: str = None, http_client=None):
        self.host = normalize_hostname(host)
        # The token belongs to gitlab.com. It is never sent to another host.
        self.token = token if (token and self.host == GITLAB_COM) else None
        self.http = http_client or SafeHttpClient(timeout=20, total_timeout=90)

    def get_group_projects(self, group_path: str, limit: int) -> list[dict]:
        """Public projects of a group and all of its subgroups

        Projects only shared with the group are left out: they belong to
        someone else.

        Raises:
            GitLabNotFoundError: no such public group
        """
        if not _PATH_RE.match(group_path or ""):
            raise GitLabError("not a valid group path")

        group = quote(group_path, safe="")
        projects = self._get_pages(
            f"groups/{group}/projects?include_subgroups=true&with_shared=false"
            f"&visibility=public&simple=true&order_by=id&sort=asc",
            limit,
        )

        logger.info(
            f"event=gitlab_group_projects_fetched host={self.host} group={group_path} "
            f"project_count={len(projects)}"
        )
        return projects[:limit]

    def search_projects(self, query: str, limit: int) -> list[dict]:
        """Public projects matching a search term or a topic, newest first

        Raises:
            GitLabError: the query is not a valid search term
        """
        try:
            kind, term = parse_project_search(query)
        except ValueError as e:
            raise GitLabError(str(e)) from e

        projects = self._get_pages(
            f"projects?{kind}={quote(term, safe='')}"
            f"&visibility=public&simple=true&order_by=id&sort=desc",
            limit,
        )

        logger.info(
            f"event=gitlab_project_search_fetched host={self.host} kind={kind} "
            f"project_count={len(projects)}"
        )
        return projects

    def _get_pages(self, path_and_query: str, limit: int) -> list[dict]:
        """Read numbered pages until a short one or the limit"""
        projects = []
        page = 1

        while len(projects) < limit:
            batch = self._get_list(f"{path_and_query}&per_page={self.per_page}&page={page}")
            projects.extend(batch)
            if len(batch) < self.per_page:
                break
            page += 1

        return projects[:limit]

    def get_public_projects(self, limit: int) -> list[dict]:
        """Every public project of the instance, oldest first"""
        projects = []
        last_id = None

        while len(projects) < limit:
            query = (
                f"projects?visibility=public&simple=true&order_by=id&sort=asc"
                f"&pagination=keyset&per_page={self.per_page}"
            )
            if last_id is not None:
                query += f"&id_after={last_id}"

            batch = self._get_list(query)
            projects.extend(batch)
            if len(batch) < self.per_page:
                break

            # The next page starts after the last id of this one. An answer
            # that does not move forward would never end, so it stops here.
            next_id = batch[-1].get("id")
            if not isinstance(next_id, int) or (last_id is not None and next_id <= last_id):
                logger.warning(f"event=gitlab_paging_stopped host={self.host}")
                break
            last_id = next_id

        logger.info(
            f"event=gitlab_public_projects_fetched host={self.host} "
            f"project_count={len(projects)}"
        )
        return projects[:limit]

    def repository_url(self, project: dict):
        """The project's https URL on this host, or None when it cannot be trusted

        The URL comes from the API answer. It is given to `trufflehog git`, so
        anything that is not a plain https project URL on this host is refused:
        another host, another scheme (`file://`), credentials, a port.
        """
        web_url = project.get("web_url") if isinstance(project, dict) else None
        if not isinstance(web_url, str):
            return None

        try:
            parts = urlsplit(web_url)
            port = parts.port
        except ValueError:
            return None

        if (
            parts.scheme != "https"
            or (parts.hostname or "").lower() != self.host
            or parts.username
            or parts.password
            or port not in (None, 443)
            or parts.query
            or parts.fragment
        ):
            return None

        path = parts.path.strip("/")
        if len(path) > _MAX_PATH_LENGTH or "/" not in path or not _PATH_RE.match(path):
            return None

        return f"https://{self.host}/{path}"

    def _get_list(self, path_and_query: str) -> list[dict]:
        data = self._get(path_and_query)
        if not isinstance(data, list):
            raise GitLabError(f"{self.host} gave an unexpected answer")
        return [item for item in data if isinstance(item, dict)]

    def _get(self, path_and_query: str):
        """GET one API path and return the decoded JSON"""
        url = f"https://{self.host}/api/v4/{path_and_query}"
        headers = {"Accept": "application/json", "User-Agent": "GitAlerts/1.0"}
        if self.token:
            headers["PRIVATE-TOKEN"] = self.token

        response = None
        for attempt in range(self.max_retries + 1):
            try:
                response = self.http.get(
                    url,
                    self.max_response_bytes,
                    # The API is on one host. A redirect anywhere else is refused.
                    host_allowed=lambda candidate: candidate == self.host,
                    headers=headers,
                )
            except (FetchError, UnsafeUrlError) as e:
                raise GitLabError(f"could not reach the GitLab API on {self.host}: {e}") from e

            if response.status != 429 or attempt == self.max_retries:
                break

            wait = self._retry_after(response)
            logger.warning(
                f"event=gitlab_rate_limit_hit host={self.host} sleeping_seconds={wait}"
            )
            time.sleep(wait)

        if response.status == 401:
            if self.token:
                raise GitLabAuthError("Invalid GitLab token")
            raise GitLabError(f"{self.host} does not allow anonymous API access")
        if response.status == 404:
            raise GitLabNotFoundError(f"not found on {self.host}, or not public")
        if response.status == 429:
            raise GitLabError(f"{self.host} is rate limiting requests")
        if response.status != 200:
            raise GitLabError(f"{self.host} answered with status {response.status}")

        try:
            return json.loads(response.body)
        except ValueError:
            # A host that is not GitLab answers its own HTML page here.
            raise GitLabError(f"{self.host} did not answer like a GitLab API")

    def _retry_after(self, response) -> int:
        try:
            wait = int(response.headers.get("retry-after", ""))
        except ValueError:
            wait = 30
        return max(1, min(wait, self.max_wait_seconds))
