"""Collects the JavaScript a website serves, for secret scanning.

Given a hostname, the collector fetches the home page, reads the script URLs
from its HTML, and downloads the page, the first-party scripts and their source
maps into a directory. Nothing is executed: the files are only written to disk
for TruffleHog to read.

Scripts on other domains (analytics, public CDNs) are not fetched. A key found
in a third-party library does not belong to the target, and the target's owner
did not ask those hosts to be scanned.
"""
import os
import re
import time
from dataclasses import dataclass, field
from html.parser import HTMLParser
from logging import getLogger
from urllib.parse import urldefrag, urljoin, urlsplit

from core.clients.safe_http import (
    FetchError,
    SafeHttpClient,
    UnsafeUrlError,
    normalize_hostname,
)

logger = getLogger(__name__)

MB = 1024 * 1024

_SOURCE_MAP_COMMENT_RE = re.compile(rb"//[#@]\s?sourceMappingURL=([^\s'\"]+)")


class JsCollectError(Exception):
    """Raised when the target's page could not be fetched, so nothing was collected"""


@dataclass
class CollectedFile:
    url: str
    path: str
    kind: str  # "page", "script" or "sourcemap"


@dataclass
class JsCollection:
    origin: str
    files: list = field(default_factory=list)
    discovered: int = 0
    skipped: int = 0
    failed: int = 0
    total_bytes: int = 0
    # True when the page was already collected earlier in the same scan.
    duplicate: bool = False


class _ScriptLinkParser(HTMLParser):
    """Pulls script URLs and the <base> URL out of an HTML page"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.urls = []
        self.base = None

    def handle_starttag(self, tag, attrs):
        attributes = {name.lower(): (value or "").strip() for name, value in attrs}

        if tag == "base":
            if attributes.get("href") and self.base is None:
                self.base = attributes["href"]

        elif tag == "script":
            if attributes.get("src"):
                self.urls.append(attributes["src"])

        elif tag == "link" and attributes.get("href"):
            rel = set(attributes.get("rel", "").lower().split())
            is_script_hint = (
                rel & {"preload", "prefetch"}
                and attributes.get("as", "").lower() == "script"
            )
            if "modulepreload" in rel or is_script_hint:
                self.urls.append(attributes["href"])


class JsBundleCollector:
    """Downloads a site's page, first-party scripts and source maps"""

    max_scripts = 200
    max_page_bytes = 5 * MB
    max_script_bytes = 15 * MB
    max_map_bytes = 40 * MB
    max_total_bytes = 400 * MB

    # Pause before every request after the first one, to stay polite.
    request_delay = 0.2

    # When a script does not name its source map, also try `<script url>.map`.
    probe_source_maps = True

    def __init__(self, http_client=None):
        self.http = http_client or SafeHttpClient()

    def collect(
        self, hostname: str, dest_dir: str, scope_host: str = None, seen_urls: set = None
    ) -> JsCollection:
        """Download what the site serves into dest_dir

        Args:
            hostname: the site to collect from, for example `app.example.com`
            dest_dir: an existing, empty directory to write the files to
            scope_host: the host whose sub-domains count as first-party.
                Defaults to `hostname`. A domain scan passes the domain, so a
                sub-domain may redirect to, or load scripts from, its siblings.
            seen_urls: URLs already collected in this scan. When given, a page
                or script in the set is not downloaded again, and every URL
                downloaded here is added to it.

        Returns:
            The files written, with the URL each one came from

        Raises:
            JsCollectError: the page itself could not be fetched
        """
        try:
            host = normalize_hostname(hostname)
        except ValueError as e:
            raise JsCollectError(f"invalid hostname: {e}") from e

        try:
            in_scope = self._scope_check(normalize_hostname(scope_host or host))
        except ValueError as e:
            raise JsCollectError(f"invalid scope host: {e}") from e
        page_url = f"https://{host}/"

        logger.info(f"event=js_collect_started host={host}")

        try:
            page = self.http.get(page_url, self.max_page_bytes, host_allowed=in_scope)
        except (FetchError, UnsafeUrlError) as e:
            raise JsCollectError(f"could not fetch {page_url}: {e}") from e

        if page.status != 200:
            raise JsCollectError(f"{page_url} answered with status {page.status}")

        collection = JsCollection(origin=f"https://{urlsplit(page.url).hostname}")

        # Many hosts of one domain redirect to the same page.
        if seen_urls is not None:
            if page.url in seen_urls:
                collection.duplicate = True
                logger.info(f"event=js_collect_duplicate host={host} page={page.url}")
                return collection
            seen_urls.add(page.url)

        self._save(collection, dest_dir, "0000.html", page.url, page.body, "page")

        script_urls = self._script_urls(page)
        collection.discovered = 1 + len(script_urls)

        index = 0
        for url in script_urls:
            if not in_scope((urlsplit(url).hostname or "").lower()):
                collection.skipped += 1
                continue

            if index >= self.max_scripts or collection.total_bytes >= self.max_total_bytes:
                collection.skipped += 1
                continue

            if seen_urls is not None:
                if url in seen_urls:
                    collection.skipped += 1
                    continue
                seen_urls.add(url)

            index += 1
            name = f"{index:04d}.js"

            time.sleep(self.request_delay)
            try:
                script = self.http.get(url, self.max_script_bytes, host_allowed=in_scope)
            except (FetchError, UnsafeUrlError) as e:
                collection.failed += 1
                logger.warning(f"event=js_collect_script_failed url={url} error={e}")
                continue

            if script.status != 200:
                collection.failed += 1
                logger.warning(
                    f"event=js_collect_script_failed url={url} status={script.status}"
                )
                continue

            self._save(collection, dest_dir, name, script.url, script.body, "script")
            self._collect_source_map(collection, dest_dir, name, script, in_scope)

        logger.info(
            f"event=js_collect_completed host={host} files={len(collection.files)} "
            f"discovered={collection.discovered} skipped={collection.skipped} "
            f"failed={collection.failed} bytes={collection.total_bytes}"
        )
        return collection

    @staticmethod
    def _scope_check(host: str):
        """The target itself and its subdomains are in scope. `www.` is not a boundary."""
        base = host[4:] if host.startswith("www.") else host

        def in_scope(candidate: str) -> bool:
            return candidate == base or candidate.endswith(f".{base}")

        return in_scope

    @staticmethod
    def _script_urls(page) -> list[str]:
        """Absolute https script URLs named by the page, in order, without repeats"""
        parser = _ScriptLinkParser()
        try:
            parser.feed(page.body.decode("utf-8", errors="replace"))
            parser.close()
        except Exception as e:
            # A broken page still gives the URLs found before the error.
            logger.warning(f"event=js_collect_html_parse_error url={page.url} error={e}")

        try:
            base_url = urljoin(page.url, parser.base) if parser.base else page.url
        except ValueError:
            base_url = page.url

        urls = []
        for raw in parser.urls:
            try:
                absolute = urldefrag(urljoin(base_url, raw)).url
                scheme = urlsplit(absolute).scheme
            except ValueError:
                continue

            if scheme == "https" and absolute not in urls:
                urls.append(absolute)

        return urls

    def _collect_source_map(self, collection, dest_dir, script_name, script, in_scope):
        """Download the script's source map, if it has one"""
        if collection.total_bytes >= self.max_total_bytes:
            return

        declared = (
            script.headers.get("sourcemap")
            or script.headers.get("x-sourcemap")
            or self._declared_source_map(script.body)
        )

        # An inline map is already inside the script that was saved.
        if declared.lower().startswith("data:"):
            return

        try:
            if declared:
                map_url = urldefrag(urljoin(script.url, declared)).url
            elif self.probe_source_maps:
                parts = urlsplit(script.url)
                map_url = f"{parts.scheme}://{parts.netloc}{parts.path}.map"
            else:
                return
        except ValueError:
            return

        time.sleep(self.request_delay)
        try:
            source_map = self.http.get(map_url, self.max_map_bytes, host_allowed=in_scope)
        except (FetchError, UnsafeUrlError):
            # No source map is the normal case, not a failure of the scan.
            return

        # A single-page app answers 200 with its HTML for any path, so the
        # status alone does not prove this is a source map.
        if source_map.status != 200 or not self._looks_like_source_map(source_map.body):
            return

        self._save(
            collection,
            dest_dir,
            f"{script_name}.map",
            source_map.url,
            source_map.body,
            "sourcemap",
        )

    @staticmethod
    def _declared_source_map(body: bytes) -> str:
        """The URL in the script's trailing sourceMappingURL comment, if any"""
        matches = _SOURCE_MAP_COMMENT_RE.findall(body[-4096:])
        if not matches:
            return ""
        return matches[-1].decode("utf-8", errors="replace")

    @staticmethod
    def _looks_like_source_map(body: bytes) -> bool:
        return b'"mappings"' in body or b'"sources"' in body

    @staticmethod
    def _save(collection, dest_dir, name, url, body, kind):
        """Write one file. The name is generated here, never taken from the URL."""
        path = os.path.join(dest_dir, name)
        with open(path, "wb") as handle:
            handle.write(body)

        collection.total_bytes += len(body)
        collection.files.append(CollectedFile(url=url, path=path, kind=kind))
