"""Runs the nuclei CLI against a list of targets and returns its results.

nuclei is an active scanner: for every target it sends the requests its
templates describe. This wrapper keeps a run narrow and polite:

- only the template paths the caller names are run, never the whole set;
- connections to private and local addresses are blocked (`-lna`), so a name
  that now points inside the network is not probed;
- out-of-band (interactsh) templates are off, and the update check is off;
- the request rate, the per-request timeout and the total time are capped.

Everything in a result comes from the template files and from the target's
responses. It is untrusted text; the caller cleans it before it is stored.
"""
import json
import os
import subprocess
import tempfile
from logging import getLogger

logger = getLogger(__name__)


class NucleiError(Exception):
    """Raised when nuclei could not run to the end"""


class NucleiClient:
    """Wrapper around the nuclei CLI"""

    # Requests per second, over all targets together.
    rate_limit = 150

    # Seconds one request may take, and minutes the whole run may take.
    request_timeout = 8
    max_minutes = 120

    # Templates with these tags can change state on the target or load it.
    excluded_tags = ("intrusive", "dos", "fuzz")

    def run(
        self,
        targets: list[str],
        templates: list[str],
        severities: list[str] | None = None,
        probe_bare_hosts: bool = True,
    ) -> list[dict]:
        """Run the templates against the targets

        Args:
            targets: URLs or hostnames, one target each
            templates: template files or directories, relative to the
                nuclei-templates directory
            severities: only run templates of these severities; None runs all
            probe_bare_hosts: False passes `-nh`, so a bare hostname is not
                probed for a web server first. Used for DNS templates.

        Returns:
            One dict per match, as nuclei writes them in JSONL.

        Raises:
            NucleiError: nuclei is not installed, has no templates, timed out
                or failed. An empty list is only returned when nuclei ran and
                matched nothing, so a broken run is never read as "clean".
        """
        if not targets:
            return []
        if not templates:
            raise NucleiError("no templates given")

        with tempfile.TemporaryDirectory(prefix="gitalerts-nuclei-") as workdir:
            list_path = os.path.join(workdir, "targets.txt")
            with open(list_path, "w") as handle:
                handle.write("\n".join(targets) + "\n")

            command = [
                "nuclei",
                "-l", list_path,
                "-t", ",".join(templates),
                "-etags", ",".join(self.excluded_tags),
                "-jsonl",
                "-silent",
                "-nc",
                "-duc",   # no update check
                "-ni",    # no interactsh, no out-of-band templates
                "-lna",   # no connections to private or local addresses
                "-or",    # no raw request and response in the output
                "-ot",    # no encoded template in the output
                "-rl", str(self.rate_limit),
                "-timeout", str(self.request_timeout),
                "-retries", "1",
                "-mhe", "10",
            ]
            if severities:
                command += ["-s", ",".join(severities)]
            if not probe_bare_hosts:
                command.append("-nh")

            timeout = self.max_minutes * 60
            logger.info(
                f"event=nuclei_started targets_count={len(targets)} "
                f"templates={','.join(templates)}"
            )

            try:
                output = subprocess.run(
                    command, check=False, timeout=timeout, capture_output=True, text=True
                )
            except FileNotFoundError:
                logger.error("event=nuclei_not_installed")
                raise NucleiError(
                    "nuclei is not installed. Install it (brew install nuclei) "
                    "and its templates (nuclei -update-templates)."
                )
            except subprocess.TimeoutExpired:
                logger.warning(f"event=nuclei_timeout timeout={timeout}s")
                raise NucleiError(f"nuclei timed out after {timeout}s")

        if output.returncode != 0:
            logger.error(f"event=nuclei_error returncode={output.returncode}")
            raise NucleiError(
                f"nuclei exited with code {output.returncode}. If its templates are "
                "missing, run: nuclei -update-templates"
            )

        results = []
        for line in output.stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                result = json.loads(line)
            except json.JSONDecodeError:
                # One stray line must not discard the real results.
                continue
            if isinstance(result, dict):
                results.append(result)

        logger.info(f"event=nuclei_completed results_count={len(results)}")
        return results
