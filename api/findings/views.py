from logging import getLogger
from django.db.models import Count, Max, Q
from rest_framework import generics
from rest_framework.permissions import IsAuthenticated
from .serializers import (
    FindingSerializer,
    FindingSourceSerializer,
    IgnoreFindingTypeSerializer,
    IgnoreFindingDomainSerializer,
)
from . models import Finding, IgnoreFindingType, IgnoreFindingDomain
from core.pagination import StandardPagination

logger = getLogger(__name__)

class FindingView(generics.ListAPIView):
    "API view for listing findings"
    serializer_class = FindingSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = StandardPagination

    filterset_fields = [
        "kind", "severity", "type", "value", "email", "repository", "scan", "validated", "created_at"
    ]
    search_fields = ["repository", "email", "description", "value", "commit_hash"]
    ordering_fields = ["created_at", "type", "repository", "email", "kind", "severity"]

    def get_queryset(self):
        return Finding.objects.filter(scan__user=self.request.user).select_related("scan")

class FindingSourceView(generics.ListAPIView):
    """API view for listing where the user's findings were found, with counts"""
    serializer_class = FindingSourceSerializer
    permission_classes = [IsAuthenticated]
    pagination_class = StandardPagination

    filterset_fields = ["kind", "validated"]
    search_fields = ["repository"]
    ordering_fields = ["repository", "total", "unvalidated", "last_found"]

    def get_queryset(self):
        return (
            Finding.objects.filter(scan__user=self.request.user)
            .values("repository")
            .annotate(
                total=Count("id"),
                unvalidated=Count("id", filter=Q(validated=False)),
                secrets=Count("id", filter=Q(kind=Finding.Kind.SECRET)),
                exposures=Count("id", filter=Q(kind=Finding.Kind.EXPOSURE)),
                # A source is nearly always found by one type of scan. When
                # two types found it, one of them is named.
                scan_type=Max("scan__type"),
                last_found=Max("created_at"),
            )
            .order_by("-last_found", "repository")
        )

class FindingDetailsView(generics.RetrieveUpdateDestroyAPIView):
    """API view for retrieving and deleting individual findings"""
    serializer_class = FindingSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        """Returns individual finding belongs to the user"""
        return Finding.objects.filter(scan__user=self.request.user).select_related("scan")

class IgnoreFindingTypeView(generics.ListCreateAPIView):
    """API view for the ignored finding types"""
    queryset = IgnoreFindingType.objects.all()
    serializer_class = IgnoreFindingTypeSerializer
    permission_classes = [IsAuthenticated]

class IgnoreFindingTypeDetailsView(generics.RetrieveDestroyAPIView):
    """API view for retrieving and deleting ignored finding types"""
    serializer_class = IgnoreFindingTypeSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        """Returns the individual ignored finding type """
        return IgnoreFindingType.objects.filter(id=self.kwargs["pk"])
    
class IgnoreFindingDomainView(generics.ListCreateAPIView):
    """API view for the ignored finding domains"""
    queryset = IgnoreFindingDomain.objects.all()
    serializer_class = IgnoreFindingDomainSerializer
    permission_classes = [IsAuthenticated]

class IgnoredFindingDomainDetailView(generics.RetrieveDestroyAPIView):
    """API view for retreving and deleting ignored finding domains"""
    serializer_class = IgnoreFindingDomainSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return IgnoreFindingDomain.objects.filter(id=self.kwargs["pk"])
