from django.urls import path

from .views import AssetDetailsView, AssetDomainDetailsView, AssetDomainView, AssetView

urlpatterns = [
    path('assets/', AssetView.as_view(), name='asset'),
    path('assets/domains/', AssetDomainView.as_view(), name='asset-domain'),
    path(
        'assets/domains/<str:domain>/',
        AssetDomainDetailsView.as_view(),
        name='asset-domain-details',
    ),
    path('assets/<int:pk>/', AssetDetailsView.as_view(), name='asset-details'),
]
