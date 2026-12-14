"""URL configuration for Spotter Weather-Aware Truck Routing."""

from django.urls import include, path

urlpatterns = [
    path("api/", include("routing.urls")),
]
