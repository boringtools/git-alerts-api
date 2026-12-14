"""Finding and ignore-rule model behaviour."""
import pytest
from django.db import IntegrityError, transaction

from findings.models import Finding, IgnoreFindingDomain, IgnoreFindingType

pytestmark = pytest.mark.django_db


def test_finding_defaults_and_str(finding):
    assert finding.validated is False
    assert str(finding) == "AWS - AKIAEXAMPLEEXAMPLE00 - Dev One <dev@acme.test>"


def test_newest_finding_comes_first(scan, make_finding):
    first = make_finding(scan, value="first")
    second = make_finding(scan, value="second")

    assert list(Finding.objects.all()) == [second, first]


def test_deleting_a_scan_deletes_its_findings(scan, finding):
    scan.delete()

    assert Finding.objects.count() == 0


def test_long_secret_values_are_stored_whole(scan, make_finding):
    private_key = "-----BEGIN RSA PRIVATE KEY-----\n" + "A" * 5000

    saved = make_finding(scan, value=private_key)

    saved.refresh_from_db()
    assert saved.value == private_key


@pytest.mark.parametrize(
    "model, field", [(IgnoreFindingType, "type"), (IgnoreFindingDomain, "domain")]
)
def test_ignore_rules_are_unique(model, field):
    model.objects.create(**{field: "acme.test"})

    with pytest.raises(IntegrityError), transaction.atomic():
        model.objects.create(**{field: "acme.test"})


def test_ignore_rule_str():
    assert str(IgnoreFindingType(type="AWS")) == "AWS"
    assert str(IgnoreFindingDomain(domain="acme.test")) == "acme.test"
