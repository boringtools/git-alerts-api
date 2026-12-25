import requests
from logging import getLogger
from celery import shared_task
from django.utils import timezone
from .models import UserIntegration

logger = getLogger(__name__)

@shared_task
def run_validation_task(integration_id):
    """Celery task for performing integration token validation"""
    logger.info(
        f"event=celery_task_received task={run_validation_task.name} integration_id={integration_id}"
    )
    try:
        logger.info(
            f"event=integration_validation_started integration_id={integration_id}"
        )

        integration = UserIntegration.objects.get(id=integration_id)
        integration.status = UserIntegration.Status.PENDING
        integration.save()

        if integration.provider == "github":
            is_valid, error_message = validate_github_integration(integration.get_token())

            if is_valid:
                integration.status = UserIntegration.Status.CONNECTED
                integration.error_message = ''
            else:
                integration.status = UserIntegration.Status.FAILED
                integration.error_message = error_message

        elif integration.provider == "gitlab":
            is_valid, error_message = validate_gitlab_integration(integration.get_token())

            if is_valid:
                integration.status = UserIntegration.Status.CONNECTED
                integration.error_message = ''
            else:
                integration.status = UserIntegration.Status.FAILED
                integration.error_message = error_message

        elif integration.provider == "postman":
            is_valid, error_message = validate_postman_integration(integration.get_token())

            if is_valid:
                integration.status = UserIntegration.Status.CONNECTED
                integration.error_message = ''
            else:
                integration.status = UserIntegration.Status.FAILED
                integration.error_message = error_message

        elif integration.provider == "slack":
            if validate_slack_integration(integration.get_token()):
                integration.status = UserIntegration.Status.CONNECTED
                integration.error_message = ''
            else:
                integration.status = UserIntegration.Status.FAILED
                integration.error_message = 'Slack token validation failed'

        else:
            integration.status = UserIntegration.Status.FAILED
            integration.error_message = 'Unknown provider'

        # Update last_validated_at timestamp
        integration.last_validated_at = timezone.now()
        integration.save()

        logger.info(
            f"event=integration_validation_completed integration_id={integration_id} status={integration.status}"
        )
    except Exception as e:
        logger.error(
            f"event=integration_validation_failed integration_id={integration_id} error={e}"
        )
        raise

def validate_github_integration(github_token: str) -> tuple[bool, str]:
    """
    Validate GitHub integration token
    Returns: (is_valid, error_message)
    """
    try:
        url = "https://api.github.com/user"
        headers = {
            'Authorization': f'token {github_token}',
            'Accept': 'application/vnd.github.v3+json'
        }

        response = requests.get(url=url, headers=headers, timeout=10)

        if response.status_code == 200:
            return (True, '')
        elif response.status_code == 401:
            return (False, 'Token is invalid or expired')
        elif response.status_code == 403:
            return (False, 'Token lacks required permissions')
        else:
            return (False, f'GitHub API error: {response.status_code}')

    except requests.RequestException as e:
        logger.error(
            f"event=validate_github_integration_failed error={e}",
            exc_info=True
        )
        return (False, f'Network error: {str(e)}')
    except Exception as e:
        logger.error(
            f"event=validate_github_integration_failed error={e}",
            exc_info=True
        )
        return (False, f'Validation error: {str(e)}')

def validate_gitlab_integration(gitlab_token: str) -> tuple[bool, str]:
    """
    Validate a GitLab token against gitlab.com
    Returns: (is_valid, error_message)

    The token is only ever used for gitlab.com, so that is the only host it is
    checked against.
    """
    try:
        response = requests.get(
            url="https://gitlab.com/api/v4/user",
            headers={"PRIVATE-TOKEN": gitlab_token},
            timeout=10,
            allow_redirects=False,
        )

        if response.status_code == 200:
            return (True, '')
        elif response.status_code == 401:
            return (False, 'Token is invalid or expired')
        elif response.status_code == 403:
            return (False, 'Token lacks required permissions (read_api)')
        else:
            return (False, f'GitLab API error: {response.status_code}')

    except requests.RequestException as e:
        logger.error(
            f"event=validate_gitlab_integration_failed error={type(e).__name__}"
        )
        return (False, f'Network error: {type(e).__name__}')


def validate_postman_integration(postman_token: str) -> tuple[bool, str]:
    """
    Validate a Postman API key against api.postman.com
    Returns: (is_valid, error_message)
    """
    try:
        response = requests.get(
            url="https://api.postman.com/me",
            headers={"X-Api-Key": postman_token},
            timeout=10,
            allow_redirects=False,
        )

        if response.status_code == 200:
            return (True, '')
        elif response.status_code in (401, 403):
            return (False, 'API key is invalid or expired')
        else:
            return (False, f'Postman API error: {response.status_code}')

    except requests.RequestException as e:
        logger.error(
            f"event=validate_postman_integration_failed error={type(e).__name__}"
        )
        return (False, f'Network error: {type(e).__name__}')


def validate_slack_integration(slack_token: str) -> bool:
    """Validates Slack token against the auth.test API"""
    try:
        response = requests.post(
            "https://slack.com/api/auth.test",
            headers={"Authorization": f"Bearer {slack_token}"},
            timeout=10,
        )
        return response.json().get("ok", False)
    except Exception:
        return False