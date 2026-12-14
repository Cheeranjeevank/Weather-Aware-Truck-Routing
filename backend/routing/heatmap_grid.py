"""0-48 hour corridor spatial heatmap grid generator for MapLibre WebGL heatmap layer."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from typing import Any

from .polyline_sampler import format_iso_utc, match_eta_to_forecast_hour, parse_forecast_timestamps
from .risk_engine import RiskLevel, evaluate_checkpoint_risk


def _downsample_coords(coords: list[list[float]], max_points: int = 80) -> list[tuple[float, float]]:
    """Downsample GeoJSON [lon, lat] coordinates to at most max_points (lat, lon) tuples."""
    if not coords:
        return []
    if len(coords) <= max_points:
        return [(float(c[1]), float(c[0])) for c in coords]
    last_idx = len(coords) - 1
    sampled = [
        (
            float(coords[round(i * last_idx / (max_points - 1))][1]),
            float(coords[round(i * last_idx / (max_points - 1))][0]),
        )
        for i in range(max_points)
    ]
    return sampled


def _point_to_segment_dist_sq(
    px: float,
    py: float,
    ax: float,
    ay: float,
    bx: float,
    by: float,
) -> float:
    """Squared Euclidean distance from point P to segment AB in planar miles."""
    abx = bx - ax
    aby = by - ay
    denom = abx * abx + aby * aby
    if denom <= 1e-12:
        dx = px - ax
        dy = py - ay
        return dx * dx + dy * dy
    t = ((px - ax) * abx + (py - ay) * aby) / denom
    t = max(0.0, min(1.0, t))
    proj_x = ax + t * abx
    proj_y = ay + t * aby
    dx = px - proj_x
    dy = py - proj_y
    return dx * dx + dy * dy


def generate_corridor_grid(
    routes_coords: list[list[list[float]]],
    corridor_miles: float = 30.0,
    target_points: int = 80,
) -> list[tuple[float, float]]:
    """Generate an ~80-point spatial grid covering the 3-route corridor within corridor_miles."""
    sampled_routes = [_downsample_coords(c, max_points=70) for c in routes_coords if c]
    all_pts = [pt for route_pts in sampled_routes for pt in route_pts]
    if not all_pts:
        return []

    lats = [p[0] for p in all_pts]
    lons = [p[1] for p in all_pts]
    min_lat, max_lat = min(lats), max(lats)
    min_lon, max_lon = min(lons), max(lons)

    mid_lat = (min_lat + max_lat) / 2.0
    mid_lon = (min_lon + max_lon) / 2.0
    cos_lat = max(0.15, math.cos(math.radians(mid_lat)))

    pad_lat = corridor_miles / 69.0
    pad_lon = corridor_miles / (69.0 * cos_lat)
    bbox_min_lat = max(-85.0, min_lat - pad_lat)
    bbox_max_lat = min(85.0, max_lat + pad_lat)
    bbox_min_lon = min_lon - pad_lon
    bbox_max_lon = max_lon + pad_lon

    width_miles = max(10.0, (bbox_max_lon - bbox_min_lon) * 69.0 * cos_lat)
    height_miles = max(10.0, (bbox_max_lat - bbox_min_lat) * 69.0)
    aspect = width_miles / height_miles

    # Convert route segments to planar mile coordinates centered at (mid_lat, mid_lon)
    def to_xy(lat: float, lon: float) -> tuple[float, float]:
        return (lon - mid_lon) * 69.0 * cos_lat, (lat - mid_lat) * 69.0

    segments_xy: list[tuple[float, float, float, float]] = []
    for route_pts in sampled_routes:
        if len(route_pts) == 1:
            ax, ay = to_xy(*route_pts[0])
            segments_xy.append((ax, ay, ax, ay))
            continue
        for i in range(len(route_pts) - 1):
            ax, ay = to_xy(*route_pts[i])
            bx, by = to_xy(*route_pts[i + 1])
            segments_xy.append((ax, ay, bx, by))

    corridor_sq = corridor_miles * corridor_miles
    kept_points: list[tuple[float, float]] = []

    # Try progressively finer aspect-balanced grids until >= target_points lie in the corridor
    for total_cells in (180, 320, 560, 900, 1400):
        nx = max(5, round(math.sqrt(total_cells * aspect)))
        ny = max(5, round(total_cells / nx))

        candidates: list[tuple[float, float]] = []
        for iy in range(ny):
            fy = (iy + 0.5) / ny
            lat = bbox_min_lat + fy * (bbox_max_lat - bbox_min_lat)
            for ix in range(nx):
                fx = (ix + 0.5) / nx
                lon = bbox_min_lon + fx * (bbox_max_lon - bbox_min_lon)
                px, py = to_xy(lat, lon)
                min_dist_sq = min(
                    _point_to_segment_dist_sq(px, py, ax, ay, bx, by)
                    for ax, ay, bx, by in segments_xy
                )
                if min_dist_sq <= corridor_sq:
                    candidates.append((round(lat, 4), round(lon, 4)))

        kept_points = candidates
        if len(kept_points) >= target_points:
            break

    if not kept_points:
        return [(round(mid_lat, 4), round(mid_lon, 4))]

    if len(kept_points) <= target_points:
        return kept_points

    # Deterministically subsample down to target_points (~80) evenly across the corridor
    last_idx = len(kept_points) - 1
    return [
        kept_points[round(i * last_idx / (target_points - 1))]
        for i in range(target_points)
    ]


def build_heatmap_geojson(
    grid_points: list[tuple[float, float]],
    weather_by_coord: dict[tuple[float, float], dict[str, Any]],
    departure_dt: datetime,
    load_weight_lbs: float,
    forecast_hours: int = 48,
) -> dict[str, Any]:
    """Score grid points for h0..h48 and return a GeoJSON FeatureCollection."""
    dep_utc = (
        departure_dt.replace(tzinfo=timezone.utc)
        if departure_dt.tzinfo is None
        else departure_dt.astimezone(timezone.utc)
    )

    # Determine base hour index from first available Open-Meteo hourly time series
    sample_times: list[datetime] = []
    for pt in grid_points:
        key = (round(pt[0], 4), round(pt[1], 4))
        raw_times = (weather_by_coord.get(key) or {}).get("time") or []
        if raw_times:
            sample_times = parse_forecast_timestamps(raw_times)
            break

    base_idx = match_eta_to_forecast_hour(dep_utc, sample_times) if sample_times else 0
    base_hour_dt = (
        sample_times[base_idx]
        if sample_times
        else dep_utc.replace(minute=0, second=0, microsecond=0)
    )

    features: list[dict[str, Any]] = []
    for idx, (lat, lon) in enumerate(grid_points):
        key = (round(lat, 4), round(lon, 4))
        hourly = weather_by_coord.get(key) or {}
        winds = hourly.get("wind_speed_10m") or []
        rains = hourly.get("rain") or []
        snows = hourly.get("snowfall") or []

        props: dict[str, Any] = {
            "id": idx,
        }
        max_wind = 0.0
        max_rain = 0.0
        max_snow = 0.0
        max_risk = int(RiskLevel.LOW)

        series_len = max(len(winds), len(rains), len(snows))
        for offset in range(forecast_hours + 1):
            if series_len > 0:
                t_idx = min(base_idx + offset, series_len - 1)
                wind_val = winds[t_idx] if t_idx < len(winds) else 0.0
                rain_val = rains[t_idx] if t_idx < len(rains) else 0.0
                snow_val = snows[t_idx] if t_idx < len(snows) else 0.0
            else:
                wind_val = 0.0
                rain_val = 0.0
                snow_val = 0.0

            w = float(wind_val or 0.0)
            r = float(rain_val or 0.0)
            s = float(snow_val or 0.0)
            max_wind = max(max_wind, w)
            max_rain = max(max_rain, r)
            max_snow = max(max_snow, s)

            evaluation = evaluate_checkpoint_risk(w, r, s, load_weight_lbs)
            risk_int = int(evaluation.risk_level)
            max_risk = max(max_risk, risk_int)
            props[f"h{offset}"] = risk_int

        props["max_wind_mph"] = round(max_wind, 1)
        props["max_rain_in"] = round(max_rain, 2)
        props["max_snow_in"] = round(max_snow, 2)
        props["max_risk"] = max_risk

        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "Point",
                    "coordinates": [lon, lat],
                },
                "properties": props,
            }
        )

    return {
        "type": "FeatureCollection",
        "metadata": {
            "point_count": len(features),
            "forecast_hours": forecast_hours,
            "base_hour_iso": format_iso_utc(base_hour_dt),
            "end_hour_iso": format_iso_utc(base_hour_dt + timedelta(hours=forecast_hours)),
        },
        "features": features,
    }
