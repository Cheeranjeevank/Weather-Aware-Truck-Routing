"""DRF serializers for Spotter Weather-Aware Truck Routing API validation."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from rest_framework import serializers

from .polyline_sampler import parse_iso_utc


class LocationField(serializers.Field):
    """Accept either a plain text place name or a structured {label, lat, lon} object."""

    def to_internal_value(self, data: Any) -> str | dict[str, Any]:
        if isinstance(data, str):
            cleaned = data.strip()
            if not cleaned:
                raise serializers.ValidationError("Location string cannot be empty.")
            return cleaned

        if isinstance(data, dict):
            lat = data.get("lat")
            lon = data.get("lon")
            label = data.get("label") or data.get("query") or ""
            if lat is not None and lon is not None:
                try:
                    lat_f = float(lat)
                    lon_f = float(lon)
                except (TypeError, ValueError) as exc:
                    raise serializers.ValidationError(
                        "Location lat and lon must be valid numbers."
                    ) from exc
                if not (-90.0 <= lat_f <= 90.0) or not (-180.0 <= lon_f <= 180.0):
                    raise serializers.ValidationError(
                        "Location coordinates out of valid geographic bounds."
                    )
                return {
                    "label": str(label).strip() or f"{lat_f:.4f}, {lon_f:.4f}",
                    "short_name": str(data.get("short_name") or label).strip(),
                    "lat": lat_f,
                    "lon": lon_f,
                    "provider": str(data.get("provider") or "provided"),
                }
            if str(label).strip():
                return str(label).strip()
            raise serializers.ValidationError(
                "Location object must include coordinates (lat/lon) or label."
            )

        raise serializers.ValidationError(
            "Location must be a string or {label, lat, lon} object."
        )

    def to_representation(self, value: Any) -> Any:
        return value


def _default_departure_utc() -> datetime:
    now = datetime.now(timezone.utc)
    return (now + timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)


class AnalyzeRouteRequestSerializer(serializers.Serializer):
    """Validate route weather analysis requests."""

    origin = LocationField()
    destination = LocationField()
    departure_time = serializers.CharField(required=False, allow_blank=True)
    load_weight_lbs = serializers.FloatField(min_value=0.01)
    sample_interval_miles = serializers.IntegerField(default=25)

    def validate_departure_time(self, value: str) -> datetime:
        cleaned = value.strip()
        if not cleaned:
            return _default_departure_utc()
        try:
            return parse_iso_utc(cleaned)
        except ValueError as exc:
            raise serializers.ValidationError(
                "departure_time must be a valid ISO-8601 datetime string."
            ) from exc

    def validate_sample_interval_miles(self, value: int) -> int:
        if value not in (10, 25, 50):
            raise serializers.ValidationError(
                "sample_interval_miles must be one of 10, 25, or 50."
            )
        return value

    def validate(self, attrs: dict[str, Any]) -> dict[str, Any]:
        if "departure_time" not in attrs:
            attrs["departure_time"] = _default_departure_utc()
        return attrs


class GeocodeQuerySerializer(serializers.Serializer):
    """Validate GET /api/geocode/?q=... query parameters."""

    q = serializers.CharField(min_length=2, max_length=200, trim_whitespace=True)
    limit = serializers.IntegerField(default=5, min_value=1, max_value=10)
