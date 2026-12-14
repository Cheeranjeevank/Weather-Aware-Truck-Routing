"""Zero-key external API clients for Geocoding (Photon/Nominatim), Routing (OSRM), and Weather (Open-Meteo)."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Any

import requests

from .polyline_sampler import METERS_PER_MILE, haversine_miles

PHOTON_URL = "https://photon.komoot.io/api/"
NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
OSRM_BASE_URL = "https://router.project-osrm.org/route/v1/driving"
OPEN_METEO_URL = "https://api.open-meteo.com/v1/forecast"

HTTP_HEADERS = {
    "User-Agent": "SpotterWeatherTruckRouting/1.0 (https://spotter.ai; dispatch-routing-tool)",
    "Accept": "application/json",
}

COORD_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


class ExternalAPIError(Exception):
    """Raised when a required external service call fails or returns invalid data."""

    def __init__(self, message: str, status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass(frozen=True)
class GeocodedLocation:
    """Normalized location coordinate with human-readable display metadata."""

    label: str
    short_name: str
    lat: float
    lon: float
    provider: str


def _format_photon_feature(feature: dict[str, Any]) -> GeocodedLocation | None:
    geom = feature.get("geometry") or {}
    coords = geom.get("coordinates") or []
    if len(coords) < 2:
        return None
    lon, lat = float(coords[0]), float(coords[1])
    props = feature.get("properties") or {}

    parts: list[str] = []
    for key in ("name", "city", "county", "state", "country"):
        val = props.get(key)
        if val and str(val).strip() and str(val).strip() not in parts:
            parts.append(str(val).strip())

    label = ", ".join(parts) if parts else f"{lat:.4f}, {lon:.4f}"
    short_parts: list[str] = []
    primary = props.get("name") or props.get("city")
    region = props.get("state") or props.get("country")
    if primary:
        short_parts.append(str(primary).strip())
    if region and str(region).strip() not in short_parts:
        short_parts.append(str(region).strip())
    short_name = ", ".join(short_parts) if short_parts else label

    return GeocodedLocation(
        label=label,
        short_name=short_name,
        lat=round(lat, 6),
        lon=round(lon, 6),
        provider="photon",
    )


def _format_nominatim_item(item: dict[str, Any]) -> GeocodedLocation | None:
    try:
        lat = float(item["lat"])
        lon = float(item["lon"])
    except (KeyError, TypeError, ValueError):
        return None

    display_name = str(item.get("display_name") or f"{lat:.4f}, {lon:.4f}").strip()
    address = item.get("address") or {}
    city = (
        address.get("city")
        or address.get("town")
        or address.get("village")
        or address.get("county")
        or display_name.split(",")[0].strip()
    )
    state = address.get("state") or address.get("country") or ""
    short_name = f"{city}, {state}".strip(", ") if state else city

    return GeocodedLocation(
        label=display_name,
        short_name=short_name,
        lat=round(lat, 6),
        lon=round(lon, 6),
        provider="nominatim",
    )


def geocode_search(query: str, limit: int = 5) -> list[GeocodedLocation]:
    """Search locations using Photon with automatic Nominatim fallback."""
    cleaned = query.strip()
    if not cleaned:
        return []

    coord_match = COORD_RE.match(cleaned)
    if coord_match:
        lat_val = float(coord_match.group(1))
        lon_val = float(coord_match.group(2))
        if -90.0 <= lat_val <= 90.0 and -180.0 <= lon_val <= 180.0:
            label = f"{lat_val:.4f}, {lon_val:.4f}"
            return [
                GeocodedLocation(
                    label=label,
                    short_name=label,
                    lat=lat_val,
                    lon=lon_val,
                    provider="coordinates",
                )
            ]

    # 1. Primary: Photon
    try:
        resp = requests.get(
            PHOTON_URL,
            params={"q": cleaned, "limit": limit},
            headers=HTTP_HEADERS,
            timeout=8,
        )
        if resp.status_code == 200:
            features = resp.json().get("features") or []
            results = [
                loc
                for f in features
                if (loc := _format_photon_feature(f)) is not None
            ]
            if results:
                return results[:limit]
    except requests.RequestException:
        pass

    # 2. Fallback: Nominatim with custom User-Agent
    try:
        resp = requests.get(
            NOMINATIM_URL,
            params={
                "format": "json",
                "q": cleaned,
                "limit": limit,
                "addressdetails": 1,
            },
            headers=HTTP_HEADERS,
            timeout=10,
        )
        resp.raise_for_status()
        items = resp.json()
        if isinstance(items, list):
            results = [
                loc
                for item in items
                if (loc := _format_nominatim_item(item)) is not None
            ]
            return results[:limit]
    except requests.RequestException as exc:
        raise ExternalAPIError(
            f"Geocoding providers failed for '{cleaned}': {exc}",
            status_code=502,
        ) from exc

    return []


def resolve_location(raw: Any) -> GeocodedLocation:
    """Resolve either an autocomplete object {label, lat, lon} or raw query string."""
    if isinstance(raw, dict):
        if raw.get("lat") is not None and raw.get("lon") is not None:
            lat = float(raw["lat"])
            lon = float(raw["lon"])
            label = str(raw.get("label") or f"{lat:.4f}, {lon:.4f}").strip()
            short_name = str(raw.get("short_name") or label).strip()
            return GeocodedLocation(
                label=label,
                short_name=short_name,
                lat=lat,
                lon=lon,
                provider=str(raw.get("provider") or "provided"),
            )
        text = str(raw.get("label") or raw.get("query") or "").strip()
        if not text:
            raise ExternalAPIError("Location input is empty.", status_code=400)
        raw = text

    if isinstance(raw, str):
        matches = geocode_search(raw, limit=1)
        if not matches:
            raise ExternalAPIError(
                f"Could not geocode location: '{raw}'. Try selecting a suggestion or using City, State.",
                status_code=404,
            )
        return matches[0]

    raise ExternalAPIError("Invalid location payload format.", status_code=400)


def _sample_signature(coords: list[list[float]], num_samples: int = 20) -> list[tuple[float, float]]:
    """Sample N evenly spaced (lat, lon) points along a polyline for deduplication."""
    if not coords:
        return []
    if len(coords) <= num_samples:
        return [(float(c[1]), float(c[0])) for c in coords]
    last_idx = len(coords) - 1
    return [
        (
            float(coords[round(i * last_idx / (num_samples - 1))][1]),
            float(coords[round(i * last_idx / (num_samples - 1))][0]),
        )
        for i in range(num_samples)
    ]


def _separation_miles(
    sig_a: list[tuple[float, float]],
    sig_b: list[tuple[float, float]],
) -> tuple[float, float]:
    """Compute (mean, max) minimum spatial separation in miles from sig_a to sig_b."""
    if not sig_a or not sig_b:
        return 0.0, 0.0
    dists = [
        min(haversine_miles(lat_a, lon_a, lat_b, lon_b) for lat_b, lon_b in sig_b)
        for lat_a, lon_a in sig_a
    ]
    return sum(dists) / len(dists), max(dists)


def _is_duplicate_route(
    candidate: dict[str, Any],
    existing_routes: list[dict[str, Any]],
) -> bool:
    """Determine whether a candidate OSRM route substantially duplicates an existing route."""
    cand_coords = (candidate.get("geometry") or {}).get("coordinates") or []
    cand_sig = _sample_signature(cand_coords)
    cand_miles = float(candidate.get("distance", 0.0)) / METERS_PER_MILE

    for existing in existing_routes:
        ex_coords = (existing.get("geometry") or {}).get("coordinates") or []
        ex_sig = _sample_signature(ex_coords)
        ex_miles = float(existing.get("distance", 0.0)) / METERS_PER_MILE

        dist_diff = abs(cand_miles - ex_miles)
        mean_ab, max_ab = _separation_miles(cand_sig, ex_sig)
        mean_ba, max_ba = _separation_miles(ex_sig, cand_sig)
        mean_sep = max(mean_ab, mean_ba)
        max_sep = max(max_ab, max_ba)

        if mean_sep < 0.5 and max_sep < 1.5 and dist_diff < 0.5:
            return True
    return False


def _extract_corridor_summary(osrm_route: dict[str, Any]) -> str:
    """Extract top 1-2 major highway refs/road names along the route by distance."""
    road_miles: dict[str, float] = {}
    for leg in osrm_route.get("legs") or []:
        for step in leg.get("steps") or []:
            dist = float(step.get("distance", 0.0))
            ref = str(step.get("ref") or "").strip()
            name = str(step.get("name") or "").strip()
            label = ref.split(";")[0].strip() if ref else name
            if not label or label.lower() in {"", "unnamed road"}:
                continue
            road_miles[label] = road_miles.get(label, 0.0) + dist

    if not road_miles:
        return "Primary corridor"
    top_roads = [
        road
        for road, _ in sorted(road_miles.items(), key=lambda kv: kv[1], reverse=True)[:2]
    ]
    return "via " + " / ".join(top_roads)


def _query_osrm_direct(
    origin: GeocodedLocation,
    destination: GeocodedLocation,
    session: requests.Session | None = None,
) -> list[dict[str, Any]]:
    url = f"{OSRM_BASE_URL}/{origin.lon},{origin.lat};{destination.lon},{destination.lat}"
    params = {
        "alternatives": 3,
        "steps": "true",
        "geometries": "geojson",
        "overview": "full",
    }
    client = session or requests
    try:
        resp = client.get(url, params=params, headers=HTTP_HEADERS, timeout=10)
        resp.raise_for_status()
        payload = resp.json()
    except requests.RequestException as exc:
        raise ExternalAPIError(
            f"OSRM routing service failed: {exc}",
            status_code=502,
        ) from exc

    if payload.get("code") != "Ok" or not payload.get("routes"):
        raise ExternalAPIError(
            "No drivable truck route found between the specified locations.",
            status_code=404,
        )
    return payload["routes"]


def _query_osrm_via_waypoint(
    origin: GeocodedLocation,
    via_lat: float,
    via_lon: float,
    destination: GeocodedLocation,
    session: requests.Session | None = None,
) -> dict[str, Any] | None:
    url = (
        f"{OSRM_BASE_URL}/"
        f"{origin.lon},{origin.lat};{via_lon:.5f},{via_lat:.5f};{destination.lon},{destination.lat}"
    )
    params = {
        "alternatives": "false",
        "steps": "true",
        "geometries": "geojson",
        "overview": "full",
        "continue_straight": "true",
    }
    client = session or requests
    try:
        resp = client.get(url, params=params, headers=HTTP_HEADERS, timeout=7)
        if resp.status_code != 200:
            return None
        payload = resp.json()
        if payload.get("code") == "Ok" and payload.get("routes"):
            return payload["routes"][0]
    except requests.RequestException:
        return None
    return None


def _perpendicular_waypoint(
    origin: GeocodedLocation,
    destination: GeocodedLocation,
    offset_miles: float,
    fraction_along: float = 0.5,
) -> tuple[float, float]:
    """Compute a lat/lon waypoint offset perpendicularly by offset_miles from the corridor."""
    base_lat = origin.lat + fraction_along * (destination.lat - origin.lat)
    base_lon = origin.lon + fraction_along * (destination.lon - origin.lon)
    cos_lat = max(0.15, math.cos(math.radians(base_lat)))

    dx = (destination.lon - origin.lon) * 69.0 * cos_lat
    dy = (destination.lat - origin.lat) * 69.0
    length = math.hypot(dx, dy)
    if length < 1e-4:
        px, py = 1.0, 0.0
    else:
        px, py = -dy / length, dx / length

    via_lat = base_lat + (py * offset_miles) / 69.0
    via_lon = base_lon + (px * offset_miles) / (69.0 * cos_lat)
    via_lat = max(-85.0, min(85.0, via_lat))
    via_lon = max(-179.9, min(179.9, via_lon))
    return via_lat, via_lon


def fetch_three_routes(
    origin: GeocodedLocation,
    destination: GeocodedLocation,
) -> list[dict[str, Any]]:
    """Fetch 3 distinct drivable routes from OSRM, generating perpendicular alternatives if needed."""
    with requests.Session() as session:
        direct_routes = _query_osrm_direct(origin, destination, session=session)

        unique_routes: list[dict[str, Any]] = []
        for route in direct_routes:
            if not _is_duplicate_route(route, unique_routes):
                route["_corridor_summary"] = _extract_corridor_summary(route)
                route["_source"] = "osrm"
                unique_routes.append(route)
            if len(unique_routes) == 3:
                return unique_routes

        base_distance_m = float(direct_routes[0].get("distance", 0.0))
        max_reasonable_m = max(
            base_distance_m * 1.85,
            base_distance_m + 120.0 * METERS_PER_MILE,
        )

        # Sparse corridor fallback: generate perpendicular midpoint waypoints (~15-25 mi),
        # querying sequentially over a single keep-alive session to avoid OSRM rate throttling
        # and stopping immediately once 3 distinct routes are collected.
        waypoint_specs: list[tuple[float, float]] = [
            (18.0, 0.5),
            (-18.0, 0.5),
            (24.0, 0.5),
            (-24.0, 0.5),
            (15.0, 0.5),
            (-15.0, 0.5),
            (22.0, 0.35),
            (-22.0, 0.65),
            (32.0, 0.5),
            (-32.0, 0.5),
        ]

        deferred_candidates: list[dict[str, Any]] = []
        for offset, frac in waypoint_specs:
            if len(unique_routes) >= 3:
                break
            w_lat, w_lon = _perpendicular_waypoint(origin, destination, offset, frac)
            cand = _query_osrm_via_waypoint(
                origin, w_lat, w_lon, destination, session=session
            )
            if cand is None:
                continue
            cand_dist = float(cand.get("distance", 0.0))
            if base_distance_m > 0 and cand_dist > max_reasonable_m:
                deferred_candidates.append(cand)
                continue
            if not _is_duplicate_route(cand, unique_routes):
                cand["_corridor_summary"] = _extract_corridor_summary(cand)
                cand["_source"] = "osrm_waypoint"
                unique_routes.append(cand)

        for cand in deferred_candidates:
            if len(unique_routes) >= 3:
                break
            if not _is_duplicate_route(cand, unique_routes):
                cand["_corridor_summary"] = _extract_corridor_summary(cand)
                cand["_source"] = "osrm_waypoint"
                unique_routes.append(cand)

        return unique_routes[:3]


def _request_open_meteo_chunk(
    coords: list[tuple[float, float]],
    forecast_days: int,
) -> list[dict[str, Any]]:
    lats = ",".join(f"{lat:.4f}" for lat, _ in coords)
    lons = ",".join(f"{lon:.4f}" for _, lon in coords)

    try:
        resp = requests.get(
            OPEN_METEO_URL,
            params={
                "latitude": lats,
                "longitude": lons,
                "hourly": "wind_speed_10m,rain,snowfall",
                "wind_speed_unit": "mph",
                "precipitation_unit": "inch",
                "timezone": "UTC",
                "forecast_days": forecast_days,
            },
            headers=HTTP_HEADERS,
            timeout=15,
        )
        resp.raise_for_status()
        payload = resp.json()
    except requests.RequestException as exc:
        raise ExternalAPIError(
            f"Open-Meteo weather forecast request failed: {exc}",
            status_code=502,
        ) from exc

    if isinstance(payload, dict):
        if payload.get("error"):
            raise ExternalAPIError(
                f"Open-Meteo returned error: {payload.get('reason', 'unknown error')}",
                status_code=502,
            )
        return [payload]

    if isinstance(payload, list):
        return payload

    raise ExternalAPIError("Unexpected response format from Open-Meteo.", status_code=502)


def fetch_batched_weather(
    points: list[tuple[float, float]],
    forecast_days: int = 4,
) -> dict[tuple[float, float], dict[str, Any]]:
    """Fetch hourly weather for all points in a single batched Open-Meteo call.

    Deduplicates rounded (lat, lon) coordinates so overlapping checkpoints across
    routes require only one lookup, returning a mapping keyed by rounded (lat, lon).
    """
    unique_coords: list[tuple[float, float]] = []
    seen: set[tuple[float, float]] = set()
    for lat, lon in points:
        key = (round(float(lat), 4), round(float(lon), 4))
        if key not in seen:
            seen.add(key)
            unique_coords.append(key)

    if not unique_coords:
        return {}

    result_map: dict[tuple[float, float], dict[str, Any]] = {}

    try:
        # Single batched HTTP call as required for normal corridor sizes
        responses = _request_open_meteo_chunk(unique_coords, forecast_days=forecast_days)
        for coord_key, loc_data in zip(unique_coords, responses):
            result_map[coord_key] = loc_data.get("hourly") or {}
        return result_map
    except ExternalAPIError as exc:
        # Resilient fallback only if massive cross-country query exceeded URL length (~414)
        if len(unique_coords) <= 200 or "414" not in str(exc):
            raise
        chunk_size = 180
        for start in range(0, len(unique_coords), chunk_size):
            chunk = unique_coords[start : start + chunk_size]
            responses = _request_open_meteo_chunk(chunk, forecast_days=forecast_days)
            for coord_key, loc_data in zip(chunk, responses):
                result_map[coord_key] = loc_data.get("hourly") or {}
        return result_map
