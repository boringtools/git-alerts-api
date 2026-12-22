"""subfinder wrapper: how the binary is invoked and how its output is filtered.
`subprocess.run` is patched, the real binary never runs."""
import subprocess
from types import SimpleNamespace

import pytest

from core.clients.subfinder_client import SubfinderClient, SubfinderError

DOMAIN = "example.com"


@pytest.fixture
def run(monkeypatch):
    """Patch subprocess.run. Set `run.stdout` / `run.returncode` / `run.error`."""
    state = SimpleNamespace(calls=[], stdout="", returncode=0, error=None)

    def fake_run(command, **kwargs):
        state.calls.append((command, kwargs))
        if state.error:
            raise state.error
        return SimpleNamespace(stdout=state.stdout, stderr="", returncode=state.returncode)

    monkeypatch.setattr("core.clients.subfinder_client.subprocess.run", fake_run)
    return state


class TestCommand:
    def test_runs_subfinder_passively_for_the_domain(self, run):
        SubfinderClient().enumerate(DOMAIN)

        command, kwargs = run.calls[0]
        assert command == [
            "subfinder", "-d", DOMAIN, "-silent", "-duc", "-max-time", "3",
        ]
        # Flags that would make subfinder contact the target are never passed.
        assert "-nW" not in command and "-active" not in command
        assert kwargs["timeout"] == 240
        assert kwargs["capture_output"] is True
        assert "shell" not in kwargs

    def test_domain_is_normalised_before_it_reaches_the_command(self, run):
        SubfinderClient().enumerate(" Example.COM. ")

        assert run.calls[0][0][2] == DOMAIN

    @pytest.mark.parametrize(
        "domain", ["", "localhost", "127.0.0.1", "-oJ", "example.com -all", "https://example.com"]
    )
    def test_invalid_domain_never_reaches_the_command(self, run, domain):
        with pytest.raises(SubfinderError, match="invalid domain"):
            SubfinderClient().enumerate(domain)

        assert run.calls == []


class TestOutput:
    def test_returns_sorted_unique_hosts_under_the_domain(self, run):
        run.stdout = "b.example.com\nA.Example.com\nb.example.com\nx.y.example.com.\n"

        assert SubfinderClient().enumerate(DOMAIN) == [
            "a.example.com",
            "b.example.com",
            "x.y.example.com",
        ]

    def test_no_output_means_no_subdomains(self, run):
        assert SubfinderClient().enumerate(DOMAIN) == []

    def test_lines_that_are_not_under_the_domain_are_dropped(self, run):
        run.stdout = "\n".join(
            [
                "example.com",
                "evil.com",
                "notexample.com",
                "example.com.evil.com",
                "*.example.com",
                "127.0.0.1",
                "https://a.example.com/path",
                "a b.example.com",
                "",
                "ok.example.com",
            ]
        )

        assert SubfinderClient().enumerate(DOMAIN) == ["ok.example.com"]


class TestFailures:
    def test_missing_binary_says_how_to_install_it(self, run):
        run.error = FileNotFoundError("subfinder")

        with pytest.raises(SubfinderError, match="not installed"):
            SubfinderClient().enumerate(DOMAIN)

    def test_timeout_is_an_error_not_an_empty_result(self, run):
        run.error = subprocess.TimeoutExpired(cmd="subfinder", timeout=240)

        with pytest.raises(SubfinderError, match="timed out"):
            SubfinderClient().enumerate(DOMAIN)

    def test_non_zero_exit_is_an_error_not_an_empty_result(self, run):
        run.returncode = 2
        run.stdout = "a.example.com\n"

        with pytest.raises(SubfinderError, match="code 2"):
            SubfinderClient().enumerate(DOMAIN)
