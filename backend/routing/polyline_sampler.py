"""Polyline Haversine resampling and step-duration ETA interpolation."""

from __future__ import annotations

from bisect import bisect_right
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import math
from typing import Any

METERS_PER_MILE = 1609.344
EARTH_RADIUS_MILES = 3958.7613


@dataclass(frozen=True)
class PolylineVertex:
    """Cumulative distance and elapsed duration at a vertex along a route."""

    cum_miles: float
    cum_seconds: float
    lat: float
    lon: float


@dataclass(frozen=True)
class SampledCheckpoint:
    """A resampled checkpoint along a route with interpolated ETA and weight."""

    index: int
    lat: float
    lon: float
    mile_marker: float
    segment_miles: float
    elapsed_seconds: float
    eta: datetime
    eta_iso: str


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Compute great-circle distance in statute miles between two WGS84 points."""
    lat1_r, lon1_r, lat2_r, lon2_r = map(math.radians, (lat1, lon1, lat2, lon2))
    dlat = lat2_r - lat1_r
    dlon = lon2_r - lon1_r
    a = (
        math.sin(dlat / 2.0) ** 2
        + math.cos(lat1_r) * math.cos(lat2_r) * math.sin(dlon / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return EARTH_RADIUS_MILES * c


def parse_iso_utc(iso_str: str) -> datetime:
    """Parse an ISO-8601 timestamp and normalize to timezone-aware UTC."""
    normalized = iso_str.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def format_iso_utc(dt: datetime) -> str:
    """Format a datetime as compact ISO-8601 UTC string ending in Z."""
    utc_dt = dt.astimezone(timezone.utc)
    return utc_dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def _extract_vertices_from_step_geometries(
    legs: list[dict[str, Any]],
) -> list[PolylineVertex] | None:
    """Build PolylineVertex list directly from per-step GeoJSON geometries & durations."""
    has_step_geom = any(
        bool(step.get("geometry", {}).get("coordinates"))
        for leg in legs
        for step in leg.get("steps", [])
    )
    if not has_step_geom:
        return None

    vertices: list[PolylineVertex] = []
    cum_miles = 0.0
    cum_seconds = 0.0

    for leg in legs:
        for step in leg.get("steps", []):
            coords = step.get("geometry", {}).get("coordinates") or []
            step_duration = max(0.0, float(step.get("duration", 0.0)))

            if not coords:
                cum_seconds += step_duration
                continue

            if len(coords) == 1:
                lon, lat = float(coords[0][0]), float(coords[0][1])
                if not vertices:
                    vertices.append(
                        PolylineVertex(cum_miles, cum_seconds, lat, lon)
                    )
                else:
                    prev = vertices[-1]
                    seg_mi = haversine_miles(prev.lat, prev.lon, lat, lon)
                    cum_miles += seg_mi
                    cum_seconds += step_duration
                    vertices.append(
                        PolylineVertex(cum_miles, cum_seconds, lat, lon)
                    )
                continue

            seg_lengths: list[float] = []
            step_miles = 0.0
            for i in range(len(coords) - 1):
                lon1, lat1 = float(coords[i][0]), float(coords[i][1])
                lon2, lat2 = float(coords[i + 1][0]), float(coords[i + 1][1])
                d = haversine_miles(lat1, lon1, lat2, lon2)
                seg_lengths.append(d)
                step_miles += d

            first_lon, first_lat = float(coords[0][0]), float(coords[0][1])
            if not vertices:
                vertices.append(
                    PolylineVertex(cum_miles, cum_seconds, first_lat, first_lon)
                )
            else:
                prev = vertices[-1]
                gap_mi = haversine_miles(prev.lat, prev.lon, first_lat, first_lon)
                if gap_mi > 1e-6:
                    cum_miles += gap_mi
                    vertices.append(
                        PolylineVertex(cum_miles, cum_seconds, first_lat, first_lon)
                    )

            if step_miles <= 1e-9:
                # Zero-distance maneuver/arrival step still adds duration if non-zero.
                cum_seconds += step_duration
                last_lon, last_lat = float(coords[-1][0]), float(coords[-1][1])
                vertices.append(
                    PolylineVertex(cum_miles, cum_seconds, last_lat, last_lon)
                )
            else:
                for i, d in enumerate(seg_lengths):
                    lon_next, lat_next = (
                        float(coords[i + 1][0]),
                        float(coords[i + 1][1]),
                    )
                    if d <= 0.0:
                        continue
                    cum_miles += d
                    cum_seconds += step_duration * (d / step_miles)
                    vertices.append(
                        PolylineVertex(cum_miles, cum_seconds, lat_next, lon_next)
                    )

    return vertices if vertices else None


def _interpolate_step_duration(
    target_mile: float,
    step_cum_miles: list[float],
    step_cum_seconds: list[float],
) -> float:
    """Piecewise-linear interpolation of cumulative step durations vs. distance."""
    if not step_cum_miles:
        return 0.0
    if target_mile <= 0.0:
        return 0.0
    if target_mile >= step_cum_miles[-1]:
        return step_cum_seconds[-1]

    idx = bisect_right(step_cum_miles, target_mile)
    if idx == 0:
        return 0.0
    d0 = step_cum_miles[idx - 1]
    d1 = step_cum_miles[idx]
    t0 = step_cum_seconds[idx - 1]
    t1 = step_cum_seconds[idx]
    if d1 <= d0:
        return t1
    frac = (target_mile - d0) / (d1 - d0)
    return t0 + frac * (t1 - t0)


def build_route_vertices(osrm_route: dict[str, Any]) -> list[PolylineVertex]:
    """Extract monotonic cumulative (miles, seconds, lat, lon) vertices from an OSRM route."""
    legs = osrm_route.get("legs") or []
    step_vertices = _extract_vertices_from_step_geometries(legs)
    if step_vertices and len(step_vertices) >= 2:
        return step_vertices

    coords = (osrm_route.get("geometry") or {}).get("coordinates") or []
    if not coords:
        raise ValueError("Route geometry contains no coordinates.")

    raw_dists = [0.0]
    for i in range(len(coords) - 1):
        lon1, lat1 = float(coords[i][0]), float(coords[i][1])
        lon2, lat2 = float(coords[i + 1][0]), float(coords[i + 1][1])
        raw_dists.append(raw_dists[-1] + haversine_miles(lat1, lon1, lat2, lon2))

    poly_total_miles = raw_dists[-1]

    # Build piecewise step distance/duration curve if steps exist without step geometries.
    steps = [step for leg in legs for step in (leg.get("steps") or [])]
    if steps and poly_total_miles > 0:
        raw_step_miles = [max(0.0, float(s.get("distance", 0.0))) / METERS_PER_MILE for s in steps]
        raw_step_secs = [max(0.0, float(s.get("duration", 0.0))) for s in steps]
        step_sum = sum(raw_step_miles)
        scale = (poly_total_miles / step_sum) if step_sum > 0 else 1.0

        step_cum_miles = [0.0]
        step_cum_secs = [0.0]
        for s_mi, s_sec in zip(raw_step_miles, raw_step_secs):
            step_cum_miles.append(step_cum_miles[-1] + s_mi * scale)
            step_cum_secs.append(step_cum_secs[-1] + s_sec)

        return [
            PolylineVertex(
                cum_miles=d,
                cum_seconds=_interpolate_step_duration(d, step_cum_miles, step_cum_secs),
                lat=float(coord[1]),
                lon=float(coord[0]),
            )
            for coord, d in zip(coords, raw_dists)
        ]

    total_duration = max(0.0, float(osrm_route.get("duration", 0.0)))
    return [
        PolylineVertex(
            cum_miles=d,
            cum_seconds=(total_duration * (d / poly_total_miles))
            if poly_total_miles > 0
            else 0.0,
            lat=float(coord[1]),
            lon=float(coord[0]),
        )
        for coord, d in zip(coords, raw_dists)
    ]


def _interpolate_vertex_at_mile(
    vertices: list[PolylineVertex],
    target_mile: float,
) -> tuple[float, float, float]:
    """Interpolate (lat, lon, elapsed_seconds) at exact mile_marker along vertices."""
    if len(vertices) == 1 or target_mile <= 0.0:
        v0 = vertices[0]
        return v0.lat, v0.lon, v0.cum_seconds

    total_miles = vertices[-1].cum_miles
    if target_mile >= total_miles:
        vend = vertices[-1]
        return vend.lat, vend.lon, vend.cum_seconds

    cum_dists = [v.cum_miles for v in vertices]
    idx = bisect_right(cum_dists, target_mile)
    idx = max(1, min(idx, len(vertices) - 1))

    v0 = vertices[idx - 1]
    v1 = vertices[idx]
    span = v1.cum_miles - v0.cum_miles
    if span <= 1e-12:
        return v1.lat, v1.lon, v1.cum_seconds

    frac = (target_mile - v0.cum_miles) / span
    lat = v0.lat + frac * (v1.lat - v0.lat)
    lon = v0.lon + frac * (v1.lon - v0.lon)
    elapsed_sec = v0.cum_seconds + frac * (v1.cum_seconds - v0.cum_seconds)
    return lat, lon, elapsed_sec


def compute_midpoint_segment_weights(
    markers: list[float],
    total_miles: float,
) -> list[float]:
    """Assign each checkpoint a segment_miles weight via midpoint boundaries.

    Guarantees sum(segment_miles) == total_miles.
    """
    n = len(markers)
    if n == 0:
        return []
    if n == 1:
        return [total_miles]

    midpoints = [(markers[i] + markers[i + 1]) / 2.0 for i in range(n - 1)]
    weights = [midpoints[0]]
    for i in range(1, n - 1):
        weights.append(midpoints[i] - midpoints[i - 1])
    weights.append(total_miles - midpoints[-1])
    return weights


def sample_route_checkpoints(
    osrm_route: dict[str, Any],
    departure_dt: datetime,
    sample_interval_miles: float = 25.0,
) -> tuple[list[SampledCheckpoint], float, float]:
    """Resample an OSRM route at exact Haversine mile intervals and interpolate ETAs.

    Returns (checkpoints, total_miles, total_duration_minutes).
    """
    if sample_interval_miles <= 0:
        raise ValueError("sample_interval_miles must be positive.")

    dep_utc = (
        departure_dt.replace(tzinfo=timezone.utc)
        if departure_dt.tzinfo is None
        else departure_dt.astimezone(timezone.utc)
    )

    vertices = build_route_vertices(osrm_route)
    total_miles = vertices[-1].cum_miles
    total_seconds = vertices[-1].cum_seconds

    markers = [0.0]
    step_k = 1
    while step_k * sample_interval_miles < total_miles - 1e-4:
        markers.append(step_k * sample_interval_miles)
        step_k += 1

    if total_miles > 1e-4:
        markers.append(total_miles)

    segment_weights = compute_midpoint_segment_weights(markers, total_miles)

    checkpoints: list[SampledCheckpoint] = []
    for idx, (mile_marker, seg_miles) in enumerate(zip(markers, segment_weights)):
        lat, lon, elapsed_sec = _interpolate_vertex_at_mile(vertices, mile_marker)
        eta = dep_utc + timedelta(seconds=elapsed_sec)
        checkpoints.append(
            SampledCheckpoint(
                index=idx,
                lat=lat,
                lon=lon,
                mile_marker=round(mile_marker, 3),
                segment_miles=seg_miles,
                elapsed_seconds=elapsed_sec,
                eta=eta,
                eta_iso=format_iso_utc(eta),
            )
        )

    return checkpoints, total_miles, total_seconds / 60.0


def parse_forecast_timestamps(raw_times: list[str]) -> list[datetime]:
    """Parse Open-Meteo UTC hourly timestamps into timezone-aware datetimes."""
    return [parse_iso_utc(ts) for ts in raw_times]


def match_eta_to_forecast_hour(
    eta: datetime,
    forecast_times: list[datetime],
) -> int:
    """Return index of the nearest hourly forecast timestamp for a given ETA."""
    if not forecast_times:
        raise ValueError("forecast_times cannot be empty.")

    eta_utc = (
        eta.replace(tzinfo=timezone.utc)
        if eta.tzinfo is None
        else eta.astimezone(timezone.utc)
    )
    return min(
        range(len(forecast_times)),
        key=lambda i: abs((forecast_times[i] - eta_utc).total_seconds()),
    )
