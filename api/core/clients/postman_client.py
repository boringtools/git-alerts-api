"""Finds public Postman workspaces through the Postman API.

Only the documented search endpoint of api.postman.com is used. The host is
fixed, so no request goes anywhere a user or a search result names. Reading
the content of a workspace is left to TruffleHog's Postman source.

Workspace names in the results are written by whoever owns the workspace.
They are untrusted text and are only ever stored and displayed.
"""
import re
from logging import getLogger

import requests

logger = getLogger(__name__)

API_URL = "https://api.postman.com"
PAGE_SIZE = 25

_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_UUID_RE = re.compile(rf"^{_UUID}$")
# A workspace link that carries the id, such as https://go.postman.co/workspace/<id>.
_URL_RE = re.compile(
    rf"^https://(?:go\.postman\.co|www\.postman\.com|[a-z0-9-]+\.postman\.co)/"
    rf"(?:[^\s?#]*/)?({_UUID})(?:[/?#][^\s]*)?$"
)
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]")


class PostmanError(Exception):
    """Raised when the Postman API could not answer"""


class PostmanAuthError(PostmanError):
    """Raised when the Postman API key is refused"""


def parse_workspace_target(value: str) -> str:
    """Return the workspace id from an id or a link that contains one

    Raises:
        ValueError: the value is neither. A public workspace link with only a
            name in it (postman.com/<team>/<name>) does not carry the id.
    """
    text = (value or "").strip().lower()
    if _UUID_RE.match(text):
        return text
    match = _URL_RE.match(text)
    if match:
        return match.group(1)
    raise ValueError("not a Postman workspace id")


def parse_search_term(value: str) -> str:
    """Return the search term, trimmed, or raise ValueError"""
    term = " ".join((value or "").split())
    if not 2 <= len(term) <= 100 or _CONTROL_RE.search(value or ""):
        raise ValueError("the search term must be 2 to 100 characters")
    return term


def workspace_url(workspace_id: str) -> str:
    """The web address of a workspace"""
    return f"https://go.postman.co/workspace/{workspace_id}"


class PostmanClient:
    """Postman API client. The key is sent to api.postman.com only."""

    def __init__(self, token: str, timeout: int = 20):
        self.token = token
        self.timeout = timeout

    def search_public_workspaces(self, term: str, limit: int) -> list[dict]:
        """Public workspaces of other teams that match the term

        Returns:
            Up to `limit` dicts with `id` and `name`, best match first, each
            workspace once.

        Raises:
            PostmanAuthError: the key was refused
            PostmanError: the API failed. A failed search is never returned
                as "no workspaces".
        """
        body = {
            "elementType": "workspaces",
            "q": term,
            "ownership": "external",
            "filters": {"$and": [{"visibility": {"$eq": "public"}}]},
        }

        workspaces = []
        seen = set()
        cursor = None

        while len(workspaces) < limit:
            params = {"limit": PAGE_SIZE}
            if cursor:
                params["cursor"] = cursor

            data = self._post("/search", params, body)

            rows = data.get("data")
            if not isinstance(rows, list) or not rows:
                break

            for row in rows:
                workspace_id = str((row or {}).get("id") or "").lower()
                # An id is used to build a command argument and a URL, so
                # anything that is not a plain id is dropped.
                if not _UUID_RE.match(workspace_id) or workspace_id in seen:
                    continue
                seen.add(workspace_id)
                workspaces.append({"id": workspace_id, "name": str(row.get("name") or "")})
                if len(workspaces) >= limit:
                    break

            meta = data.get("meta") if isinstance(data.get("meta"), dict) else {}
            next_cursor = meta.get("nextCursor")
            if not next_cursor or next_cursor == cursor:
                break
            cursor = next_cursor

        logger.info(f"event=postman_search_completed workspaces_count={len(workspaces)}")
        return workspaces

    def _post(self, path: str, params: dict, body: dict) -> dict:
        try:
            response = requests.post(
                f"{API_URL}{path}",
                params=params,
                json=body,
                headers={"X-Api-Key": self.token},
                timeout=self.timeout,
                allow_redirects=False,
            )
        except requests.RequestException as e:
            # The exception text can hold the request, so only its type is kept.
            raise PostmanError(f"Postman API request failed: {type(e).__name__}") from None

        if response.status_code in (401, 403):
            raise PostmanAuthError("Postman API key is invalid or lacks access")
        if response.status_code == 429:
            raise PostmanError("Postman API rate limit reached")
        if response.status_code != 200:
            raise PostmanError(f"Postman API error: {response.status_code}")

        try:
            data = response.json()
        except ValueError:
            raise PostmanError("Postman API returned a response that is not JSON") from None
        if not isinstance(data, dict):
            raise PostmanError("Postman API returned an unexpected response")
        return data
