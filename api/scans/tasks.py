from logging import getLogger
from celery import shared_task
from django.utils import timezone
from .models import Scan
from integrations.models import UserIntegration
from integrations.tasks import validate_github_integration
from core.clients.github_client import GitHubClient, GitHubAuthError
from core.clients.gitlab_client import (
    GITLAB_COM,
    GitLabAuthError,
    GitLabClient,
    parse_group_target,
)
from core.clients.postman_client import PostmanAuthError, PostmanClient
from core.clients.trufflehog_client import TruffleHogClient
from core.clients.js_bundle_client import JsBundleCollector
from core.clients.safe_http import SafeHttpClient
from core.clients.subfinder_client import SubfinderClient
from core.clients.host_probe_client import HostProbeClient
from core.clients.nuclei_client import NucleiClient
from core.services.scan_orchestrator import ScanOrchestrator
from core.services.js_bundle_scan_orchestrator import JsBundleScanOrchestrator
from core.services.js_domain_scan_orchestrator import JsDomainScanOrchestrator
from core.services.gitlab_scan_orchestrator import GitLabScanOrchestrator
from core.services.domain_hosts_scan_orchestrator import DomainHostsScanOrchestrator
from core.services.exposure_scan_orchestrator import ExposureScanOrchestrator
from core.services.postman_scan_orchestrator import PostmanScanOrchestrator

logger = getLogger(__name__)

GITLAB_SCAN_TYPES = (
    Scan.ScanTypes.GITLAB_GROUP,
    Scan.ScanTypes.GITLAB_INSTANCE,
    Scan.ScanTypes.GITLAB_SEARCH_PROJECTS,
)

POSTMAN_SCAN_TYPES = (
    Scan.ScanTypes.POSTMAN_SEARCH,
    Scan.ScanTypes.POSTMAN_WORKSPACE,
)


@shared_task
def run_scan_task(scan_id):
    """Celery task for the scanning"""
    logger.info(
        f"event=celery_task_received task={run_scan_task.name} scan_id={scan_id}"
    )

    scan = None
    integration = None

    try:
        logger.info(f"event=scan_started scan_id={scan_id}")
        scan = Scan.objects.get(id=scan_id)
        scan.status = Scan.ScanStatus.INPROGRESS
        scan.save()

        # A website scan does not use GitHub, so it needs no integration and no
        # token check. Every other scan type continues below, unchanged.
        if scan.type in (Scan.ScanTypes.JS_BUNDLES, Scan.ScanTypes.JS_DOMAIN):
            if scan.type == Scan.ScanTypes.JS_DOMAIN:
                JsDomainScanOrchestrator(
                    scan=scan,
                    subfinder_client=SubfinderClient(),
                    # Many of a domain's hosts no longer answer. A shorter
                    # wait per connection keeps a large domain scan moving.
                    collector=JsBundleCollector(http_client=SafeHttpClient(timeout=8)),
                    trufflehog_client=TruffleHogClient(),
                ).run()
            else:
                JsBundleScanOrchestrator(
                    scan=scan,
                    collector=JsBundleCollector(),
                    trufflehog_client=TruffleHogClient(),
                ).run()

            scan.status = Scan.ScanStatus.COMPLETED
            scan.completed_at = timezone.now()
            scan.save()
            logger.info(f"event=scan_completed scan_id={scan_id}")
            return

        # A domain hosts scan fills the asset inventory. It uses no GitHub
        # token and runs no secret scanner.
        if scan.type == Scan.ScanTypes.DOMAIN_HOSTS:
            DomainHostsScanOrchestrator(
                scan=scan,
                subfinder_client=SubfinderClient(),
                probe_client=HostProbeClient(),
            ).run()

            scan.status = Scan.ScanStatus.COMPLETED
            scan.completed_at = timezone.now()
            scan.save()
            logger.info(f"event=scan_completed scan_id={scan_id}")
            return

        # An exposure scan runs nuclei over the domain's saved hosts. It uses
        # no GitHub token either.
        if scan.type == Scan.ScanTypes.DOMAIN_EXPOSURES:
            ExposureScanOrchestrator(scan=scan, nuclei_client=NucleiClient()).run()

            scan.status = Scan.ScanStatus.COMPLETED
            scan.completed_at = timezone.now()
            scan.save()
            logger.info(f"event=scan_completed scan_id={scan_id}")
            return

        # A Postman scan reads public workspaces with the user's Postman key.
        if scan.type in POSTMAN_SCAN_TYPES:
            run_postman_scan(scan)

            scan.status = Scan.ScanStatus.COMPLETED
            scan.completed_at = timezone.now()
            scan.save()
            logger.info(f"event=scan_completed scan_id={scan_id}")
            return

        # A GitLab scan reads public projects and does not use GitHub either.
        if scan.type in GITLAB_SCAN_TYPES:
            run_gitlab_scan(scan)

            scan.status = Scan.ScanStatus.COMPLETED
            scan.completed_at = timezone.now()
            scan.save()
            logger.info(f"event=scan_completed scan_id={scan_id}")
            return

        integration = UserIntegration.objects.filter(
            user=scan.user, provider=UserIntegration.Provider.GITHUB
        ).first()

        github_token = integration.get_token()

        logger.info(
            f"event=scan_preflight_validation scan_id={scan_id} integration_id={integration.id}"
        )
        is_valid, error_message = validate_github_integration(github_token)

        if not is_valid:
            integration.status = UserIntegration.Status.FAILED
            integration.error_message = error_message
            integration.last_validated_at = timezone.now()
            integration.save()

            logger.error(
                f"event=scan_preflight_failed scan_id={scan_id} integration_id={integration.id} reason={error_message}"
            )

            scan.status = Scan.ScanStatus.FAILED
            scan.save()

            raise ValueError(f"GitHub token validation failed: {error_message}")

        integration.last_validated_at = timezone.now()
        integration.save()

        logger.info(
            f"event=scan_preflight_passed scan_id={scan_id} integration_id={integration.id}"
        )

        orchestrator = ScanOrchestrator(
            scan=scan,
            github_client=GitHubClient(token=github_token),
            trufflehog_client=TruffleHogClient(),
        )

        orchestrator.run()

        scan.status = Scan.ScanStatus.COMPLETED
        scan.completed_at = timezone.now()
        scan.save()
        logger.info(f"event=scan_completed scan_id={scan_id}")

    except GitHubAuthError as e:
        logger.error(
            f"event=scan_auth_failed scan_id={scan_id} error={e}", exc_info=True
        )

        if integration:
            integration.status = UserIntegration.Status.FAILED
            integration.error_message = "GitHub token is invalid or expired"
            integration.last_validated_at = timezone.now()
            integration.save()

            logger.info(
                f"event=integration_marked_failed integration_id={integration.id} reason=auth_error"
            )

        if scan:
            scan.status = Scan.ScanStatus.FAILED
            scan.save()

        raise

    except Exception as e:
        logger.error(f"event=scan_failed scan_id={scan_id} error={e}", exc_info=True)
        if scan:
            scan.status = Scan.ScanStatus.FAILED
            scan.save()
        raise


def run_gitlab_scan(scan):
    """Run a GitLab group or instance scan

    The user's GitLab token is optional. It is used for gitlab.com only and is
    never given to the client of a self-hosted instance.
    """
    if scan.type == Scan.ScanTypes.GITLAB_GROUP:
        host, _ = parse_group_target(scan.value)
    elif scan.type == Scan.ScanTypes.GITLAB_INSTANCE:
        host = scan.value
    else:
        # A project search always runs on gitlab.com.
        host = GITLAB_COM

    gitlab_integration = None
    token = None
    if host == GITLAB_COM:
        gitlab_integration = UserIntegration.objects.filter(
            user=scan.user,
            provider=UserIntegration.Provider.GITLAB,
            status=UserIntegration.Status.CONNECTED,
        ).first()
        if gitlab_integration:
            token = gitlab_integration.get_token()

    try:
        GitLabScanOrchestrator(
            scan=scan,
            gitlab_client=GitLabClient(host=host, token=token),
            trufflehog_client=TruffleHogClient(),
        ).run()
    except GitLabAuthError:
        if gitlab_integration:
            gitlab_integration.status = UserIntegration.Status.FAILED
            gitlab_integration.error_message = "GitLab token is invalid or expired"
            gitlab_integration.last_validated_at = timezone.now()
            gitlab_integration.save()
            logger.info(
                f"event=integration_marked_failed integration_id={gitlab_integration.id} reason=auth_error"
            )
        raise


def run_postman_scan(scan):
    """Run a Postman workspace or workspace search scan

    The key is the user's own Postman API key. It goes to the Postman API and
    to TruffleHog's Postman source, nowhere else.
    """
    postman_integration = UserIntegration.objects.filter(
        user=scan.user,
        provider=UserIntegration.Provider.POSTMAN,
        status=UserIntegration.Status.CONNECTED,
    ).first()

    if not postman_integration:
        raise ValueError("Postman integration is not connected")

    token = postman_integration.get_token()

    try:
        PostmanScanOrchestrator(
            scan=scan,
            postman_client=PostmanClient(token=token),
            trufflehog_client=TruffleHogClient(),
            token=token,
        ).run()
    except PostmanAuthError:
        postman_integration.status = UserIntegration.Status.FAILED
        postman_integration.error_message = "Postman API key is invalid or expired"
        postman_integration.last_validated_at = timezone.now()
        postman_integration.save()
        logger.info(
            f"event=integration_marked_failed integration_id={postman_integration.id} reason=auth_error"
        )
        raise
