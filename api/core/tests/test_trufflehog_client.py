"""TruffleHog wrapper: how the binary is invoked and how its output is parsed.
`_run` is patched, the real binary never runs. `TestRun` uses real processes."""
import json
import os
import subprocess
import time
from types import SimpleNamespace

import pytest

from core.clients.trufflehog_client import (
    TruffleHogClient,
    TruffleHogError,
    _run,
    failure_reason,
)

REPO = "https://github.com/acme/app"


def th_line(**overrides):
    """One line of `trufflehog git --json` output."""
    data = {
        "SourceMetadata": {
            "Data": {
                "Git": {
                    "repository": REPO,
                    "commit": "a" * 40,
                    "file": "config/settings.py",
                    "line": 12,
                    "email": "Dev One <dev@acme.test>",
                }
            }
        },
        "DetectorName": "AWS",
        "DetectorDescription": "AWS access key",
        "Raw": "AKIAEXAMPLEEXAMPLE00",
        "Verified": True,
    }
    data.update(overrides)
    return json.dumps(data)


@pytest.fixture
def run(monkeypatch):
    """Patch `_run`. Set `run.stdout` / `run.returncode` / `run.error`."""
    state = SimpleNamespace(calls=[], stdout="", stderr="", returncode=0, error=None)

    def fake_run(command, **kwargs):
        state.calls.append((command, kwargs))
        if state.error:
            raise state.error
        return SimpleNamespace(
            stdout=state.stdout, stderr=state.stderr, returncode=state.returncode
        )

    def replace(new_run):
        monkeypatch.setattr("core.clients.trufflehog_client._run", new_run)

    state.replace = replace
    monkeypatch.setattr("core.clients.trufflehog_client._run", fake_run)
    return state


@pytest.fixture(autouse=True)
def sleeps(monkeypatch):
    """The retry wait never really sleeps. The waits asked for are recorded."""
    waits = []
    monkeypatch.setattr("core.clients.trufflehog_client.time.sleep", waits.append)
    return waits


class TestCommand:
    def test_runs_trufflehog_git_with_json_output(self, run):
        TruffleHogClient().scan_repository(REPO)

        command, _ = run.calls[0]
        assert command == ["trufflehog", "git", REPO, "--json", "--only-verified"]

    def test_unverified_scan_drops_the_only_verified_flag(self, run):
        TruffleHogClient().scan_repository(REPO, only_verified=False)

        command, _ = run.calls[0]
        assert command == ["trufflehog", "git", REPO, "--json"]

    def test_command_is_an_argument_list_and_never_a_shell_string(self, run):
        """The repository URL comes from GitHub API data. Passing a list with no
        shell keeps a hostile value from being interpreted as a command."""
        hostile = "https://github.com/acme/app; touch /tmp/pwned"

        TruffleHogClient().scan_repository(hostile)

        command, kwargs = run.calls[0]
        assert isinstance(command, list)
        assert command[2] == hostile
        assert not kwargs.get("shell", False)

    def test_run_is_bounded_by_a_timeout(self, run):
        TruffleHogClient().scan_repository(REPO)

        _, kwargs = run.calls[0]
        assert kwargs["timeout"] == 600


class TestParsing:
    def test_maps_one_json_line_to_one_finding(self, run):
        run.stdout = th_line()

        assert TruffleHogClient().scan_repository(REPO) == [
            {
                "repository": REPO,
                "commit": "a" * 40,
                "file": "config/settings.py",
                "line": 12,
                "author": "Dev One <dev@acme.test>",
                "type": "AWS",
                "description": "AWS access key",
                "value": "AKIAEXAMPLEEXAMPLE00",
            }
        ]

    def test_parses_every_line_and_skips_blank_ones(self, run):
        run.stdout = "\n".join([th_line(Raw="one"), "", "   ", th_line(Raw="two")]) + "\n"

        findings = TruffleHogClient().scan_repository(REPO)

        assert [f["value"] for f in findings] == ["one", "two"]

    def test_no_output_means_no_findings(self, run):
        assert TruffleHogClient().scan_repository(REPO) == []

    def test_missing_git_metadata_gives_none_fields(self, run):
        run.stdout = json.dumps({"DetectorName": "AWS", "Raw": "secret"})

        assert TruffleHogClient().scan_repository(REPO) == [
            {
                "repository": None,
                "commit": None,
                "file": None,
                "line": None,
                "author": None,
                "type": "AWS",
                "description": None,
                "value": "secret",
            }
        ]


class TestFailures:
    def test_timeout_is_an_error_not_an_empty_result(self, run):
        """An empty list reads as clean and hides the repo for the skip window."""
        run.error = subprocess.TimeoutExpired(cmd="trufflehog", timeout=600)

        with pytest.raises(TruffleHogError, match="timed out"):
            TruffleHogClient().scan_repository(REPO)

    def test_unexpected_error_is_raised_to_the_caller(self, run):
        run.error = FileNotFoundError("trufflehog")

        with pytest.raises(FileNotFoundError):
            TruffleHogClient().scan_repository(REPO)

    def test_non_zero_exit_is_not_reported_as_a_clean_scan(self, run):
        """Exit 1 with empty output is what TruffleHog does when the clone fails."""
        run.returncode = 1
        run.stderr = "fatal: could not read from remote repository"

        with pytest.raises(TruffleHogError, match="code 1"):
            TruffleHogClient().scan_repository(REPO)

    def test_non_zero_exit_fails_even_with_partial_output(self, run):
        run.returncode = 2
        run.stdout = th_line()

        with pytest.raises(TruffleHogError):
            TruffleHogClient().scan_repository(REPO)

    def test_error_does_not_carry_trufflehog_output(self, run):
        """stderr and stdout can hold tokens from the clone URL or raw secrets,
        and the error text ends up in logs."""
        run.returncode = 1
        run.stdout = th_line(Raw="AKIASECRETSECRET0000")
        run.stderr = "fatal: https://x-access-token:ghp_leak@github.com/acme/app"

        with pytest.raises(TruffleHogError) as raised:
            TruffleHogClient().scan_repository(REPO)

        assert "ghp_leak" not in str(raised.value)
        assert "AKIASECRETSECRET0000" not in str(raised.value)

    def test_a_non_json_line_does_not_discard_the_other_findings(self, run):
        run.stdout = "\n".join([th_line(Raw="one"), "warning: not json", th_line(Raw="two")])

        findings = TruffleHogClient().scan_repository(REPO)

        assert [f["value"] for f in findings] == ["one", "two"]

    @pytest.mark.parametrize("line", ['"just a string"', "[1, 2]", "42", "null"])
    def test_json_that_is_not_an_object_is_skipped(self, run, line):
        run.stdout = "\n".join([line, th_line(Raw="real")])

        findings = TruffleHogClient().scan_repository(REPO)

        assert [f["value"] for f in findings] == ["real"]


WORKDIR = "/tmp/gitalerts-js-example"


def fs_line(**overrides):
    """One line of `trufflehog filesystem --json` output."""
    data = {
        "SourceMetadata": {
            "Data": {"Filesystem": {"file": f"{WORKDIR}/0001.js", "line": 3}}
        },
        "DetectorName": "AWS",
        "DetectorDescription": "AWS access key",
        "Raw": "AKIAEXAMPLEEXAMPLE00",
        "Verified": True,
    }
    data.update(overrides)
    return json.dumps(data)


class TestScanDirectory:
    def test_runs_trufflehog_filesystem_with_json_output(self, run):
        TruffleHogClient().scan_directory(WORKDIR)

        command, kwargs = run.calls[0]
        assert command == [
            "trufflehog",
            "filesystem",
            WORKDIR,
            "--json",
            "--no-update",
            "--only-verified",
        ]
        assert kwargs["timeout"] == 600
        assert "shell" not in kwargs

    def test_unverified_findings_can_be_included(self, run):
        TruffleHogClient().scan_directory(WORKDIR, only_verified=False)

        command, _ = run.calls[0]
        assert "--only-verified" not in command

    def test_maps_a_finding_to_the_file_it_was_found_in(self, run):
        run.stdout = fs_line()

        assert TruffleHogClient().scan_directory(WORKDIR) == [
            {
                "file": f"{WORKDIR}/0001.js",
                "line": 3,
                "type": "AWS",
                "description": "AWS access key",
                "value": "AKIAEXAMPLEEXAMPLE00",
            }
        ]

    def test_no_output_means_no_findings(self, run):
        assert TruffleHogClient().scan_directory(WORKDIR) == []

    def test_blank_and_stray_lines_do_not_discard_real_findings(self, run):
        run.stdout = "\n".join(
            ["", "not json at all", "[1, 2]", '"text"', fs_line(), "   ", fs_line(Raw="second")]
        )

        findings = TruffleHogClient().scan_directory(WORKDIR)

        assert [f["value"] for f in findings] == ["AKIAEXAMPLEEXAMPLE00", "second"]

    def test_line_without_file_metadata_gives_empty_location(self, run):
        run.stdout = fs_line(SourceMetadata={})

        finding = TruffleHogClient().scan_directory(WORKDIR)[0]

        assert finding["file"] is None
        assert finding["line"] is None
        assert finding["type"] == "AWS"

    def test_timeout_is_an_error_not_an_empty_result(self, run):
        run.error = subprocess.TimeoutExpired(cmd="trufflehog", timeout=600)

        with pytest.raises(TruffleHogError, match="timed out"):
            TruffleHogClient().scan_directory(WORKDIR)

    def test_non_zero_exit_is_an_error_not_an_empty_result(self, run):
        run.returncode = 1
        run.stdout = fs_line()
        run.stderr = "boom"

        with pytest.raises(TruffleHogError, match="code 1"):
            TruffleHogClient().scan_directory(WORKDIR)

    def test_a_failed_run_is_tried_once_more(self, run, sleeps):
        """One blip (binary swapped, machine busy) must not fail a whole scan."""
        results = iter([(255, ""), (0, fs_line())])
        original = run.calls

        def sequence(command, **kwargs):
            original.append((command, kwargs))
            code, out = next(results)
            return SimpleNamespace(stdout=out, stderr="", returncode=code)

        run.replace(sequence)

        findings = TruffleHogClient().scan_directory(WORKDIR)

        assert len(findings) == 1
        assert len(original) == 2
        assert sleeps == [TruffleHogClient.retry_wait_seconds]

    def test_it_gives_up_after_the_last_attempt(self, run, sleeps):
        run.returncode = 255

        with pytest.raises(TruffleHogError, match="code 255"):
            TruffleHogClient().scan_directory(WORKDIR)

        assert len(run.calls) == TruffleHogClient.directory_scan_attempts
        # No wait after the last attempt.
        assert len(sleeps) == TruffleHogClient.directory_scan_attempts - 1

    def test_a_timeout_is_not_retried(self, run, sleeps):
        run.error = subprocess.TimeoutExpired(cmd="trufflehog", timeout=600)

        with pytest.raises(TruffleHogError, match="timed out"):
            TruffleHogClient().scan_directory(WORKDIR)

        assert len(run.calls) == 1
        assert sleeps == []

    def test_a_missing_binary_is_retried_then_reported_as_an_error(self, run, sleeps):
        run.error = FileNotFoundError(2, "No such file or directory", "trufflehog")

        with pytest.raises(TruffleHogError, match="could not be started"):
            TruffleHogClient().scan_directory(WORKDIR)

        assert len(run.calls) == TruffleHogClient.directory_scan_attempts

    def test_the_log_says_why_it_failed_without_leaking(self, run, sleeps, caplog):
        run.returncode = 1
        run.stdout = fs_line(Raw="AKIASECRETSECRET0000")
        run.stderr = (
            '{"level":"info-0","msg":"running source"}\n'
            '{"level":"error","msg":"clone failed","error":'
            '"https://x-access-token:ghp_leak@github.com/acme/app: exit status 128"}'
        )

        with caplog.at_level("ERROR"), pytest.raises(TruffleHogError):
            TruffleHogClient().scan_directory(WORKDIR)

        log = caplog.text
        assert "clone failed" in log
        assert "attempt=1 of=2 retrying=true" in log
        assert "attempt=2 of=2 retrying=false" in log
        assert "ghp_leak" not in log
        assert "AKIASECRETSECRET0000" not in log


class TestFailureReason:
    def test_keeps_only_error_level_json_lines(self):
        stderr = (
            '{"level":"info-0","msg":"running source"}\n'
            '{"level":"error","msg":"boom","error":"disk full"}\n'
        )
        assert failure_reason(stderr) == "boom disk full"

    def test_a_line_that_is_not_json_is_kept(self):
        assert failure_reason("fatal: could not read from remote") == (
            "fatal: could not read from remote"
        )

    def test_url_credentials_and_given_secrets_are_masked(self):
        reason = failure_reason(
            "fatal: https://user:ghp_leak@github.com/a/b key=PMAK-secret",
            secrets=("PMAK-secret",),
        )
        assert "ghp_leak" not in reason
        assert "PMAK-secret" not in reason
        assert "github.com/a/b" in reason

    def test_is_cut_to_the_limit_and_has_no_control_characters(self):
        reason = failure_reason("x\x1b[31m" + "y" * 1000, limit=50)
        assert len(reason) <= 50
        assert "\x1b" not in reason

    def test_empty_stderr_says_so(self):
        assert failure_reason("") == "no error output"
        assert failure_reason(None) == "no error output"
        assert failure_reason('{"level":"info-0","msg":"ok"}') == "no error output"


WORKSPACE = "11111111-1111-4111-8111-111111111111"
POSTMAN_KEY = "PMAK-example-key-0123456789"


def pm_line(**overrides):
    """One line of `trufflehog postman --json` output."""
    data = {
        "SourceMetadata": {
            "Data": {
                "Postman": {
                    "link": f"https://go.postman.co/request/123-abc",
                    "workspace_uuid": WORKSPACE,
                    "workspace_name": "Acme Public",
                    "field_type": "request header",
                }
            }
        },
        "DetectorName": "Stripe",
        "DetectorDescription": "Stripe secret key",
        "Raw": "sk_live_example",
        "Verified": True,
    }
    data.update(overrides)
    return json.dumps(data)


class TestScanPostmanWorkspace:
    def test_key_goes_in_the_environment_and_never_on_the_command_line(self, run):
        TruffleHogClient().scan_postman_workspace(WORKSPACE, POSTMAN_KEY)

        command, kwargs = run.calls[0]
        assert command == [
            "trufflehog", "postman", f"--workspace-id={WORKSPACE}", "--json", "--only-verified",
        ]
        assert POSTMAN_KEY not in " ".join(command)
        assert kwargs["env"]["POSTMAN_TOKEN"] == POSTMAN_KEY
        assert "PATH" in kwargs["env"]
        assert kwargs.get("shell") is not True
        assert kwargs["timeout"] == 900

    def test_unverified_findings_can_be_included(self, run):
        TruffleHogClient().scan_postman_workspace(WORKSPACE, POSTMAN_KEY, only_verified=False)

        assert "--only-verified" not in run.calls[0][0]

    def test_maps_a_finding_to_the_item_it_was_found_in(self, run):
        run.stdout = pm_line() + "\n\nnot json\n[1]\n"

        findings = TruffleHogClient().scan_postman_workspace(WORKSPACE, POSTMAN_KEY)

        assert findings == [
            {
                "link": "https://go.postman.co/request/123-abc",
                "workspace_name": "Acme Public",
                "location": "request header",
                "type": "Stripe",
                "description": "Stripe secret key",
                "value": "sk_live_example",
            }
        ]

    def test_line_without_postman_metadata_gives_none_fields(self, run):
        run.stdout = pm_line(SourceMetadata={})

        (finding,) = TruffleHogClient().scan_postman_workspace(WORKSPACE, POSTMAN_KEY)

        assert finding["link"] is None
        assert finding["value"] == "sk_live_example"

    def test_timeout_is_an_error_not_an_empty_result(self, run):
        run.error = subprocess.TimeoutExpired(cmd="trufflehog", timeout=900)

        with pytest.raises(TruffleHogError, match="timed out"):
            TruffleHogClient().scan_postman_workspace(WORKSPACE, POSTMAN_KEY)

    def test_non_zero_exit_is_an_error_and_carries_no_output(self, run):
        run.returncode = 1
        run.stderr = f"boom {POSTMAN_KEY}"

        with pytest.raises(TruffleHogError) as error:
            TruffleHogClient().scan_postman_workspace(WORKSPACE, POSTMAN_KEY)

        assert POSTMAN_KEY not in str(error.value)

    def test_unread_workspace_is_an_error_though_trufflehog_exits_zero(self, run):
        run.stderr = '{"level":"error","msg":"Error getting workspace","workspace_id":"x"}'

        with pytest.raises(TruffleHogError, match="could not read"):
            TruffleHogClient().scan_postman_workspace(WORKSPACE, POSTMAN_KEY)

    def test_unread_collection_keeps_the_rest_of_the_workspace(self, run, caplog):
        run.stdout = pm_line()
        run.stderr = '{"level":"error","msg":"Error getting collection"}'

        with caplog.at_level("WARNING"):
            findings = TruffleHogClient().scan_postman_workspace(WORKSPACE, POSTMAN_KEY)

        assert len(findings) == 1
        assert "trufflehog_postman_scan_partial" in caplog.text
        assert "unread_items=1" in caplog.text


def process_is_gone(pid, wait=3.0):
    """True once the process is gone. A zombie waiting to be reaped counts as gone."""
    deadline = time.monotonic() + wait
    while time.monotonic() < deadline:
        state = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True
        ).stdout.strip()
        if not state or state.startswith("Z"):
            return True
        time.sleep(0.05)
    return False


class TestRun:
    """`_run` with real processes: output is captured and a timeout kills the group."""

    def test_returns_the_output_and_exit_code(self):
        result = _run(["sh", "-c", "echo out; echo err >&2; exit 3"], timeout=10)

        assert result.stdout == "out\n"
        assert result.stderr == "err\n"
        assert result.returncode == 3

    def test_passes_the_environment(self):
        result = _run(["sh", "-c", "echo $GA_TEST"], timeout=10, env={"GA_TEST": "x"})

        assert result.stdout == "x\n"

    def test_a_timeout_kills_the_children_too(self, tmp_path):
        """TruffleHog starts git. Killing only TruffleHog would orphan it."""
        pid_file = tmp_path / "child.pid"
        script = f"sleep 60 & echo $! > {pid_file}; wait"

        with pytest.raises(subprocess.TimeoutExpired):
            _run(["sh", "-c", script], timeout=1)

        child = int(pid_file.read_text())
        assert process_is_gone(child)

    def test_the_process_starts_in_its_own_group(self):
        result = _run(["sh", "-c", "ps -o pgid= -p $$"], timeout=10)

        assert int(result.stdout) != os.getpgrp()
