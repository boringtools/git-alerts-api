"""SystemSettings is a single row that every scan reads."""
import pytest

from core.models import RepoScanHistory, SystemSettings

pytestmark = pytest.mark.django_db


class TestSystemSettings:
    def test_defaults(self):
        settings = SystemSettings.get_settings()

        assert settings.skip_recent_days == 15
        assert settings.verified_only is True
        assert settings.org_repos_only is False

    def test_get_settings_always_returns_the_same_row(self):
        first = SystemSettings.get_settings()
        first.skip_recent_days = 3
        first.save()

        assert SystemSettings.get_settings().skip_recent_days == 3
        assert SystemSettings.objects.count() == 1

    def test_a_second_instance_overwrites_the_first(self):
        SystemSettings.get_settings()

        SystemSettings(skip_recent_days=99).save()

        assert SystemSettings.objects.count() == 1
        assert SystemSettings.objects.get().pk == 1
        assert SystemSettings.get_settings().skip_recent_days == 99

    def test_delete_keeps_the_row(self):
        settings = SystemSettings.get_settings()

        settings.delete()

        assert SystemSettings.objects.filter(pk=1).exists()

    def test_str(self):
        assert str(SystemSettings.get_settings()) == "System Settings"


class TestRepoScanHistory:
    def test_str_and_default_status(self):
        record = RepoScanHistory.objects.create(repository="https://github.com/acme/app")

        assert record.status == RepoScanHistory.ScanStatus.COMPLETED
        assert record.findings_count == 0
        assert str(record) == "https://github.com/acme/app - completed"
