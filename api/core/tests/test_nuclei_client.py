"""nuclei wrapper: how the binary is invoked and how its output is read.
`subprocess.run` is patched, the real binary never runs."""
import json
import subprocess
from types import SimpleNamespace

import pytest

from core.clients.nuclei_client import NucleiClient, NucleiError

TARGETS = ["https://app.example.com", "https://api.example.com"]
TEMPLATES = ["http/takeovers", "http/exposures"]


@pytest.fixture
def run(monkeypatch):
    """Patch subprocess.run. Set `run.stdout` / `run.returncode` / `run.error`."""
    state = SimpleNamespace(calls=[], stdout="", returncode=0, error=None, target_files=[])

    def fake_run(command, **kwargs):
        state.calls.append((command, kwargs))
        with open(command[command.index("-l") + 1]) as handle:
            state.target_files.append(handle.read())
        if state.error:
            raise state.error
        return SimpleNamespace(stdout=state.stdout, stderr="", returncode=state.returncode)

    monkeypatch.setattr("core.clients.nuclei_client.subprocess.run", fake_run)
    return state


def flag(command, name):
    return command[command.index(name) + 1]


class TestCommand:
    def test_runs_only_the_named_templates_against_the_targets(self, run):
        NucleiClient().run(TARGETS, TEMPLATES, severities=["high", "critical"])

        (command, kwargs), = run.calls
        assert command[0] == "nuclei"
        assert flag(command, "-t") == "http/takeovers,http/exposures"
        assert flag(command, "-s") == "high,critical"
        assert run.target_files == ["https://app.example.com\nhttps://api.example.com\n"]
        assert kwargs["timeout"] == NucleiClient.max_minutes * 60
        assert kwargs["capture_output"] is True
        assert "shell" not in kwargs

    def test_safety_flags_are_always_set(self, run):
        NucleiClient().run(TARGETS, TEMPLATES)

        command = run.calls[0][0]
        # No private network, no out-of-band servers, no self update.
        for name in ("-lna", "-ni", "-duc", "-or", "-ot", "-jsonl", "-silent"):
            assert name in command
        assert flag(command, "-etags") == "intrusive,dos,fuzz"
        assert flag(command, "-rl") == str(NucleiClient.rate_limit)
        assert flag(command, "-timeout") == str(NucleiClient.request_timeout)
        # Flags that would widen the run are never passed.
        for name in ("-dast", "-headless", "-code", "-as", "-fr", "-lfa", "-uc"):
            assert name not in command

    def test_severity_is_left_out_when_not_given(self, run):
        NucleiClient().run(TARGETS, TEMPLATES)

        assert "-s" not in run.calls[0][0]

    def test_bare_hosts_are_not_probed_when_asked(self, run):
        NucleiClient().run(["old.example.com"], ["dns/x.yaml"], probe_bare_hosts=False)
        NucleiClient().run(TARGETS, TEMPLATES)

        assert "-nh" in run.calls[0][0]
        assert "-nh" not in run.calls[1][0]

    def test_no_targets_does_not_run_nuclei(self, run):
        assert NucleiClient().run([], TEMPLATES) == []
        assert run.calls == []

    def test_no_templates_is_refused(self, run):
        with pytest.raises(NucleiError, match="no templates"):
            NucleiClient().run(TARGETS, [])

        assert run.calls == []


class TestOutput:
    def test_each_json_line_is_one_result(self, run):
        first = {"template-id": "git-config", "host": "app.example.com"}
        second = {"template-id": "env-file", "host": "api.example.com"}
        run.stdout = json.dumps(first) + "\n\n" + json.dumps(second) + "\n"

        assert NucleiClient().run(TARGETS, TEMPLATES) == [first, second]

    def test_lines_that_are_not_json_objects_are_skipped(self, run):
        good = {"template-id": "git-config", "host": "app.example.com"}
        run.stdout = "\n".join(
            ["[INF] loading templates", "{broken", '["a", "list"]', json.dumps(good), "42"]
        )

        assert NucleiClient().run(TARGETS, TEMPLATES) == [good]

    def test_no_matches_is_an_empty_list(self, run):
        assert NucleiClient().run(TARGETS, TEMPLATES) == []


class TestFailures:
    def test_missing_binary(self, run):
        run.error = FileNotFoundError("nuclei")

        with pytest.raises(NucleiError, match="not installed"):
            NucleiClient().run(TARGETS, TEMPLATES)

    def test_timeout(self, run):
        run.error = subprocess.TimeoutExpired(cmd="nuclei", timeout=1)

        with pytest.raises(NucleiError, match="timed out"):
            NucleiClient().run(TARGETS, TEMPLATES)

    def test_non_zero_exit_is_never_read_as_clean(self, run):
        run.returncode = 1
        run.stdout = json.dumps({"template-id": "git-config"})

        with pytest.raises(NucleiError, match="exited with code 1"):
            NucleiClient().run(TARGETS, TEMPLATES)
