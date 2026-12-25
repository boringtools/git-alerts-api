from rest_framework import serializers

from .models import Asset


class AssetSerializer(serializers.ModelSerializer):
    """Read-only view of an asset. Assets are written by scans only."""

    class Meta:
        model = Asset
        fields = [
            "id", "scan", "domain", "host", "state", "ip", "cname", "http_status",
            "title", "server", "redirect_to", "error",
            "first_seen", "last_seen", "last_probed_at",
        ]
        read_only_fields = fields


class AssetDomainSerializer(serializers.Serializer):
    """One scanned domain with the number of its hosts in each state"""

    domain = serializers.CharField()
    total = serializers.IntegerField()
    live = serializers.IntegerField()
    unreachable = serializers.IntegerField()
    unresolved = serializers.IntegerField()
    internal = serializers.IntegerField()
    unprobed = serializers.IntegerField()
    last_seen = serializers.DateTimeField()
