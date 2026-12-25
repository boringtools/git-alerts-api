import os
import subprocess
import json
from logging import getLogger

logger = getLogger(__name__)


class TruffleHogError(Exception):
    """Raised when TruffleHog could not scan a repository"""

    pass


class TruffleHogClient:
    """TruffleHog client for scanning secrets in the repositories"""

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
        """

        all_findings = []

        logger.info(f"event=trufflehog_scan_started repository={repository_url}")

        try:
            tf_command = ["trufflehog", "git", repository_url, "--json"]

            if only_verified:
                tf_command.append("--only-verified")

            tf_command_output = subprocess.run(
                tf_command, check=False, timeout=600, capture_output=True, text=True
            )

            # A non-zero exit means the scan did not run to the end, for example
            # because the clone failed. Reporting that as "no findings" would mark
            # an unscanned repository as clean.
            if tf_command_output.returncode != 0:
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
            return []

        except Exception as e:
            logger.error(
                f"event=trufflehog_scan_error repository={repository_url} error={e}",
                exc_info=True,
            )
            raise

    def scan_directory(self, path: str, only_verified: bool = True) -> list[dict]:
        """Scan a local directory for secrets using TruffleHog

        Used for files that do not come from a Git repository, such as the
        JavaScript downloaded from a website. `scan_repository` is not touched
        by this method.

        Args:
            path: directory to scan
            only_verified: If True, only return verified secrets (default: True)

        Returns:
            List of findings, each with the path of the file it was found in

        Raises:
            TruffleHogError: the scan did not run to the end. Unlike
                `scan_repository`, a timeout is an error here too, so a
                directory that was not fully scanned is never reported clean.
        """
        all_findings = []

        logger.info(f"event=trufflehog_directory_scan_started path={path}")

        tf_command = ["trufflehog", "filesystem", path, "--json", "--no-update"]

        if only_verified:
            tf_command.append("--only-verified")

        try:
            tf_command_output = subprocess.run(
                tf_command, check=False, timeout=600, capture_output=True, text=True
            )
        except subprocess.TimeoutExpired:
            logger.warning(
                f"event=trufflehog_directory_scan_timeout path={path} timeout=600s"
            )
            raise TruffleHogError("trufflehog timed out after 600s")

        if tf_command_output.returncode != 0:
            logger.error(
                f"event=trufflehog_directory_scan_error path={path} "
                f"returncode={tf_command_output.returncode}"
            )
            raise TruffleHogError(
                f"trufflehog exited with code {tf_command_output.returncode}"
            )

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
            tf_command_output = subprocess.run(
                tf_command,
                check=False,
                timeout=900,
                capture_output=True,
                text=True,
                env=environment,
            )
        except subprocess.TimeoutExpired:
            logger.warning(
                f"event=trufflehog_postman_scan_timeout workspace={workspace_id} timeout=900s"
            )
            raise TruffleHogError("trufflehog timed out after 900s")

        if tf_command_output.returncode != 0:
            logger.error(
                f"event=trufflehog_postman_scan_error workspace={workspace_id} "
                f"returncode={tf_command_output.returncode}"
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
