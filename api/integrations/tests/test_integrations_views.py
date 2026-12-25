"""Integration endpoints store third-party tokens. These tests pin that a token
is encrypted at rest, never returned, and never reachable by another user."""
from unittest import mock

import pytest

from integrations.models import UserIntegration

pytestmark = pytest.mark.django_db

TOKEN = "ghp_exampletoken0123456789"


@pytest.fixture
def queue():
    """Capture the Celery dispatch so no broker is needed."""
    with mock.patch("integrations.views.run_validation_task.delay") as delay:
        yield delay


class TestCreate:
    def test_saves_the_integration_and_queues_validation(self, auth_client, user, queue):
        response = auth_client.post(
            "/integrations/", {"provider": "github", "token": TOKEN}, format="json"
        )

        assert response.status_code == 201
        integration = UserIntegration.objects.get()
        assert integration.user == user
        assert integration.provider == "github"
        assert integration.status == UserIntegration.Status.DISCONNECTED
        queue.assert_called_once_with(integration.id)

    def test_token_is_encrypted_at_rest(self, auth_client, queue):
        auth_client.post("/integrations/", {"provider": "github", "token": TOKEN}, format="json")

        integration = UserIntegration.objects.get()
        assert TOKEN not in integration.token_encrypted
        assert integration.get_token() == TOKEN

    def test_token_is_never_returned(self, auth_client, queue):
        created = auth_client.post(
            "/integrations/", {"provider": "github", "token": TOKEN}, format="json"
        )
        listed = auth_client.get("/integrations/")
        stored = UserIntegration.objects.get().token_encrypted

        for response in (created, listed):
            body = response.content.decode()
            assert TOKEN not in body
            assert stored not in body
            assert "token" not in body

    def test_response_fields(self, auth_client, queue):
        response = auth_client.post(
            "/integrations/", {"provider": "github", "token": TOKEN}, format="json"
        )

        assert set(response.json()) == {
            "id",
            "user",
            "provider",
            "status",
            "last_validated_at",
            "error_message",
            "created_at",
            "updated_at",
        }
        assert response.json()["user"] == "alice"

    def test_saving_again_replaces_the_token_instead_of_adding_a_row(
        self, auth_client, queue
    ):
        auth_client.post("/integrations/", {"provider": "github", "token": TOKEN}, format="json")
        auth_client.post(
            "/integrations/", {"provider": "github", "token": "ghp_rotatedtoken9876543210"},
            format="json",
        )

        integration = UserIntegration.objects.get()
        assert integration.get_token() == "ghp_rotatedtoken9876543210"
        assert queue.call_count == 2

    def test_each_provider_gets_its_own_row(self, auth_client, queue):
        auth_client.post("/integrations/", {"provider": "github", "token": TOKEN}, format="json")
        auth_client.post(
            "/integrations/", {"provider": "slack", "token": "xoxb-example-token"}, format="json"
        )

        assert set(UserIntegration.objects.values_list("provider", flat=True)) == {
            "github",
            "slack",
        }

    def test_status_cannot_be_set_by_the_client(self, auth_client, queue):
        auth_client.post(
            "/integrations/",
            {"provider": "github", "token": TOKEN, "status": "connected", "error_message": "x"},
            format="json",
        )

        integration = UserIntegration.objects.get()
        assert integration.status == UserIntegration.Status.DISCONNECTED
        assert integration.error_message == ""

    @pytest.mark.parametrize(
        "payload",
        [
            {"provider": "github", "token": "short"},
            {"provider": "github", "token": ""},
            {"provider": "github"},
            {"provider": "bitbucket", "token": TOKEN},
            {"token": TOKEN},
        ],
    )
    def test_invalid_input_is_rejected(self, auth_client, queue, payload):
        response = auth_client.post("/integrations/", payload, format="json")

        assert response.status_code == 400
        assert UserIntegration.objects.count() == 0
        queue.assert_not_called()


class TestList:
    def test_lists_only_the_callers_integrations(
        self, auth_client, user, other_user, make_integration
    ):
        mine = make_integration(user)
        make_integration(other_user)

        response = auth_client.get("/integrations/")

        assert [row["id"] for row in response.json()] == [mine.id]

    def test_response_is_a_plain_list(self, auth_client):
        """Only scans and findings are paginated. Integrations and ignore rules
        are small, bounded lists and stay plain arrays."""
        assert auth_client.get("/integrations/").json() == []


class TestValidate:
    def test_queues_validation_for_the_callers_integration(
        self, auth_client, connected_github_integration, queue
    ):
        response = auth_client.post(f"/integrations/{connected_github_integration.id}/validate/")

        assert response.status_code == 202
        assert response.json() == {
            "message": "Validation started",
            "integration_id": connected_github_integration.id,
            "provider": "github",
            "status": "pending",
        }
        queue.assert_called_once_with(connected_github_integration.id)

    def test_unknown_integration_is_404(self, auth_client, queue):
        assert auth_client.post("/integrations/999999/validate/").status_code == 404
        queue.assert_not_called()


class TestTenantIsolation:
    def test_cannot_trigger_validation_of_another_users_integration(
        self, other_client, connected_github_integration, queue
    ):
        response = other_client.post(
            f"/integrations/{connected_github_integration.id}/validate/"
        )

        assert response.status_code == 404
        queue.assert_not_called()

    def test_saving_a_token_does_not_touch_another_users_integration(
        self, other_client, connected_github_integration, queue
    ):
        other_client.post(
            "/integrations/", {"provider": "github", "token": "ghp_attackertoken00000000"},
            format="json",
        )

        connected_github_integration.refresh_from_db()
        assert connected_github_integration.get_token() == "ghp_test_token_0123456789"
        assert UserIntegration.objects.count() == 2


class TestModel:
    def test_str(self, connected_github_integration):
        assert str(connected_github_integration) == "alice - github - connected"

    def test_new_integration_is_disconnected(self, user):
        integration = UserIntegration(user=user, provider="github")
        integration.set_token(TOKEN)
        integration.save()

        assert integration.status == UserIntegration.Status.DISCONNECTED
        assert integration.last_validated_at is None
