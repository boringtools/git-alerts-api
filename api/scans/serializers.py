from rest_framework import serializers
from .models import Scan
from integrations.models import UserIntegration
from core.clients.gitlab_client import (
    GITLAB_COM,
    format_group_target,
    format_project_search,
    parse_group_target,
    parse_project_search,
)
from core.clients.postman_client import parse_search_term, parse_workspace_target
from core.clients.safe_http import normalize_hostname
from assets.models import Asset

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

        # A domain hosts scan does not use GitHub either. The worker looks the
        # domain up and sends requests to its hosts, so it must be a hostname.
        is_domain_hosts_scan = type == Scan.ScanTypes.DOMAIN_HOSTS

        if is_domain_hosts_scan:
            try:
                value = normalize_hostname(value)
            except ValueError:
                raise serializers.ValidationError(
                    "For a domain hosts scan the value must be a domain "
                    "such as example.com, without a scheme, port or path."
                )
            attrs["value"] = value

        # An exposure scan runs nuclei over the hosts already saved for the
        # domain, so the domain must be in the user's asset inventory.
        is_exposure_scan = type == Scan.ScanTypes.DOMAIN_EXPOSURES

        if is_exposure_scan:
            try:
                value = normalize_hostname(value)
            except ValueError:
                raise serializers.ValidationError(
                    "For an exposure scan the value must be a domain "
                    "such as example.com, without a scheme, port or path."
                )
            domain = value[4:] if value.startswith("www.") else value
            if not Asset.objects.filter(user=user, domain=domain).exists():
                raise serializers.ValidationError(
                    f"No assets for {domain} yet. Run an Assets: Host Discovery "
                    "scan of this domain first."
                )
            attrs["value"] = value

        # A Postman scan reads public workspaces with the user's own Postman
        # API key, so that integration has to be connected. It uses no GitHub.
        is_postman_scan = type in (
            Scan.ScanTypes.POSTMAN_SEARCH,
            Scan.ScanTypes.POSTMAN_WORKSPACE,
        )

        if type == Scan.ScanTypes.POSTMAN_SEARCH:
            try:
                value = parse_search_term(value)
            except ValueError:
                raise serializers.ValidationError(
                    "For a Postman workspace search the value must be a search term "
                    "of 2 to 100 characters, such as a company or product name."
                )
            attrs["value"] = value

        if type == Scan.ScanTypes.POSTMAN_WORKSPACE:
            try:
                value = parse_workspace_target(value)
            except ValueError:
                raise serializers.ValidationError(
                    "For a Postman workspace scan the value must be a workspace id, or "
                    "a link that contains it (https://go.postman.co/workspace/<id>)."
                )
            attrs["value"] = value

        if is_postman_scan and not UserIntegration.objects.filter(
            user=user,
            provider=UserIntegration.Provider.POSTMAN,
            status=UserIntegration.Status.CONNECTED,
        ).exists():
            raise serializers.ValidationError(
                "Postman integration is not connected. Add a Postman API key "
                "via /integrations/ first"
            )

        # A GitLab scan reads public projects only. It needs no integration:
        # a GitLab token is optional and only raises the gitlab.com rate limit.
        is_gitlab_scan = type in (
            Scan.ScanTypes.GITLAB_GROUP,
            Scan.ScanTypes.GITLAB_INSTANCE,
            Scan.ScanTypes.GITLAB_SEARCH_PROJECTS,
        )

        if type == Scan.ScanTypes.GITLAB_SEARCH_PROJECTS:
            try:
                value = format_project_search(*parse_project_search(value))
            except ValueError:
                raise serializers.ValidationError(
                    "For a GitLab project search the value must be a search term of "
                    "3 to 100 characters, or topic:<name>."
                )
            attrs["value"] = value

        if type == Scan.ScanTypes.GITLAB_GROUP:
            try:
                value = format_group_target(*parse_group_target(value))
            except ValueError:
                raise serializers.ValidationError(
                    "For a GitLab group scan the value must be a group path such as "
                    "my-group/subgroup, or the group's https URL on a self-hosted GitLab."
                )
            attrs["value"] = value

        if type == Scan.ScanTypes.GITLAB_INSTANCE:
            try:
                value = normalize_hostname(value)
            except ValueError:
                raise serializers.ValidationError(
                    "For a GitLab instance scan the value must be a hostname such as "
                    "gitlab.example.com, without a scheme, port or path."
                )
            if value == GITLAB_COM:
                raise serializers.ValidationError(
                    "gitlab.com is too large to scan as a whole. Use a GitLab group scan."
                )
            attrs["value"] = value

        github_integration = UserIntegration.objects.filter(
            user=user,
            provider=UserIntegration.Provider.GITHUB
        ).first()

        needs_github = not (
            is_js_scan
            or is_gitlab_scan
            or is_domain_hosts_scan
            or is_exposure_scan
            or is_postman_scan
        )

        if needs_github and (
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