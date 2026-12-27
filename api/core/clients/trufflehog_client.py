import os
import re
import signal
import subprocess
import json
import time
from logging import getLogger

logger = getLogger(__name__)

_URL_CREDENTIALS_RE = re.compile(r"(://)[^/\s@]+@")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f]+")


class TruffleHogError(Exception):
    """Raised when TruffleHog could not scan a repository"""

    pass


def _kill_group(process: subprocess.Popen) -> None:
    """SIGKILL the process and everything it started

    The process was started with start_new_session, so its process group id is
    its own pid. The pid cannot be reused while the process is unreaped, so
    this never signals a stranger.
    """
    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def _run(command: list[str], timeout: int, env: dict | None = None):
    """subprocess.run(capture_output=True, text=True) that cleans up after itself

    TruffleHog starts `git` children. subprocess.run kills only TruffleHog when
    the timeout hits, so those children are orphaned, handed to the Celery
    worker and left as zombies. Here TruffleHog gets its own process group and
    the whole group is killed on a timeout or any other error.
    """
    process = subprocess.Popen(
        command,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        env=env,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except BaseException:
        _kill_group(process)
        process.wait()
        raise
    return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)


def failure_reason(stderr: str, secrets=(), limit: int = 300) -> str:
    """A short, safe reason for a failed run, taken from TruffleHog's stderr

    stderr can hold a token from a clone URL or an API key, and the log is
    read by more people than the database is. So only the `msg` and `error`
    of its error-level JSON lines are kept (a line that is not JSON is
    kept as its last words), credentials in URLs and any given secret are
    masked, and the result is cut to `limit` characters. It is for the log
    only: it is never put in an exception message.
    """
    parts = []
    for line in (stderr or "").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            data = json.loads(line)
        except ValueError:
            data = None

        if isinstance(data, dict):
            if str(data.get("level", "")).split("-")[0] not in ("error", "fatal", "panic"):
                continue
            text = " ".join(str(data[key]) for key in ("msg", "error") if data.get(key))
        else:
            text = line
        if text:
            parts.append(text)

    reason = " | ".join(parts[-3:])
    for secret in secrets:
        if secret:
            reason = reason.replace(secret, "***")
    reason = _URL_CREDENTIALS_RE.sub(r"\1***@", reason)
    return _CONTROL_RE.sub(" ", reason).strip()[:limit] or "no error output"


class TruffleHogClient:
    """TruffleHog client for scanning secrets in the repositories"""

    # A directory scan is tried this many times before it counts as failed.
    # A run that dies for a moment (a binary being replaced, the machine
    # under load from other scans) should not fail a scan of 200 hosts.
    directory_scan_attempts = 2
    retry_wait_seconds = 3

    def __init__(self):
        pass

    def scan_repository(
        self, repository_url: str, only_verified: bool = True
    ) -> list[dict]:
        """Scan repository for secrets using TruffleHog

        Args:
            repository_url: URL of the repository to scan
            only_verified: If True, only return verified secrets (default: True)

        Returns:
            List of findings from TruffleHog

        Raises:
            TruffleHogError: the scan did not run to the end (non-zero exit or
                timeout), so the repository must not be recorded as scanned.
        """

        all_findings = []

        logger.info(f"event=trufflehog_scan_started repository={repository_url}")

        try:
            tf_command = ["trufflehog", "git", repository_url, "--json"]

            if only_verified:
                tf_command.append("--only-verified")

            tf_command_output = _run(tf_command, timeout=600)

            # A non-zero exit means the scan did not run to the end, for example
            # because the clone failed. Reporting that as "no findings" would mark
            # an unscanned repository as clean.
            if tf_command_output.returncode != 0:
                logger.error(
                    f"event=trufflehog_scan_error repository={repository_url} "
                    f"returncode={tf_command_output.returncode} "
                    f"reason={failure_reason(tf_command_output.stderr)}"
                )
                raise TruffleHogError(
                    f"trufflehog exited with code {tf_command_output.returncode}"
                )

            for line in tf_command_output.stdout.splitlines():
                if line.strip():
                    try:
                        finding_data = json.loads(line.strip())
                    except json.JSONDecodeError:
                        # One stray line must not discard the real findings.
                        logger.warning(
                            f"event=trufflehog_output_line_skipped repository={repository_url}"
                        )
                        continue
                    if not isinstance(finding_data, dict):
                        continue
                    metadata = (
                        finding_data.get("SourceMetadata", {})
                        .get("Data", {})
                        .get("Git", {})
                    )

                    parsed_data = {
                        "repository": metadata.get("repository"),
                        "commit": metadata.get("commit"),
                        "file": metadata.get("file"),
                        "line": metadata.get("line"),
                        "author": metadata.get("email"),
                        "type": finding_data.get("DetectorName"),
                        "description": finding_data.get("DetectorDescription"),
                        "value": finding_data.get("Raw"),
                    }
                    all_findings.append(parsed_data)

            logger.info(
                f"event=trufflehog_scan_completed repository={repository_url} findings_count={len(all_findings)}"
            )
            return all_findings

        except subprocess.TimeoutExpired:
            logger.warning(
                f"event=trufflehog_scan_timeout repository={repository_url} timeout=600s"
            )
            # An empty list would read as "clean", and the repository would then
            # be skipped for the whole skip window without ever being scanned.
            raise TruffleHogError("trufflehog timed out after 600s")

        except Exception as e:
            logger.error(
                f"event=trufflehog_scan_error repository={repository_url} error={e}",
                exc_info=True,
            )
            raise

    def scan_directory(self, path: str, only_verified: bool = True) -> list[dict]:
        """Scan a local directory for secrets using TruffleHog

        Used for files that do not come from a Git repository, such as the
        JavaScript downloaded from a website.

        Args:
            path: directory to scan
            only_verified: If True, only return verified secrets (default: True)

        Returns:
            List of findings, each with the path of the file it was found in

        Raises:
            TruffleHogError: the scan did not run to the end. A timeout is an
                error, so a directory that was not fully scanned is never
                reported clean.
        """
        all_findings = []

        logger.info(f"event=trufflehog_directory_scan_started path={path}")

        tf_command = ["trufflehog", "filesystem", path, "--json", "--no-update"]

        if only_verified:
            tf_command.append("--only-verified")

        for attempt in range(1, self.directory_scan_attempts + 1):
            try:
                tf_command_output = _run(tf_command, timeout=600)
            except subprocess.TimeoutExpired:
                # Not retried: a second run would wait another 600s.
                logger.warning(
                    f"event=trufflehog_directory_scan_timeout path={path} timeout=600s"
                )
                raise TruffleHogError("trufflehog timed out after 600s")
            except OSError as e:
                # The binary is missing or could not be started.
                returncode, reason = None, f"could not start trufflehog: {type(e).__name__}"
            else:
                returncode = tf_command_output.returncode
                reason = failure_reason(tf_command_output.stderr)

            if returncode == 0:
                break

            will_retry = attempt < self.directory_scan_attempts
            logger.error(
                f"event=trufflehog_directory_scan_error path={path} "
                f"returncode={returncode} attempt={attempt} "
                f"of={self.directory_scan_attempts} retrying={str(will_retry).lower()} "
                f"reason={reason}"
            )
            if not will_retry:
                if returncode is None:
                    raise TruffleHogError("trufflehog could not be started")
                raise TruffleHogError(f"trufflehog exited with code {returncode}")
            time.sleep(self.retry_wait_seconds)

        for line in tf_command_output.stdout.splitlines():
            if not line.strip():
                continue
            try:
                finding_data = json.loads(line.strip())
            except json.JSONDecodeError:
                # One stray line must not discard the real findings.
                logger.warning(f"event=trufflehog_output_line_skipped path={path}")
                continue
            if not isinstance(finding_data, dict):
                continue

            metadata = (
                finding_data.get("SourceMetadata", {})
                .get("Data", {})
                .get("Filesystem", {})
            )

            all_findings.append(
                {
                    "file": metadata.get("file"),
                    "line": metadata.get("line"),
                    "type": finding_data.get("DetectorName"),
                    "description": finding_data.get("DetectorDescription"),
                    "value": finding_data.get("Raw"),
                }
            )

        logger.info(
            f"event=trufflehog_directory_scan_completed path={path} findings_count={len(all_findings)}"
        )
        return all_findings


    def scan_postman_workspace(
        self, workspace_id: str, token: str, only_verified: bool = True
    ) -> list[dict]:
        """Scan one Postman workspace for secrets using TruffleHog

        The collections, environments and saved responses of the workspace
        are read through the Postman API with the given key.

        Args:
            workspace_id: id of the workspace
            token: Postman API key. It is given to TruffleHog in its
                environment, never on the command line, where other users of
                the machine could read it.
            only_verified: If True, only return verified secrets (default: True)

        Returns:
            List of findings, each with the link to the item it was found in

        Raises:
            TruffleHogError: the scan did not run to the end, or the workspace
                could not be read. TruffleHog exits with 0 when it cannot read
                a workspace, so its log is checked too: an unread workspace is
                never reported clean.
        """
        all_findings = []

        logger.info(f"event=trufflehog_postman_scan_started workspace={workspace_id}")

        tf_command = ["trufflehog", "postman", f"--workspace-id={workspace_id}", "--json"]

        if only_verified:
            tf_command.append("--only-verified")

        environment = dict(os.environ)
        environment["POSTMAN_TOKEN"] = token

        try:
            tf_command_output = _run(tf_command, timeout=900, env=environment)
        except subprocess.TimeoutExpired:
            logger.warning(
                f"event=trufflehog_postman_scan_timeout workspace={workspace_id} timeout=900s"
            )
            raise TruffleHogError("trufflehog timed out after 900s")

        if tf_command_output.returncode != 0:
            logger.error(
                f"event=trufflehog_postman_scan_error workspace={workspace_id} "
                f"returncode={tf_command_output.returncode} "
                f"reason={failure_reason(tf_command_output.stderr, secrets=(token,))}"
            )
            raise TruffleHogError(
                f"trufflehog exited with code {tf_command_output.returncode}"
            )

        if "Error getting workspace" in (tf_command_output.stderr or ""):
            logger.error(
                f"event=trufflehog_postman_scan_error workspace={workspace_id} "
                f"reason=workspace_not_read"
            )
            raise TruffleHogError("trufflehog could not read the Postman workspace")

        # A collection or environment that could not be read does not stop the
        # rest of the workspace. It is logged so a partial scan can be seen.
        unread_items = (tf_command_output.stderr or "").count('"msg":"Error getting')
        if unread_items:
            logger.warning(
                f"event=trufflehog_postman_scan_partial workspace={workspace_id} "
                f"unread_items={unread_items}"
            )

        for line in tf_command_output.stdout.splitlines():
            if not line.strip():
                continue
            try:
                finding_data = json.loads(line.strip())
            except json.JSONDecodeError:
                # One stray line must not discard the real findings.
                logger.warning(
                    f"event=trufflehog_output_line_skipped workspace={workspace_id}"
                )
                continue
            if not isinstance(finding_data, dict):
                continue

            metadata = (
                finding_data.get("SourceMetadata", {})
                .get("Data", {})
                .get("Postman", {})
            )

            all_findings.append(
                {
                    "link": metadata.get("link"),
                    "workspace_name": metadata.get("workspace_name"),
                    "location": metadata.get("field_type"),
                    "type": finding_data.get("DetectorName"),
                    "description": finding_data.get("DetectorDescription"),
                    "value": finding_data.get("Raw"),
                }
            )

        logger.info(
            f"event=trufflehog_postman_scan_completed workspace={workspace_id} "
            f"findings_count={len(all_findings)}"
        )
        return all_findings
