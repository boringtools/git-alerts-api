from django.contrib.auth.models import User
from django.db import models

class Scan(models.Model):
    """Scan model for user initiated scans"""

    class ScanTypes(models.TextChoices):
        ORG_REPOS = "org_repos", "GitHub: Organization Repositories"
        ORG_USERS = "org_users", "GitHub: Organization Members"
        SEARCH_CODE = "search_code", "GitHub: Code Search"
        SEARCH_COMMITS = "search_commits", "GitHub: Commit Search"
        SEARCH_ISSUES = "search_issues", "GitHub: Issue Search"
        SEARCH_REPOS = "search_repos", "GitHub: Repository Search"
        SEARCH_USERS = "search_users", "GitHub: User Search"
        JS_BUNDLES = "js_bundles", "Website JavaScript: Single Site"
        JS_DOMAIN = "js_domain", "Website JavaScript: Domain and Sub-domains"
        GITLAB_GROUP = "gitlab_group", "GitLab: Group"
        GITLAB_INSTANCE = "gitlab_instance", "GitLab: Self-Hosted Instance"
        GITLAB_SEARCH_PROJECTS = "gitlab_search_projects", "GitLab: Project Search"
        DOMAIN_HOSTS = "domain_hosts", "Assets: Host Discovery"
        DOMAIN_EXPOSURES = "domain_exposures", "Assets: Exposure Scan"
        POSTMAN_SEARCH = "postman_search", "Postman: Workspace Search"
        POSTMAN_WORKSPACE = "postman_workspace", "Postman: Workspace"

    class ScanStatus(models.TextChoices):
        QUEUED = "queued", "Queued"
        INPROGRESS = "in_progress", "In Progress"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"
    
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name="scans")
    type = models.CharField(max_length=255,choices=ScanTypes.choices, default=ScanTypes.ORG_REPOS)
    value = models.CharField(max_length=255)
    status = models.CharField(max_length=255, choices=ScanStatus.choices, default=ScanStatus.QUEUED)

    total_repositories = models.IntegerField(default=0)
    total_findings = models.IntegerField(default=0)

    ignored_repositories = models.IntegerField(default=0)
    ignored_findings = models.IntegerField(default=0)

    scanned_repositories = models.IntegerField(default=0)
    
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    def __str__(self):
        return f"{self.user.username} - {self.type} - {self.value} - {self.status}"
    
    class Meta:
        verbose_name = "Scan"
        verbose_name_plural = "Scans"
        ordering = ["-created_at"]


