from django.contrib import admin

from .models import Asset


@admin.register(Asset)
class AssetAdmin(admin.ModelAdmin):
    list_display = ("host", "domain", "state", "http_status", "title", "user", "last_seen")
    list_filter = ("state", "user")
    search_fields = ("host", "domain", "title", "server", "cname")
    ordering = ("domain", "host")
