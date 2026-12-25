from django.contrib.auth.models import User
from django.db import models

from scans.models import Scan


class Asset(models.Model):
    """One hostname a user's scans have found, and what the last probe saw

    The inventory outlives the scans that fill it: deleting a scan keeps its
    assets. A host is stored once per user and updated on every later scan,
    so `first_seen` and `last_seen` show how long it has been known.
    """

    class State(models.TextChoices):
        UNPROBED = "unprobed", "Not probed"
        LIVE = "live", "Live"
        UNREACHABLE = "unreachable", "Unreachable"
        UNRESOLVED = "unresolved", "Unresolved"
        INTERNAL = "internal", "Internal address"

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="assets")
    # The last scan that saw this host.
    scan = models.ForeignKey(
        Scan, on_delete=models.SET_NULL, null=True, blank=True, related_name="assets"
    )

    # The domain that was scanned, and the host found under it.
    domain = models.CharField(max_length=253, db_index=True)
    host = models.CharField(max_length=253)

    state = models.CharField(
        max_length=32, choices=State.choices, default=State.UNPROBED, db_index=True
    )
    ip = models.GenericIPAddressField(null=True, blank=True)
    # The names the host is an alias for, in order, joined by ", ". Untrusted.
    cname = models.CharField(max_length=1024, blank=True)
    http_status = models.IntegerField(null=True, blank=True)
    # Text taken from the host's response. Untrusted: display it, never act on it.
    title = models.CharField(max_length=255, blank=True)
    server = models.CharField(max_length=255, blank=True)
    redirect_to = models.CharField(max_length=2048, blank=True)
    error = models.CharField(max_length=255, blank=True)

    first_seen = models.DateTimeField(auto_now_add=True)
    last_seen = models.DateTimeField()
    last_probed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.host} - {self.state}"

    class Meta:
        verbose_name = "Asset"
        verbose_name_plural = "Assets"
        ordering = ["domain", "host"]
        constraints = [
            models.UniqueConstraint(fields=["user", "host"], name="unique_asset_per_user")
        ]
