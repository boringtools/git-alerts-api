from django.db.models import Count, Max, Q
from drf_spectacular.utils import extend_schema
from rest_framework import generics, status
from rest_framework.exceptions import NotFound
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from core.pagination import StandardPagination

from .models import Asset
from .serializers import AssetDomainSerializer, AssetSerializer


class AssetView(generics.ListAPIView):
    """API view for listing the hosts found by the user's scans"""

    serializer_class = AssetSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = StandardPagination

    filterset_fields = ["domain", "host", "state", "http_status", "scan"]
    search_fields = ["host", "domain", "title", "server", "cname"]
    ordering_fields = ["host", "domain", "state", "http_status", "first_seen", "last_seen"]

    def get_queryset(self):
        return Asset.objects.filter(user=self.request.user)


class AssetDomainView(generics.ListAPIView):
    """API view for listing the user's domains with host counts per state"""

    serializer_class = AssetDomainSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = StandardPagination

    search_fields = ["domain"]
    ordering_fields = ["domain", "total", "live", "unresolved", "last_seen"]

    def get_queryset(self):
        def hosts_in(state):
            return Count("id", filter=Q(state=state))

        return (
            Asset.objects.filter(user=self.request.user)
            .values("domain")
            .annotate(
                total=Count("id"),
                live=hosts_in(Asset.State.LIVE),
                unreachable=hosts_in(Asset.State.UNREACHABLE),
                unresolved=hosts_in(Asset.State.UNRESOLVED),
                internal=hosts_in(Asset.State.INTERNAL),
                unprobed=hosts_in(Asset.State.UNPROBED),
                last_seen=Max("last_seen"),
            )
            .order_by("domain")
        )


class AssetDetailsView(generics.RetrieveDestroyAPIView):
    """API view for retrieving and deleting individual assets"""

    serializer_class = AssetSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return Asset.objects.filter(user=self.request.user)


class AssetDomainDetailsView(APIView):
    """API view for deleting every asset of one domain"""

    permission_classes = [IsAuthenticated]

    @extend_schema(
        operation_id="assets_domains_destroy",
        request=None,
        responses={204: None},
        description="Delete all of the user's assets under the domain. Scans are kept.",
    )
    def delete(self, request, domain):
        # The domain is matched as stored, and only among the user's own rows.
        deleted, _ = Asset.objects.filter(user=request.user, domain=domain).delete()
        if not deleted:
            raise NotFound("No assets for this domain.")
        return Response(status=status.HTTP_204_NO_CONTENT)
