"""DRF API views for Spotter Weather-Aware Truck Routing."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from rest_framework import status
from rest_framework.request import Request
from rest_framework.response import Response
from rest_framework.views import APIView

from .external_apis import (
    ExternalAPIError,
    fetch_batched_weather,
    fetch_three_routes,
    geocode_search,
    resolve_location,
)
from .heatmap_grid import build_heatmap_geojson, generate_corridor_grid
from .polyline_sampler import (
    format_iso_utc,
    match_eta_to_forecast_hour,
    parse_forecast_timestamps,
    sample_route_checkpoints,
)
from .risk_engine import (
    RouteSummary,
    ScoredCheckpoint,
    aggregate_route_metrics,
    evaluate_checkpoint_risk,
    rank_routes,
)
from .serializers import AnalyzeRouteRequestSerializer, GeocodeQuerySerializer


def _serialize_checkpoint(cp: ScoredCheckpoint) -> dict[str, Any]:
    return {
        "index": cp.index,
        "lat": round(cp.lat, 6),
        "lon": round(cp.lon, 6),
        "mile_marker": cp.mile_marker,
        "segment_miles": round(cp.segment_miles, 4),
        "eta_iso": cp.eta_iso,
        "forecast_hour_iso": cp.forecast_hour_iso,
        "wind_mph": round(cp.wind_mph, 1),
        "rain_in_hr": round(cp.rain_in_hr, 2),
        "snow_in_hr": round(cp.snow_in_hr, 2),
        "risk_level": int(cp.evaluation.risk_level),
        "risk_label": cp.evaluation.risk_label,
        "wind_risk": int(cp.evaluation.wind_risk),
        "rain_risk": int(cp.evaluation.rain_risk),
        "snow_risk": int(cp.evaluation.snow_risk),
        "load_override_applied": cp.evaluation.load_override_applied,
        "triggered_by": cp.evaluation.triggered_by,
    }


def _serialize_route(route: RouteSummary) -> dict[str, Any]:
    return {
        "route_id": route.route_id,
        "name": route.name,
        "corridor_summary": route.corridor_summary,
        "rank": route.rank,
        "is_recommended": route.is_recommended,
        "recommendation_reason": route.recommendation_reason,
        "total_miles": route.total_miles,
        "duration_minutes": route.duration_minutes,
        "departure_iso": route.departure_iso,
        "arrival_iso": route.arrival_iso,
        "no_travel_miles": route.no_travel_miles,
        "severe_miles": route.severe_miles,
        "high_miles": route.high_miles,
        "moderate_miles": route.moderate_miles,
        "low_miles": route.low_miles,
        "avg_risk_score": route.avg_risk_score,
        "max_risk_level": int(route.max_risk_level),
        "max_risk_label": route.max_risk_level.label,
        "load_override_triggered": route.load_override_triggered,
        "load_override_miles": route.load_override_miles,
        "source": route.source,
        "geometry": route.geometry,
        "checkpoints": [_serialize_checkpoint(cp) for cp in route.checkpoints],
    }


class HealthView(APIView):
    """Lightweight health check endpoint."""

    def get(self, request: Request) -> Response:
        return Response({"status": "ok"}, status=status.HTTP_200_OK)


class GeocodeView(APIView):
    """GET /api/geocode/?q=... using Photon with Nominatim fallback."""

    def get(self, request: Request) -> Response:
        serializer = GeocodeQuerySerializer(data=request.query_params)
        if not serializer.is_valid():
            return Response(
                {"error": "Invalid geocode query.", "details": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        q = serializer.validated_data["q"]
        limit = serializer.validated_data["limit"]
        try:
            locations = geocode_search(q, limit=limit)
        except ExternalAPIError as exc:
            return Response({"error": exc.message}, status=exc.status_code)

        return Response(
            {
                "query": q,
                "results": [
                    {
                        "label": loc.label,
                        "short_name": loc.short_name,
                        "lat": loc.lat,
                        "lon": loc.lon,
                        "provider": loc.provider,
                    }
                    for loc in locations
                ],
            },
            status=status.HTTP_200_OK,
        )


class AnalyzeRoutesView(APIView):
    """POST /api/routes/analyze/ — score and rank 3 routes plus 0-48h heatmap."""

    def post(self, request: Request) -> Response:
        serializer = AnalyzeRouteRequestSerializer(data=request.data)
        if not serializer.is_valid():
            return Response(
                {"error": "Invalid request parameters.", "details": serializer.errors},
                status=status.HTTP_400_BAD_REQUEST,
            )

        data = serializer.validated_data
        departure_dt: datetime = data["departure_time"]
        load_weight_lbs: float = data["load_weight_lbs"]
        sample_interval_miles: int = data["sample_interval_miles"]

        try:
            origin = resolve_location(data["origin"])
            destination = resolve_location(data["destination"])
            raw_routes = fetch_three_routes(origin, destination)
        except ExternalAPIError as exc:
            return Response({"error": exc.message}, status=exc.status_code)

        # Sample checkpoints along all 3 routes
        sampled_routes = []
        all_coords: list[tuple[float, float]] = []
        route_geometries: list[list[list[float]]] = []

        for idx, raw_route in enumerate(raw_routes, start=1):
            checkpoints, total_miles, duration_minutes = sample_route_checkpoints(
                raw_route,
                departure_dt=departure_dt,
                sample_interval_miles=float(sample_interval_miles),
            )
            sampled_routes.append((idx, raw_route, checkpoints, total_miles, duration_minutes))
            for cp in checkpoints:
                all_coords.append((cp.lat, cp.lon))
            coords = (raw_route.get("geometry") or {}).get("coordinates") or []
            if coords:
                route_geometries.append(coords)

        # Generate ~80-point 30-mile corridor grid and batch with route checkpoints
        grid_points = generate_corridor_grid(
            route_geometries,
            corridor_miles=30.0,
            target_points=80,
        )
        all_coords.extend(grid_points)

        today_utc = datetime.now(timezone.utc).date()
        max_trip_minutes = max((r[4] for r in sampled_routes), default=0.0)
        horizon_end = max(
            departure_dt + timedelta(hours=48),
            departure_dt + timedelta(minutes=max_trip_minutes),
        )
        needed_days = max(4, min(16, (horizon_end.date() - today_utc).days + 1))

        try:
            weather_by_coord = fetch_batched_weather(all_coords, forecast_days=needed_days)
        except ExternalAPIError as exc:
            return Response({"error": exc.message}, status=exc.status_code)

        # Evaluate each checkpoint against nearest hourly forecast & score routes
        route_summaries: list[RouteSummary] = []
        dep_iso = format_iso_utc(departure_dt)
        parsed_times_cache: dict[tuple[str, str, int], list[datetime]] = {}

        for idx, raw_route, sampled_cps, total_miles, duration_minutes in sampled_routes:
            scored_cps: list[ScoredCheckpoint] = []
            for cp in sampled_cps:
                coord_key = (round(cp.lat, 4), round(cp.lon, 4))
                hourly = weather_by_coord.get(coord_key) or {}
                raw_times = hourly.get("time") or []
                winds = hourly.get("wind_speed_10m") or []
                rains = hourly.get("rain") or []
                snows = hourly.get("snowfall") or []

                if raw_times:
                    cache_key = (raw_times[0], raw_times[-1], len(raw_times))
                    parsed_times = parsed_times_cache.get(cache_key)
                    if parsed_times is None:
                        parsed_times = parse_forecast_timestamps(raw_times)
                        parsed_times_cache[cache_key] = parsed_times
                    hour_idx = match_eta_to_forecast_hour(cp.eta, parsed_times)
                    forecast_hour_iso = format_iso_utc(parsed_times[hour_idx])
                    wind = float(winds[hour_idx] or 0.0) if hour_idx < len(winds) else 0.0
                    rain = float(rains[hour_idx] or 0.0) if hour_idx < len(rains) else 0.0
                    snow = float(snows[hour_idx] or 0.0) if hour_idx < len(snows) else 0.0
                else:
                    forecast_hour_iso = cp.eta_iso
                    wind, rain, snow = 0.0, 0.0, 0.0

                evaluation = evaluate_checkpoint_risk(
                    wind_mph=wind,
                    rain_in_hr=rain,
                    snow_in_hr=snow,
                    load_weight_lbs=load_weight_lbs,
                )
                scored_cps.append(
                    ScoredCheckpoint(
                        index=cp.index,
                        lat=cp.lat,
                        lon=cp.lon,
                        mile_marker=cp.mile_marker,
                        segment_miles=cp.segment_miles,
                        eta_iso=cp.eta_iso,
                        forecast_hour_iso=forecast_hour_iso,
                        wind_mph=wind,
                        rain_in_hr=rain,
                        snow_in_hr=snow,
                        evaluation=evaluation,
                    )
                )

            arrival_iso = (
                scored_cps[-1].eta_iso
                if scored_cps
                else format_iso_utc(departure_dt + timedelta(minutes=duration_minutes))
            )
            summary = aggregate_route_metrics(
                route_id=f"route-{idx}",
                name=f"Route {idx}",
                total_miles=total_miles,
                duration_minutes=duration_minutes,
                departure_iso=dep_iso,
                arrival_iso=arrival_iso,
                geometry=raw_route.get("geometry") or {"type": "LineString", "coordinates": []},
                checkpoints=scored_cps,
                corridor_summary=str(raw_route.get("_corridor_summary") or ""),
                source=str(raw_route.get("_source") or "osrm"),
            )
            route_summaries.append(summary)

        ranked_routes = rank_routes(route_summaries, load_weight_lbs=load_weight_lbs)
        heatmap_geojson = build_heatmap_geojson(
            grid_points=grid_points,
            weather_by_coord=weather_by_coord,
            departure_dt=departure_dt,
            load_weight_lbs=load_weight_lbs,
            forecast_hours=48,
        )

        return Response(
            {
                "origin": {
                    "label": origin.label,
                    "short_name": origin.short_name,
                    "lat": origin.lat,
                    "lon": origin.lon,
                },
                "destination": {
                    "label": destination.label,
                    "short_name": destination.short_name,
                    "lat": destination.lat,
                    "lon": destination.lon,
                },
                "departure_time": dep_iso,
                "load_weight_lbs": load_weight_lbs,
                "sample_interval_miles": sample_interval_miles,
                "routes": [_serialize_route(r) for r in ranked_routes],
                "heatmap": heatmap_geojson,
            },
            status=status.HTTP_200_OK,
        )
