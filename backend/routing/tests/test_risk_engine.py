"""Comprehensive deterministic unit and API integration tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import math
from unittest.mock import patch

from django.test import SimpleTestCase
from rest_framework.test import APIClient

from routing.heatmap_grid import build_heatmap_geojson, generate_corridor_grid
from routing.polyline_sampler import (
    METERS_PER_MILE,
    haversine_miles,
    match_eta_to_forecast_hour,
    parse_forecast_timestamps,
    sample_route_checkpoints,
)
from routing.risk_engine import (
    CheckpointRiskEvaluation,
    RiskLevel,
    RouteSummary,
    ScoredCheckpoint,
    aggregate_route_metrics,
    classify_rain,
    classify_snow,
    classify_wind,
    evaluate_checkpoint_risk,
    rank_routes,
)


def _make_dummy_checkpoint(
    idx: int,
    segment_miles: float,
    risk_level: RiskLevel,
    load_override: bool = False,
) -> ScoredCheckpoint:
    eval_obj = CheckpointRiskEvaluation(
        risk_level=risk_level,
        wind_risk=risk_level,
        rain_risk=RiskLevel.LOW,
        snow_risk=RiskLevel.LOW,
        load_override_applied=load_override,
        triggered_by=["Test reason"],
    )
    return ScoredCheckpoint(
        index=idx,
        lat=40.0,
        lon=-105.0,
        mile_marker=float(idx * 25),
        segment_miles=segment_miles,
        eta_iso="2026-12-14T12:00:00Z",
        forecast_hour_iso="2026-12-14T12:00:00Z",
        wind_mph=40.0 if risk_level >= RiskLevel.HIGH else 10.0,
        rain_in_hr=0.0,
        snow_in_hr=0.0,
        evaluation=eval_obj,
    )


class WeatherThresholdTests(SimpleTestCase):
    """Test continuous interval boundaries for wind, rain, snow, and load overrides."""

    def test_wind_thresholds_light_load(self) -> None:
        cases = [
            (0.0, RiskLevel.LOW),
            (24.999, RiskLevel.LOW),
            (25.0, RiskLevel.MODERATE),
            (34.999, RiskLevel.MODERATE),
            (35.0, RiskLevel.HIGH),
            (44.999, RiskLevel.HIGH),
            (45.0, RiskLevel.SEVERE),
            (54.999, RiskLevel.SEVERE),
            (55.0, RiskLevel.NO_TRAVEL),
            (85.0, RiskLevel.NO_TRAVEL),
        ]
        for wind, expected in cases:
            with self.subTest(wind=wind):
                level, override, _ = classify_wind(wind, load_weight_lbs=20000.0)
                self.assertEqual(level, expected)
                self.assertFalse(override)

    def test_rain_thresholds_continuous(self) -> None:
        cases = [
            (0.0, RiskLevel.LOW),
            (0.099, RiskLevel.LOW),
            (0.10, RiskLevel.MODERATE),
            (0.249, RiskLevel.MODERATE),
            (0.25, RiskLevel.HIGH),
            (0.499, RiskLevel.HIGH),
            (0.50, RiskLevel.SEVERE),
            (1.00, RiskLevel.SEVERE),
            (1.001, RiskLevel.NO_TRAVEL),
            (2.50, RiskLevel.NO_TRAVEL),
        ]
        for rain, expected in cases:
            with self.subTest(rain=rain):
                self.assertEqual(classify_rain(rain), expected)

    def test_snow_thresholds_continuous(self) -> None:
        cases = [
            (0.0, RiskLevel.LOW),
            (0.499, RiskLevel.LOW),
            (0.50, RiskLevel.MODERATE),
            (0.999, RiskLevel.MODERATE),
            (1.00, RiskLevel.HIGH),
            (1.999, RiskLevel.HIGH),
            (2.00, RiskLevel.SEVERE),
            (3.00, RiskLevel.SEVERE),
            (3.001, RiskLevel.NO_TRAVEL),
            (5.00, RiskLevel.NO_TRAVEL),
        ]
        for snow, expected in cases:
            with self.subTest(snow=snow):
                self.assertEqual(classify_snow(snow), expected)

    def test_load_weight_overrides_and_exact_boundaries(self) -> None:
        # Rule 1: wind >= 55.0 -> No Travel for ANY load (including ultra-light)
        for load in (5000.0, 20000.0, 30000.0, 44000.0):
            level, override, _ = classify_wind(55.0, load)
            self.assertEqual(level, RiskLevel.NO_TRAVEL)
            self.assertFalse(override)

        # Rule 2: 45.0 <= wind < 55.0 AND load > 30,000 -> No Travel
        level_exact_30k, ov_30k, _ = classify_wind(48.0, 30000.0)
        self.assertEqual(level_exact_30k, RiskLevel.SEVERE)
        self.assertFalse(ov_30k)

        level_above_30k, ov_above_30k, detail_30k = classify_wind(48.0, 30001.0)
        self.assertEqual(level_above_30k, RiskLevel.NO_TRAVEL)
        self.assertTrue(ov_above_30k)
        self.assertIn("30,000", detail_30k or "")

        # Boundary 45.0 and 54.99 with 35,000 lb load
        self.assertEqual(classify_wind(45.0, 35000.0)[0], RiskLevel.NO_TRAVEL)
        self.assertEqual(classify_wind(54.99, 35000.0)[0], RiskLevel.NO_TRAVEL)

        # Rule 3: 35.0 <= wind < 45.0 AND load > 40,000 -> Severe
        level_35k, ov_35k, _ = classify_wind(39.0, 35000.0)
        self.assertEqual(level_35k, RiskLevel.HIGH)
        self.assertFalse(ov_35k)

        level_exact_40k, ov_40k, _ = classify_wind(39.0, 40000.0)
        self.assertEqual(level_exact_40k, RiskLevel.HIGH)
        self.assertFalse(ov_40k)

        level_above_40k, ov_above_40k, detail_40k = classify_wind(39.0, 42000.0)
        self.assertEqual(level_above_40k, RiskLevel.SEVERE)
        self.assertTrue(ov_above_40k)
        self.assertIn("40,000", detail_40k or "")

    def test_evaluate_checkpoint_risk_max_and_explanations(self) -> None:
        # Load override wind + moderate rain -> Severe, override flagged
        ev = evaluate_checkpoint_risk(
            wind_mph=40.0,
            rain_in_hr=0.15,
            snow_in_hr=0.0,
            load_weight_lbs=42000.0,
        )
        self.assertEqual(ev.risk_level, RiskLevel.SEVERE)
        self.assertTrue(ev.load_override_applied)
        self.assertTrue(any("40,000" in reason for reason in ev.triggered_by))
        self.assertTrue(any("Rain" in reason for reason in ev.triggered_by))

        # Rain exceeds wind -> No Travel driven by rain
        ev_rain = evaluate_checkpoint_risk(
            wind_mph=15.0,
            rain_in_hr=1.25,
            snow_in_hr=0.0,
            load_weight_lbs=25000.0,
        )
        self.assertEqual(ev_rain.risk_level, RiskLevel.NO_TRAVEL)
        self.assertFalse(ev_rain.load_override_applied)
        self.assertIn("Rain 1.25 in/hr", ev_rain.triggered_by[0])


class PolylineSamplerTests(SimpleTestCase):
    """Test Haversine distance sampling, step-duration ETA interpolation, and midpoint weights."""

    def _eastward_lon_for_miles(self, lat: float, miles: float) -> float:
        # Solve lon delta roughly so haversine gives ~miles, then measure exact miles
        return -105.0 + miles / (69.172 * math.cos(math.radians(lat)))

    def test_step_duration_eta_interpolation_is_non_flat(self) -> None:
        lat = 40.0
        lon0 = -105.0
        lon1 = self._eastward_lon_for_miles(lat, 50.0)
        lon2 = self._eastward_lon_for_miles(lat, 100.0)

        seg1_miles = haversine_miles(lat, lon0, lat, lon1)
        seg2_miles = haversine_miles(lat, lon1, lat, lon2)
        total_expected_miles = seg1_miles + seg2_miles

        # Step 1 takes 7200s (slow 25 mph mountain pass); Step 2 takes 3600s (fast 50 mph highway)
        osrm_route = {
            "distance": total_expected_miles * METERS_PER_MILE,
            "duration": 10800.0,
            "geometry": {
                "type": "LineString",
                "coordinates": [[lon0, lat], [lon1, lat], [lon2, lat]],
            },
            "legs": [
                {
                    "steps": [
                        {
                            "distance": seg1_miles * METERS_PER_MILE,
                            "duration": 7200.0,
                            "geometry": {
                                "type": "LineString",
                                "coordinates": [[lon0, lat], [lon1, lat]],
                            },
                        },
                        {
                            "distance": seg2_miles * METERS_PER_MILE,
                            "duration": 3600.0,
                            "geometry": {
                                "type": "LineString",
                                "coordinates": [[lon1, lat], [lon2, lat]],
                            },
                        },
                    ]
                }
            ],
        }

        departure = datetime(2026, 12, 14, 12, 0, 0, tzinfo=timezone.utc)
        cps, total_miles, duration_mins = sample_route_checkpoints(
            osrm_route, departure_dt=departure, sample_interval_miles=25.0
        )

        self.assertAlmostEqual(total_miles, total_expected_miles, places=3)
        self.assertAlmostEqual(duration_mins, 180.0, places=2)
        self.assertEqual([round(cp.mile_marker) for cp in cps], [0, 25, 50, 75, 100])

        # Verify midpoint segment weights sum exactly to total_miles
        self.assertAlmostEqual(
            sum(cp.segment_miles for cp in cps),
            total_miles,
            places=6,
        )

        # Verify non-flat ETA: mile 25 is ~+1.0h (13:00Z), mile 50 is ~+2.0h (14:00Z),
        # NOT +1.5h (13:30Z) as flat average speed would produce!
        self.assertAlmostEqual(cps[1].elapsed_seconds, 3600.0, delta=120.0)
        self.assertAlmostEqual(cps[2].elapsed_seconds, 7200.0, delta=120.0)
        self.assertAlmostEqual(cps[3].elapsed_seconds, 9000.0, delta=120.0)
        self.assertAlmostEqual(cps[4].elapsed_seconds, 10800.0, delta=5.0)

    def test_midpoint_weights_on_non_divisible_route_length(self) -> None:
        lat = 40.0
        lon0 = -105.0
        lon1 = self._eastward_lon_for_miles(lat, 63.0)
        osrm_route = {
            "distance": 63.0 * METERS_PER_MILE,
            "duration": 3600.0,
            "geometry": {"type": "LineString", "coordinates": [[lon0, lat], [lon1, lat]]},
            "legs": [{"steps": [{"distance": 63.0 * METERS_PER_MILE, "duration": 3600.0}]}],
        }
        departure = datetime(2026, 12, 14, 12, 0, 0, tzinfo=timezone.utc)
        cps, total_miles, _ = sample_route_checkpoints(
            osrm_route, departure_dt=departure, sample_interval_miles=25.0
        )
        # Expect 0, 25, 50, and endpoint (~63)
        self.assertEqual(len(cps), 4)
        self.assertEqual(cps[0].mile_marker, 0.0)
        self.assertEqual(cps[1].mile_marker, 25.0)
        self.assertEqual(cps[2].mile_marker, 50.0)
        self.assertAlmostEqual(cps[3].mile_marker, total_miles, places=2)
        self.assertAlmostEqual(sum(cp.segment_miles for cp in cps), total_miles, places=6)

    def test_nearest_hourly_timestamp_matching(self) -> None:
        times = parse_forecast_timestamps(
            ["2026-12-14T12:00", "2026-12-14T13:00", "2026-12-14T14:00"]
        )
        self.assertEqual(
            match_eta_to_forecast_hour(
                datetime(2026, 12, 14, 12, 20, tzinfo=timezone.utc), times
            ),
            0,
        )
        self.assertEqual(
            match_eta_to_forecast_hour(
                datetime(2026, 12, 14, 13, 35, tzinfo=timezone.utc), times
            ),
            2,
        )


class RouteRankingTests(SimpleTestCase):
    """Test strict 5-level route tie-breaker sort and dynamic load-weight rank shifts."""

    def _build_route(
        self,
        route_id: str,
        name: str,
        duration_minutes: float,
        segments: list[tuple[float, RiskLevel, bool]],
    ) -> RouteSummary:
        cps = [
            _make_dummy_checkpoint(i, seg_mi, level, override)
            for i, (seg_mi, level, override) in enumerate(segments)
        ]
        total = sum(s[0] for s in segments)
        return aggregate_route_metrics(
            route_id=route_id,
            name=name,
            total_miles=total,
            duration_minutes=duration_minutes,
            departure_iso="2026-12-14T12:00:00Z",
            arrival_iso="2026-12-14T14:00:00Z",
            geometry={"type": "LineString", "coordinates": [[-105.0, 40.0], [-104.8, 41.1]]},
            checkpoints=cps,
        )

    def test_viable_beats_no_travel_even_with_higher_severe_and_duration(self) -> None:
        r_no_travel = self._build_route(
            "r1",
            "Route 1",
            duration_minutes=90.0,
            segments=[(75.0, RiskLevel.LOW, False), (25.0, RiskLevel.NO_TRAVEL, False)],
        )
        r_viable_severe = self._build_route(
            "r2",
            "Route 2",
            duration_minutes=150.0,
            segments=[(50.0, RiskLevel.LOW, False), (50.0, RiskLevel.SEVERE, False)],
        )
        r_less_viable = self._build_route(
            "r3",
            "Route 3",
            duration_minutes=80.0,
            segments=[(50.0, RiskLevel.LOW, False), (50.0, RiskLevel.NO_TRAVEL, False)],
        )

        ranked = rank_routes([r_no_travel, r_viable_severe, r_less_viable], 25000.0)
        self.assertEqual([r.route_id for r in ranked], ["r2", "r1", "r3"])
        self.assertTrue(ranked[0].is_recommended)
        self.assertIn("No Travel miles", ranked[0].recommendation_reason)

    def test_four_level_tie_breakers(self) -> None:
        # Level 2: fewest severe_miles
        r_high_severe = self._build_route(
            "r1", "Route 1", 90.0, [(50.0, RiskLevel.LOW, False), (50.0, RiskLevel.SEVERE, True)]
        )
        r_zero_severe = self._build_route(
            "r2", "Route 2", 110.0, [(50.0, RiskLevel.LOW, False), (50.0, RiskLevel.HIGH, False)]
        )
        ranked_l2 = rank_routes([r_high_severe, r_zero_severe], 42000.0)
        self.assertEqual(ranked_l2[0].route_id, "r2")
        self.assertIn("42,000 lb load triggered wind override", ranked_l2[0].recommendation_reason)

        # Level 3: tied severe (0), fewest high_miles wins
        r_more_high = self._build_route(
            "r1", "Route 1", 90.0, [(50.0, RiskLevel.LOW, False), (50.0, RiskLevel.HIGH, False)]
        )
        r_less_high = self._build_route(
            "r2", "Route 2", 110.0, [(75.0, RiskLevel.LOW, False), (25.0, RiskLevel.HIGH, False)]
        )
        ranked_l3 = rank_routes([r_more_high, r_less_high], 25000.0)
        self.assertEqual(ranked_l3[0].route_id, "r2")

        # Level 4: tied severe (0) and high (0), lowest avg_risk_score wins
        r_more_mod = self._build_route(
            "r1", "Route 1", 90.0, [(25.0, RiskLevel.LOW, False), (75.0, RiskLevel.MODERATE, False)]
        )
        r_less_mod = self._build_route(
            "r2", "Route 2", 110.0, [(75.0, RiskLevel.LOW, False), (25.0, RiskLevel.MODERATE, False)]
        )
        ranked_l4 = rank_routes([r_more_mod, r_less_mod], 25000.0)
        self.assertEqual(ranked_l4[0].route_id, "r2")

        # Level 5: identical risk metrics -> shortest duration_minutes wins
        r_slower = self._build_route(
            "r1", "Route 1", 125.0, [(75.0, RiskLevel.LOW, False), (25.0, RiskLevel.MODERATE, False)]
        )
        r_faster = self._build_route(
            "r2", "Route 2", 95.0, [(75.0, RiskLevel.LOW, False), (25.0, RiskLevel.MODERATE, False)]
        )
        ranked_l5 = rank_routes([r_slower, r_faster], 25000.0)
        self.assertEqual(ranked_l5[0].route_id, "r2")
        self.assertIn("saving 30 min", ranked_l5[0].recommendation_reason)

    def test_dynamic_ranking_shift_from_light_to_heavy_load(self) -> None:
        # Route 1 is faster but encounters 40 mph wind; Route 2 is slightly slower with 28 mph wind.
        def evaluate_corridor(load_lbs: float) -> list[RouteSummary]:
            ev1 = evaluate_checkpoint_risk(40.0, 0.0, 0.0, load_lbs)
            ev2 = evaluate_checkpoint_risk(28.0, 0.0, 0.0, load_lbs)
            # Route 1 has 50 mi clear + 25 mi at 40 mph (90 min)
            # Route 2 has 50 mi clear + 25 mi at 28 mph (110 min) -> Wait: at 25k lb, Route 2 has 0 High vs 25 High,
            # so let's make Route 1 have 25 mi at 40 mph (High under 40k, Severe over 40k) and Route 2 have 25 mi at 36 mph?
            # Even clearer: Route 1 has 48 mph wind (Severe at 25k, No Travel at 35k) while Route 2 has 40 mph wind (High at 25k, High at 35k)!
            ev_r1 = evaluate_checkpoint_risk(48.0, 0.0, 0.0, load_lbs)
            ev_r2 = evaluate_checkpoint_risk(38.0, 0.0, 0.0, load_lbs)
            # Suppose at 25k: Route 1 has 50 mi Low + 25 mi Severe (Wait: Route 2 has 50 mi Severe? Let's test 25k vs 42k!)
            # Scenario: Route 1 = 25 mi @ 38 mph (High at 25k, Severe at 42k), 100 min
            #           Route 2 = 50 mi @ 36 mph? No, Route 2 = 50 mi @ 38 mph? Wait:
            # At 25k lb: Route 1 = 25 mi High (100 min), Route 2 = 25 mi High (120 min) -> Route 1 wins!
            # Wait: at 42k lb, BOTH become Severe; what if Route 1 has 25 mi @ 47 mph (Severe at 25k -> No Travel at 35k)
            # and Route 2 has 50 mi @ 46 mph (Severe)? Wait:
            # Better: Route 1 has 25 mi @ 40 mph (High at 25k, Severe at 42k), 95 min.
            #         Route 2 has 40 mi @ 30 mph (Moderate at all loads), wait -> Route 2 always has 0 High so Route 2 would win at 25k too.
            # What makes Route 1 win at 25k and Route 2 win at 42k?
            # Route 1 has 20 mi @ 40 mph (High at 25k, Severe at 42k) + 80 mi Low (duration 90 min).
            # Route 2 has 30 mi @ 36 mph? No, 30 mi @ 36 mph also turns Severe at 42k.
            # Route 1: 20 mi @ 48 mph (Severe at 25k, NO_TRAVEL at 35k!), 80 mi Low (90 min).
            # Route 2: 40 mi @ 46 mph? Wait: 46 mph ALSO turns NO_TRAVEL at 35k.
            # Route 2: 30 mi @ 40 mph (High at 25k, Severe at 42k) -> at 25k: Route 1 has 20 Severe > 0 Severe so Route 2 wins.
            # Aha! At 25k lb: Route 1 has 20 mi @ 40 mph (High, 20 < 30), Route 2 has 30 mi @ 30 mph? No, 30 mph is Moderate.
            # What if Route 1 has 20 mi @ 40 mph (High at 25k, Severe at 42k) and Route 2 has 30 mi @ 28 mph + 20 mi @ 37 mph?
            # Actually: Rain! Route 1 has 20 mi @ 40 mph wind (High at 25k, Severe at 42k), 90 min.
            # Route 2 has 30 mi @ 0.30 in/hr rain (High at BOTH 25k and 42k!), 100 min!
            # At 25k lb: Route 1 has 20 High < 30 High -> Route 1 wins!
            # At 42k lb: Route 1 jumps to 20 Severe > 0 Severe on Route 2 -> Route 2 wins!
            _ = ev1, ev2, ev_r1, ev_r2
            cp1 = ScoredCheckpoint(
                0, 40.0, -105.0, 0.0, 20.0, "2026-12-14T12:00:00Z", "2026-12-14T12:00:00Z",
                40.0, 0.0, 0.0, evaluate_checkpoint_risk(40.0, 0.0, 0.0, load_lbs)
            )
            cp2 = ScoredCheckpoint(
                0, 40.2, -104.8, 0.0, 30.0, "2026-12-14T12:00:00Z", "2026-12-14T12:00:00Z",
                10.0, 0.30, 0.0, evaluate_checkpoint_risk(10.0, 0.30, 0.0, load_lbs)
            )
            r1 = aggregate_route_metrics(
                "r1", "Route 1", 20.0, 90.0, "2026-12-14T12:00:00Z", "2026-12-14T13:30:00Z",
                {"type": "LineString", "coordinates": []}, [cp1]
            )
            r2 = aggregate_route_metrics(
                "r2", "Route 2", 30.0, 100.0, "2026-12-14T12:00:00Z", "2026-12-14T13:40:00Z",
                {"type": "LineString", "coordinates": []}, [cp2]
            )
            return rank_routes([r1, r2], load_lbs)

        light_ranked = evaluate_corridor(25000.0)
        heavy_ranked = evaluate_corridor(42000.0)
        self.assertEqual(light_ranked[0].route_id, "r1")
        self.assertEqual(heavy_ranked[0].route_id, "r2")


class HeatmapAndAPITests(SimpleTestCase):
    """Test corridor grid generation, GeoJSON h0..h48 scoring, and mocked API endpoints."""

    def test_heatmap_grid_and_geojson_h0_to_h48(self) -> None:
        routes_coords = [
            [[-105.0, 39.7], [-104.9, 40.4], [-104.8, 41.1]],
            [[-105.0, 39.7], [-104.5, 40.4], [-104.8, 41.1]],
            [[-105.0, 39.7], [-105.3, 40.4], [-104.8, 41.1]],
        ]
        grid = generate_corridor_grid(routes_coords, corridor_miles=30.0, target_points=80)
        self.assertGreaterEqual(len(grid), 60)
        self.assertLessEqual(len(grid), 85)

        dep = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
        hours = [(dep + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(60)]
        weather_map = {
            (round(lat, 4), round(lon, 4)): {
                "time": hours,
                "wind_speed_10m": [10.0 if h != 10 else 48.0 for h in range(60)],
                "rain": [0.0 for _ in range(60)],
                "snowfall": [0.0 for _ in range(60)],
            }
            for lat, lon in grid
        }

        geojson = build_heatmap_geojson(grid, weather_map, dep, load_weight_lbs=35000.0)
        self.assertEqual(geojson["type"], "FeatureCollection")
        self.assertEqual(len(geojson["features"]), len(grid))

        sample_props = geojson["features"][0]["properties"]
        for h in range(49):
            self.assertIn(f"h{h}", sample_props)
        self.assertEqual(sample_props["h0"], int(RiskLevel.LOW))
        # At h10, wind 48 mph + 35,000 lb load (>30,000) -> No Travel (5)
        self.assertEqual(sample_props["h10"], int(RiskLevel.NO_TRAVEL))

    @patch("routing.external_apis.requests.get")
    def test_geocode_photon_and_nominatim_fallback(self, mock_get) -> None:
        client = APIClient()

        # Missing query -> 400
        resp_bad = client.get("/api/geocode/")
        self.assertEqual(resp_bad.status_code, 400)

        # Photon returns empty features -> fallback to Nominatim
        class MockResp:
            def __init__(self, status_code: int, payload):
                self.status_code = status_code
                self._payload = payload

            def json(self):
                return self._payload

            def raise_for_status(self):
                if self.status_code >= 400:
                    raise RuntimeError("http error")

        mock_get.side_effect = [
            MockResp(200, {"features": []}),
            MockResp(
                200,
                [
                    {
                        "lat": "39.739236",
                        "lon": "-104.984862",
                        "display_name": "Denver, Colorado, United States",
                        "address": {"city": "Denver", "state": "Colorado"},
                    }
                ],
            ),
        ]

        resp = client.get("/api/geocode/?q=Denver")
        self.assertEqual(resp.status_code, 200)
        results = resp.json()["results"]
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["provider"], "nominatim")
        self.assertAlmostEqual(results[0]["lat"], 39.739236, places=4)

    @patch("routing.views.fetch_batched_weather")
    @patch("routing.views.fetch_three_routes")
    def test_analyze_routes_endpoint_validation_and_response(
        self, mock_routes, mock_weather
    ) -> None:
        client = APIClient()

        # Invalid interval & negative weight
        bad_resp = client.post(
            "/api/routes/analyze/",
            data={
                "origin": {"label": "Denver, CO", "lat": 39.7392, "lon": -104.9903},
                "destination": {"label": "Cheyenne, WY", "lat": 41.14, "lon": -104.8202},
                "load_weight_lbs": -500,
                "sample_interval_miles": 15,
            },
            format="json",
        )
        self.assertEqual(bad_resp.status_code, 400)

        def make_route(mid_lon: float, dur_s: float) -> dict:
            return {
                "distance": 160934.0,
                "duration": dur_s,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[-104.99, 39.74], [mid_lon, 40.44], [-104.82, 41.14]],
                },
                "legs": [
                    {
                        "steps": [
                            {
                                "distance": 80467.0,
                                "duration": dur_s / 2,
                                "ref": "I-25 N",
                                "geometry": {
                                    "type": "LineString",
                                    "coordinates": [[-104.99, 39.74], [mid_lon, 40.44]],
                                },
                            },
                            {
                                "distance": 80467.0,
                                "duration": dur_s / 2,
                                "ref": "I-25 N",
                                "geometry": {
                                    "type": "LineString",
                                    "coordinates": [[mid_lon, 40.44], [-104.82, 41.14]],
                                },
                            },
                        ]
                    }
                ],
                "_corridor_summary": "via I-25 N",
                "_source": "osrm",
            }

        mock_routes.return_value = [
            make_route(-104.90, 5400.0),
            make_route(-104.60, 6200.0),
            make_route(-105.20, 6600.0),
        ]

        dep = datetime(2026, 12, 14, 15, 0, tzinfo=timezone.utc)
        hours = [(dep + timedelta(hours=h)).strftime("%Y-%m-%dT%H:%M") for h in range(72)]

        def fake_weather(points, forecast_days=4):
            return {
                (round(lat, 4), round(lon, 4)): {
                    "time": hours,
                    "wind_speed_10m": [15.0 for _ in hours],
                    "rain": [0.0 for _ in hours],
                    "snowfall": [0.0 for _ in hours],
                }
                for lat, lon in points
            }

        mock_weather.side_effect = fake_weather

        resp = client.post(
            "/api/routes/analyze/",
            data={
                "origin": {"label": "Denver, CO", "lat": 39.7392, "lon": -104.9903},
                "destination": {"label": "Cheyenne, WY", "lat": 41.14, "lon": -104.8202},
                "departure_time": "2026-12-14T15:00:00Z",
                "load_weight_lbs": 35000,
                "sample_interval_miles": 25,
            },
            format="json",
        )
        self.assertEqual(resp.status_code, 200)
        body = resp.json()
        self.assertEqual(len(body["routes"]), 3)
        self.assertTrue(body["routes"][0]["is_recommended"])
        self.assertEqual(body["heatmap"]["type"], "FeatureCollection")
        self.assertGreaterEqual(len(body["heatmap"]["features"]), 60)

    @patch("routing.external_apis._query_osrm_via_waypoint")
    @patch("routing.external_apis._query_osrm_direct")
    def test_osrm_sparse_corridor_generates_three_distinct_routes(
        self, mock_direct, mock_via
    ) -> None:
        from routing.external_apis import GeocodedLocation, fetch_three_routes

        origin = GeocodedLocation("Denver, CO", "Denver, CO", 39.7392, -104.9903, "test")
        dest = GeocodedLocation("Cheyenne, WY", "Cheyenne, WY", 41.14, -104.8202, "test")

        def make_osrm_route(mid_lon: float, dist_m: float, dur_s: float) -> dict:
            return {
                "distance": dist_m,
                "duration": dur_s,
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[-104.9903, 39.7392], [mid_lon, 40.44], [-104.8202, 41.14]],
                },
                "legs": [{"steps": [{"distance": dist_m, "duration": dur_s, "ref": "I-25 N"}]}],
            }

        # OSRM direct returns only 1 route on a sparse corridor
        mock_direct.return_value = [make_osrm_route(-104.90, 160934.0, 5400.0)]

        # Waypoint queries return distinct parallel corridors on east & west offsets
        def fake_via(_orig, _via_lat, via_lon, _dest, session=None):
            if via_lon > -104.9:
                return make_osrm_route(-104.55, 175000.0, 6300.0)
            return make_osrm_route(-105.25, 180000.0, 6600.0)

        mock_via.side_effect = fake_via

        routes = fetch_three_routes(origin, dest)
        self.assertEqual(len(routes), 3)
        self.assertEqual(routes[0]["_source"], "osrm")
        self.assertEqual(routes[1]["_source"], "osrm_waypoint")
        self.assertEqual(routes[2]["_source"], "osrm_waypoint")

