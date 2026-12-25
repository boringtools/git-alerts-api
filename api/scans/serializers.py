from rest_framework import serializers
from .models import Scan
from integrations.models import UserIntegration
from core.clients.safe_http import normalize_hostname

class ScanSerializer(serializers.ModelSerializer):
    """Serializer for scan model with user validation"""
    user = serializers.CharField(source="user.username", read_only=True)

    class Meta:
        model = Scan
        fields = "__all__"
        read_only_fields = [
            "user", "status",
            "total_repositories", "total_findings",
            "ignored_repositories", "ignored_findings",
            "scanned_repositories",
            "created_at", "updated_at", "completed_at"
        ]
    
    def validate(self, attrs):
        """Validate that no duplicate active scan exists for the same type and value"""
        user = self.context["request"].user
        type = attrs.get("type")
        value = attrs.get("value")

        # A website scan does not use GitHub. Its value must be a bare public
        # hostname, because the worker is going to send requests to it.
        is_js_scan = type in (Scan.ScanTypes.JS_BUNDLES, Scan.ScanTypes.JS_DOMAIN)

        if is_js_scan:
            try:
                value = normalize_hostname(value)
            except ValueError:
                raise serializers.ValidationError(
                    "For a JavaScript scan the value must be a hostname "
                    "such as app.example.com, without a scheme, port or path."
                )
            attrs["value"] = value

        github_integration = UserIntegration.objects.filter(
            user=user,
            provider=UserIntegration.Provider.GITHUB
        ).first()

        if not is_js_scan and (
            not github_integration or github_integration.status != UserIntegration.Status.CONNECTED
        ):
            raise serializers.ValidationError(
                "GitHub integration is not connected. Please connect via /integrations/ first"
            )

        is_scan_exists = Scan.objects.filter(
            user=user,
            type=type,
            value=value,
            status__in=["queued", "in_progress"]
        ).exists()
        
        if is_scan_exists:
            raise serializers.ValidationError(
                "A scan for this target already queued or in progress."
            )
        
        return attrs