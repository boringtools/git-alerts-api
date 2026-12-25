from django.db import models
from scans.models import Scan

class Finding(models.Model):
    """Finding model for showing scan results"""

    class Kind(models.TextChoices):
        # A leaked credential found by the secret scanner.
        SECRET = "secret", "Secret"
        # Something a host exposes: an open panel, a served config file, a
        # dangling DNS record. It has no committer and no commit.
        EXPOSURE = "exposure", "Exposure"

    class Severity(models.TextChoices):
        INFO = "info", "Info"
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"
        CRITICAL = "critical", "Critical"

    scan = models.ForeignKey(Scan, on_delete=models.CASCADE, related_name="findings")
    kind = models.CharField(
        max_length=32, choices=Kind.choices, default=Kind.SECRET, db_index=True
    )
    # Set for exposures. Empty for secrets, which are not rated.
    severity = models.CharField(
        max_length=32, choices=Severity.choices, blank=True, default="", db_index=True
    )
    repository = models.CharField(max_length=512)
    type = models.CharField(max_length=512)
    value = models.TextField()
    description = models.CharField(max_length=512, blank=True)
    file = models.CharField(max_length=512)
    line = models.IntegerField(null=True, blank=True)

    # Empty when the finding did not come from a commit (website and exposure findings).
    email = models.CharField(max_length=255, blank=True)
    commit_hash = models.CharField(max_length=255, blank=True)
    commit_url = models.CharField(max_length=2048, null=True, blank=True)
    validated = models.BooleanField(default=False)

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"{self.type} - {self.value} - {self.email}"
    
    class Meta:
        verbose_name = "Finding"
        verbose_name_plural = "Findings"
        ordering = ["-created_at"]

class IgnoreFindingType(models.Model):
    """Model for managing ignored findings"""
    type = models.CharField(max_length=255, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.type}"
    
    class Meta:
        verbose_name = "Ignored Finding Type"
        verbose_name_plural = "Ignored Finding Types"
        ordering = ["type"]

class IgnoreFindingDomain(models.Model):
    """Model for managing ignored domains"""
    domain = models.CharField(max_length=255, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.domain}"
    
    class Meta:
        verbose_name = "Ignored Email Domain"
        verbose_name_plural = "Ignored Email Domains"
        ordering = ["domain"]




