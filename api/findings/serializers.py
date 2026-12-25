from rest_framework import serializers
from .models import Finding, IgnoreFindingType, IgnoreFindingDomain

class FindingSerializer(serializers.ModelSerializer):
    """Serializer for finding model"""
    # The type of the scan that found it, so a client can tell a repository
    # finding from a website, Postman or host finding.
    scan_type = serializers.CharField(source="scan.type", read_only=True)

    class Meta:
        model = Finding
        fields = "__all__"
        read_only_fields = [
            "kind", "severity",
            "repository", "type", "value", "description",
            "file", "line", "email", "commit_hash", "commit_url",
            "scan", "created_at", "updated_at"
        ]

class IgnoreFindingTypeSerializer(serializers.ModelSerializer):
    """Serializer for ignore finding type model"""
    class Meta:
        model = IgnoreFindingType
        fields = "__all__"
        read_only_fields = [
            "created_at"
        ]

class IgnoreFindingDomainSerializer(serializers.ModelSerializer):
    """Serializer for ignore finding domain model"""
    class Meta:
        model = IgnoreFindingDomain
        fields = "__all__"
        read_only_fields = [
            "created_at"
        ]

class FindingSourceSerializer(serializers.Serializer):
    """One place findings were found in, with the number of its findings

    `repository` is a repository, a GitLab project, a website, a Postman
    workspace or a host, depending on the scan that found them.
    """

    repository = serializers.CharField()
    scan_type = serializers.CharField()
    total = serializers.IntegerField()
    unvalidated = serializers.IntegerField()
    secrets = serializers.IntegerField()
    exposures = serializers.IntegerField()
    last_found = serializers.DateTimeField()
