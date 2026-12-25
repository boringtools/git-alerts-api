"""JavaScript collector: which files it downloads from a site and which it
leaves alone. The HTTP client is replaced by a fake, so no request leaves the
machine; the real client is covered in test_safe_http.py."""
import os

import pytest

from core.clients.js_bundle_client import (
    JsBundleCollector,
    JsCollectError,
    _ScriptLinkParser,
)
from core.clients.safe_http import FetchError, SafeResponse, UnsafeUrlError

HOST = "app.example.com"
ORIGIN = f"https://{HOST}"
SOURCE_MAP = b'{"version":3,"sources":["src/a.ts"],"mappings":"AAAA"}'


class FakeHttp:
    """Answers from a dict of URL -> SafeResponse, Exception or (status, body, headers)."""

    def __init__(self):
        self.routes = {}
        self.calls = []

    def add(self, url, body=b"", status=200, headers=None, final_url=None):
        self.routes[url] = SafeResponse(
            url=final_url or url, status=status, headers=headers or {}, body=body
        )

    def fail(self, url, error):
        self.routes[url] = error

    def get(self, url, max_bytes, host_allowed=None):
        self.calls.append((url, max_bytes, host_allowed))
        answer = self.routes.get(url)
        if answer is None:
            return SafeResponse(url=url, status=404, headers={}, body=b"not found")
        if isinstance(answer, Exception):
            raise answer
        return answer

    @property
    def urls(self):
        return [url for url, _, _ in self.calls]


@pytest.fixture
def http():
    return FakeHttp()


@pytest.fixture
def collector(http, no_sleep):
    return JsBundleCollector(http_client=http)


def page(*tags):
    return ("<html><head>" + "".join(tags) + "</head><body></body></html>").encode()


def names(dest):
    return sorted(os.listdir(dest))


class TestPage:
    def test_uses_the_guarded_client_by_default(self):
        from core.clients.safe_http import SafeHttpClient

        assert isinstance(JsBundleCollector().http, SafeHttpClient)

    @pytest.mark.parametrize(
        "hostname", ["", "localhost", "127.0.0.1", "https://app.example.com", "a b.com"]
    )
    def test_invalid_hostname_is_refused_before_any_request(
        self, collector, http, tmp_path, hostname
    ):
        with pytest.raises(JsCollectError, match="invalid hostname"):
            collector.collect(hostname, str(tmp_path))

        assert http.calls == []

    @pytest.mark.parametrize(
        "error", [FetchError("timed out"), UnsafeUrlError("private address")]
    )
    def test_page_that_cannot_be_fetched_fails_the_collection(
        self, collector, http, tmp_path, error
    ):
        http.fail(f"{ORIGIN}/", error)

        with pytest.raises(JsCollectError, match="could not fetch"):
            collector.collect(HOST, str(tmp_path))

        assert names(tmp_path) == []

    def test_page_with_an_error_status_fails_the_collection(
        self, collector, http, tmp_path
    ):
        http.add(f"{ORIGIN}/", b"nope", status=503)

        with pytest.raises(JsCollectError, match="status 503"):
            collector.collect(HOST, str(tmp_path))

    def test_page_is_saved_and_counted(self, collector, http, tmp_path):
        http.add(f"{ORIGIN}/", page())

        result = collector.collect(HOST, str(tmp_path))

        assert names(tmp_path) == ["0000.html"]
        assert result.origin == ORIGIN
        assert result.discovered == 1
        assert result.skipped == 0
        assert result.failed == 0
        assert result.total_bytes == len(page())
        assert [(f.url, f.kind) for f in result.files] == [(f"{ORIGIN}/", "page")]

    def test_hostname_is_normalised(self, collector, http, tmp_path):
        http.add(f"{ORIGIN}/", page())

        collector.collect("  APP.Example.com. ", str(tmp_path))

        assert http.urls == [f"{ORIGIN}/"]

    def test_origin_is_where_the_page_was_finally_served_from(
        self, collector, http, tmp_path
    ):
        http.add(
            "https://example.com/",
            page('<script src="/main.js"></script>'),
            final_url="https://www.example.com/home",
        )
        http.add("https://www.example.com/main.js", b"x")

        result = collector.collect("example.com", str(tmp_path))

        assert result.origin == "https://www.example.com"
        assert "https://www.example.com/main.js" in http.urls


class TestScriptDiscovery:
    def test_finds_scripts_preloads_and_module_preloads_in_page_order(
        self, collector, http, tmp_path
    ):
        http.add(
            f"{ORIGIN}/",
            page(
                '<link rel="modulepreload" href="/assets/vendor.js">',
                '<link rel="preload" as="script" href="/assets/chunk.js">',
                '<link rel="PREFETCH" as="SCRIPT" href="/assets/lazy.js">',
                '<script type="module" src="/assets/main.js"></script>',
                '<SCRIPT SRC="relative/app.js"></SCRIPT>',
            ),
        )

        collector.collect(HOST, str(tmp_path))

        assert http.urls[1:] == [
            f"{ORIGIN}/assets/vendor.js",
            f"{ORIGIN}/assets/chunk.js",
            f"{ORIGIN}/assets/lazy.js",
            f"{ORIGIN}/assets/main.js",
            f"{ORIGIN}/relative/app.js",
        ]

    def test_ignores_tags_that_are_not_scripts(self, collector, http, tmp_path):
        http.add(
            f"{ORIGIN}/",
            page(
                '<link rel="stylesheet" href="/site.css">',
                '<link rel="preload" as="style" href="/site.css">',
                '<link rel="preload" as="script">',
                "<script>var inline = 1;</script>",
                '<script src=""></script>',
                '<img src="/logo.png">',
            ),
        )

        result = collector.collect(HOST, str(tmp_path))

        assert http.urls == [f"{ORIGIN}/"]
        assert result.discovered == 1

    def test_repeats_and_fragments_are_fetched_once(self, collector, http, tmp_path):
        http.add(
            f"{ORIGIN}/",
            page(
                '<script src="/main.js"></script>',
                '<script src="/main.js#a"></script>',
                f'<script src="{ORIGIN}/main.js"></script>',
            ),
        )
        http.add(f"{ORIGIN}/main.js", b"x")

        result = collector.collect(HOST, str(tmp_path))

        assert http.urls.count(f"{ORIGIN}/main.js") == 1
        assert result.discovered == 2

    def test_only_https_urls_are_considered(self, collector, http, tmp_path):
        http.add(
            f"{ORIGIN}/",
            page(
                f'<script src="http://{HOST}/plain.js"></script>',
                '<script src="data:text/javascript,alert(1)"></script>',
                '<script src="file:///etc/passwd"></script>',
                '<script src="javascript:void(0)"></script>',
                '<script src="//[not-a-url"></script>',
            ),
        )

        result = collector.collect(HOST, str(tmp_path))

        assert http.urls == [f"{ORIGIN}/"]
        assert result.discovered == 1

    def test_base_tag_changes_where_relative_urls_point(
        self, collector, http, tmp_path
    ):
        http.add(
            f"{ORIGIN}/",
            page(
                '<base href="/static/v2/">',
                '<base href="/ignored-second-base/">',
                '<script src="main.js"></script>',
            ),
        )

        collector.collect(HOST, str(tmp_path))

        assert f"{ORIGIN}/static/v2/main.js" in http.urls

    def test_broken_base_tag_falls_back_to_the_page_url(
        self, collector, http, tmp_path
    ):
        http.add(
            f"{ORIGIN}/",
            page('<base href="//[broken">', '<script src="main.js"></script>'),
        )

        collector.collect(HOST, str(tmp_path))

        assert f"{ORIGIN}/main.js" in http.urls

    def test_html_parser_error_keeps_the_urls_found_so_far(
        self, collector, http, tmp_path, monkeypatch
    ):
        def broken_close(self):
            raise RuntimeError("parser broke")

        monkeypatch.setattr(_ScriptLinkParser, "close", broken_close)
        http.add(f"{ORIGIN}/", page('<script src="/main.js"></script>'))

        collector.collect(HOST, str(tmp_path))

        assert f"{ORIGIN}/main.js" in http.urls

    def test_page_that_is_not_utf8_is_still_read(self, collector, http, tmp_path):
        http.add(f"{ORIGIN}/", b'\xff\xfe<script src="/main.js"></script>')

        collector.collect(HOST, str(tmp_path))

        assert f"{ORIGIN}/main.js" in http.urls


class TestScope:
    def test_third_party_scripts_are_skipped_not_fetched(
        self, collector, http, tmp_path
    ):
        http.add(
            f"{ORIGIN}/",
            page(
                '<script src="https://cdn.jsdelivr.net/npm/lib.js"></script>',
                '<script src="https://www.googletagmanager.com/gtm.js"></script>',
                '<script src="/main.js"></script>',
            ),
        )
        http.add(f"{ORIGIN}/main.js", b"x")

        result = collector.collect(HOST, str(tmp_path))

        assert [u for u in http.urls if "jsdelivr" in u or "google" in u] == []
        assert result.discovered == 4
        assert result.skipped == 2

    def test_subdomains_of_the_target_are_in_scope(self, collector, http, tmp_path):
        http.add(
            f"{ORIGIN}/",
            page(f'<script src="https://static.{HOST}/main.js"></script>'),
        )
        http.add(f"https://static.{HOST}/main.js", b"x")

        result = collector.collect(HOST, str(tmp_path))

        assert names(tmp_path) == ["0000.html", "0001.js"]
        assert result.skipped == 0

    def test_www_target_covers_sibling_subdomains(self, collector, http, tmp_path):
        http.add(
            "https://www.example.com/",
            page('<script src="https://cdn.example.com/main.js"></script>'),
        )
        http.add("https://cdn.example.com/main.js", b"x")

        result = collector.collect("www.example.com", str(tmp_path))

        assert names(tmp_path) == ["0000.html", "0001.js"]
        assert result.skipped == 0

    @pytest.mark.parametrize(
        "lookalike",
        [
            "evil-app.example.com.attacker.net",
            "notapp.example.com",
            "example.com",
            "app.example.com.evil.org",
        ],
    )
    def test_lookalike_hosts_are_out_of_scope(
        self, collector, http, tmp_path, lookalike
    ):
        http.add(
            f"{ORIGIN}/", page(f'<script src="https://{lookalike}/main.js"></script>')
        )

        result = collector.collect(HOST, str(tmp_path))

        assert http.urls == [f"{ORIGIN}/"]
        assert result.skipped == 1

    def test_every_request_carries_the_scope_check_for_redirects(
        self, collector, http, tmp_path
    ):
        http.add(f"{ORIGIN}/", page('<script src="/main.js"></script>'))
        http.add(f"{ORIGIN}/main.js", b"x")

        collector.collect(HOST, str(tmp_path))

        assert len(http.calls) == 3
        for _, _, host_allowed in http.calls:
            assert host_allowed(HOST) is True
            assert host_allowed(f"static.{HOST}") is True
            assert host_allowed("example.com") is False
            assert host_allowed("169.254.169.254") is False
            assert host_allowed("") is False


class TestScripts:
    def test_scripts_are_saved_under_generated_names(self, collector, http, tmp_path):
        http.add(
            f"{ORIGIN}/",
            page(
                '<script src="/a/../../../../etc/passwd"></script>',
                '<script src="/assets/%2e%2e%2fevil.js?v=1"></script>',
            ),
        )
        http.add(f"{ORIGIN}/etc/passwd", b"first")
        http.add(f"{ORIGIN}/assets/%2e%2e%2fevil.js?v=1", b"second")

        result = collector.collect(HOST, str(tmp_path))

        assert names(tmp_path) == ["0000.html", "0001.js", "0002.js"]
        assert (tmp_path / "0001.js").read_bytes() == b"first"
        assert (tmp_path / "0002.js").read_bytes() == b"second"
        for item in result.files:
            assert os.path.dirname(item.path) == str(tmp_path)

    def test_saved_file_keeps_the_url_it_was_served_from(
        self, collector, http, tmp_path
    ):
        http.add(f"{ORIGIN}/", page('<script src="/main.js"></script>'))
        http.add(
            f"{ORIGIN}/main.js", b"x", final_url=f"https://static.{HOST}/main.abc.js"
        )

        result = collector.collect(HOST, str(tmp_path))

        assert result.files[1].url == f"https://static.{HOST}/main.abc.js"
        assert result.files[1].kind == "script"

    def test_size_limits_are_passed_to_the_client(self, collector, http, tmp_path):
        http.add(f"{ORIGIN}/", page('<script src="/main.js"></script>'))
        http.add(f"{ORIGIN}/main.js", b"x")

        collector.collect(HOST, str(tmp_path))

        assert [limit for _, limit, _ in http.calls] == [
            collector.max_page_bytes,
            collector.max_script_bytes,
            collector.max_map_bytes,
        ]

    @pytest.mark.parametrize(
        "error", [FetchError("too large"), UnsafeUrlError("redirected off scope")]
    )
    def test_script_that_cannot_be_fetched_is_counted_and_the_rest_continue(
        self, collector, http, tmp_path, error
    ):
        http.add(
            f"{ORIGIN}/",
            page('<script src="/bad.js"></script>', '<script src="/good.js"></script>'),
        )
        http.fail(f"{ORIGIN}/bad.js", error)
        http.add(f"{ORIGIN}/good.js", b"x")

        result = collector.collect(HOST, str(tmp_path))

        assert result.failed == 1
        assert names(tmp_path) == ["0000.html", "0002.js"]

    def test_script_with_an_error_status_is_counted_as_failed(
        self, collector, http, tmp_path
    ):
        http.add(f"{ORIGIN}/", page('<script src="/gone.js"></script>'))

        result = collector.collect(HOST, str(tmp_path))

        assert result.failed == 1
        assert names(tmp_path) == ["0000.html"]

    def test_scripts_over_the_count_limit_are_skipped(self, collector, http, tmp_path):
        collector.max_scripts = 2
        collector.probe_source_maps = False
        http.add(
            f"{ORIGIN}/",
            page(*[f'<script src="/s{i}.js"></script>' for i in range(5)]),
        )
        for i in range(5):
            http.add(f"{ORIGIN}/s{i}.js", b"x")

        result = collector.collect(HOST, str(tmp_path))

        assert http.urls == [f"{ORIGIN}/", f"{ORIGIN}/s0.js", f"{ORIGIN}/s1.js"]
        assert result.discovered == 6
        assert result.skipped == 3

    def test_downloads_stop_once_the_total_size_limit_is_reached(
        self, collector, http, tmp_path
    ):
        body = page('<script src="/a.js"></script>', '<script src="/b.js"></script>')
        collector.max_total_bytes = len(body) + 5
        http.add(f"{ORIGIN}/", body)
        http.add(f"{ORIGIN}/a.js", b"0123456789")
        http.add(f"{ORIGIN}/b.js", b"x")

        result = collector.collect(HOST, str(tmp_path))

        # a.js takes the total over the limit: no map for it, and b.js is skipped.
        assert http.urls == [f"{ORIGIN}/", f"{ORIGIN}/a.js"]
        assert result.skipped == 1

    def test_pauses_before_every_request_after_the_first(
        self, collector, http, tmp_path, no_sleep
    ):
        http.add(
            f"{ORIGIN}/",
            page('<script src="/a.js"></script>', '<script src="/b.js"></script>'),
        )
        http.add(f"{ORIGIN}/a.js", b"x")
        http.add(f"{ORIGIN}/b.js", b"x")

        collector.collect(HOST, str(tmp_path))

        assert len(http.calls) == 5
        assert no_sleep == [collector.request_delay] * 4


class TestSourceMaps:
    def collect_one(self, collector, http, tmp_path, script_body, headers=None):
        http.add(f"{ORIGIN}/", page('<script src="/assets/main.js"></script>'))
        http.add(f"{ORIGIN}/assets/main.js", script_body, headers=headers)
        return collector.collect(HOST, str(tmp_path))

    def test_map_named_in_the_script_comment_is_downloaded(
        self, collector, http, tmp_path
    ):
        http.add(f"{ORIGIN}/assets/main.js.map", SOURCE_MAP)

        result = self.collect_one(
            collector, http, tmp_path, b"code();\n//# sourceMappingURL=main.js.map\n"
        )

        assert names(tmp_path) == ["0000.html", "0001.js", "0001.js.map"]
        assert result.files[2].kind == "sourcemap"
        assert result.files[2].url == f"{ORIGIN}/assets/main.js.map"

    def test_last_comment_wins_and_the_old_at_sign_form_is_read(
        self, collector, http, tmp_path
    ):
        http.add(f"{ORIGIN}/maps/real.map", SOURCE_MAP)

        self.collect_one(
            collector,
            http,
            tmp_path,
            b"//# sourceMappingURL=first.map\ncode();\n//@ sourceMappingURL=/maps/real.map#x",
        )

        assert http.urls[-1] == f"{ORIGIN}/maps/real.map"

    @pytest.mark.parametrize("header", ["sourcemap", "x-sourcemap"])
    def test_map_named_in_a_response_header_is_downloaded(
        self, collector, http, tmp_path, header
    ):
        http.add(f"{ORIGIN}/maps/main.map", SOURCE_MAP)

        self.collect_one(
            collector, http, tmp_path, b"code();", headers={header: "/maps/main.map"}
        )

        assert names(tmp_path) == ["0000.html", "0001.js", "0001.js.map"]

    def test_undeclared_map_is_probed_next_to_the_script(
        self, collector, http, tmp_path
    ):
        http.add(f"{ORIGIN}/", page('<script src="/assets/main.js?v=3"></script>'))
        http.add(f"{ORIGIN}/assets/main.js?v=3", b"code();")
        http.add(f"{ORIGIN}/assets/main.js.map", SOURCE_MAP)

        collector.collect(HOST, str(tmp_path))

        assert names(tmp_path) == ["0000.html", "0001.js", "0001.js.map"]

    def test_probing_can_be_turned_off(self, collector, http, tmp_path):
        collector.probe_source_maps = False

        self.collect_one(collector, http, tmp_path, b"code();")

        assert http.urls == [f"{ORIGIN}/", f"{ORIGIN}/assets/main.js"]

    def test_inline_map_needs_no_second_request(self, collector, http, tmp_path):
        self.collect_one(
            collector,
            http,
            tmp_path,
            b"code();\n//# sourceMappingURL=data:application/json;base64,e30=",
        )

        assert http.urls == [f"{ORIGIN}/", f"{ORIGIN}/assets/main.js"]

    def test_html_answer_to_a_map_probe_is_not_saved(self, collector, http, tmp_path):
        # A single-page app serves its index.html for any unknown path.
        http.add(f"{ORIGIN}/assets/main.js.map", page())

        result = self.collect_one(collector, http, tmp_path, b"code();")

        assert names(tmp_path) == ["0000.html", "0001.js"]
        assert result.failed == 0

    @pytest.mark.parametrize(
        "error", [FetchError("too large"), UnsafeUrlError("off scope")]
    )
    def test_map_that_cannot_be_fetched_is_not_a_failure(
        self, collector, http, tmp_path, error
    ):
        http.fail(f"{ORIGIN}/assets/main.js.map", error)

        result = self.collect_one(collector, http, tmp_path, b"code();")

        assert names(tmp_path) == ["0000.html", "0001.js"]
        assert result.failed == 0

    def test_missing_map_is_not_a_failure(self, collector, http, tmp_path):
        result = self.collect_one(collector, http, tmp_path, b"code();")

        assert names(tmp_path) == ["0000.html", "0001.js"]
        assert result.failed == 0

    def test_map_on_another_domain_is_asked_for_with_the_scope_check(
        self, collector, http, tmp_path
    ):
        """The collector hands the URL to the client with the scope check; the
        client is what refuses an out-of-scope host (see test_safe_http.py)."""
        self.collect_one(
            collector,
            http,
            tmp_path,
            b"//# sourceMappingURL=https://maps.attacker.net/main.js.map",
        )

        url, _, host_allowed = http.calls[-1]
        assert url == "https://maps.attacker.net/main.js.map"
        assert host_allowed("maps.attacker.net") is False

    def test_unparseable_map_url_is_ignored(self, collector, http, tmp_path):
        self.collect_one(
            collector, http, tmp_path, b"code();\n//# sourceMappingURL=//[broken"
        )

        assert http.urls == [f"{ORIGIN}/", f"{ORIGIN}/assets/main.js"]


class TestDomainScanOptions:
    """`scope_host` and `seen_urls` are only passed by a domain scan."""

    def test_sibling_redirect_is_in_scope_when_the_domain_is_the_scope(
        self, collector, http, tmp_path
    ):
        http.add(f"{ORIGIN}/", page(), final_url="https://platform.example.com/")

        result = collector.collect(HOST, str(tmp_path), scope_host="example.com")

        _, _, host_allowed = http.calls[0]
        assert host_allowed("platform.example.com") is True
        assert host_allowed("example.com") is True
        assert host_allowed("example.org") is False
        assert result.origin == "https://platform.example.com"

    def test_sibling_scripts_are_fetched_when_the_domain_is_the_scope(
        self, collector, http, tmp_path
    ):
        http.add(
            f"{ORIGIN}/",
            page('<script src="https://static.example.com/main.js"></script>'),
        )
        http.add("https://static.example.com/main.js", b"x")

        result = collector.collect(HOST, str(tmp_path), scope_host="example.com")

        assert names(tmp_path) == ["0000.html", "0001.js"]
        assert result.skipped == 0

    def test_without_scope_host_a_sibling_stays_out_of_scope(
        self, collector, http, tmp_path
    ):
        http.add(
            f"{ORIGIN}/",
            page('<script src="https://static.example.com/main.js"></script>'),
        )

        result = collector.collect(HOST, str(tmp_path))

        assert http.urls == [f"{ORIGIN}/"]
        assert result.skipped == 1

    def test_invalid_scope_host_is_refused(self, collector, http, tmp_path):
        with pytest.raises(JsCollectError, match="invalid scope host"):
            collector.collect(HOST, str(tmp_path), scope_host="localhost")

        assert http.calls == []

    def test_page_already_collected_is_reported_as_a_duplicate(
        self, collector, http, tmp_path
    ):
        http.add(f"{ORIGIN}/", page(), final_url="https://www.example.com/")
        seen = {"https://www.example.com/"}

        result = collector.collect(HOST, str(tmp_path), seen_urls=seen)

        assert result.duplicate is True
        assert result.files == []
        assert names(tmp_path) == []

    def test_scripts_already_collected_are_skipped_and_new_ones_recorded(
        self, collector, http, tmp_path
    ):
        collector.probe_source_maps = False
        http.add(
            f"{ORIGIN}/",
            page('<script src="/old.js"></script>', '<script src="/new.js"></script>'),
        )
        http.add(f"{ORIGIN}/new.js", b"x")
        seen = {f"{ORIGIN}/old.js"}

        result = collector.collect(HOST, str(tmp_path), seen_urls=seen)

        assert result.duplicate is False
        assert http.urls == [f"{ORIGIN}/", f"{ORIGIN}/new.js"]
        assert result.skipped == 1
        assert seen == {f"{ORIGIN}/", f"{ORIGIN}/old.js", f"{ORIGIN}/new.js"}
