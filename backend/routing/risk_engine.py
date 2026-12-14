"""Pure deterministic weather risk evaluation and route ranking engine.

Contains zero HTTP, database, or framework dependencies so all thresholds,
load-weight overrides, and route tie-breakers can be tested deterministically.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import IntEnum
from typing import Iterable


class RiskLevel(IntEnum):
    """Discrete operational risk levels ordered by increasing severity."""

    LOW = 1
    MODERATE = 2
    HIGH = 3
    SEVERE = 4
    NO_TRAVEL = 5

    @property
    def label(self) -> str:
        """Return human-readable display name for this risk tier."""
        return RISK_LABELS[self]


RISK_LABELS: dict[RiskLevel, str] = {
    RiskLevel.LOW: "Low",
    RiskLevel.MODERATE: "Moderate",
    RiskLevel.HIGH: "High",
    RiskLevel.SEVERE: "Severe",
    RiskLevel.NO_TRAVEL: "No Travel",
}


@dataclass(frozen=True)
class CheckpointRiskEvaluation:
    """Detailed risk evaluation result for a single weather observation."""

    risk_level: RiskLevel
    wind_risk: RiskLevel
    rain_risk: RiskLevel
    snow_risk: RiskLevel
    load_override_applied: bool
    triggered_by: list[str]
    override_detail: str | None = None

    @property
    def risk_label(self) -> str:
        return self.risk_level.label


@dataclass(frozen=True)
class ScoredCheckpoint:
    """A route checkpoint combined with weather metrics and risk evaluation."""

    index: int
    lat: float
    lon: float
    mile_marker: float
    segment_miles: float
    eta_iso: str
    forecast_hour_iso: str
    wind_mph: float
    rain_in_hr: float
    snow_in_hr: float
    evaluation: CheckpointRiskEvaluation


@dataclass
class RouteSummary:
    """Aggregated risk breakdown and metadata for a single candidate route."""

    route_id: str
    name: str
    total_miles: float
    duration_minutes: float
    departure_iso: str
    arrival_iso: str
    geometry: dict
    checkpoints: list[ScoredCheckpoint] = field(default_factory=list)
    no_travel_miles: float = 0.0
    severe_miles: float = 0.0
    high_miles: float = 0.0
    moderate_miles: float = 0.0
    low_miles: float = 0.0
    avg_risk_score: float = 1.0
    max_risk_level: RiskLevel = RiskLevel.LOW
    load_override_triggered: bool = False
    load_override_miles: float = 0.0
    rank: int = 1
    is_recommended: bool = False
    recommendation_reason: str = ""
    corridor_summary: str = ""
    source: str = "osrm"


def _sanitize_non_negative(value: float | int | None) -> float:
    """Convert optional numeric weather readings to a safe non-negative float."""
    if value is None:
        return 0.0
    try:
        numeric = float(value)
    except (TypeError, ValueError):
        return 0.0
    if numeric != numeric:  # NaN check
        return 0.0
    return max(0.0, numeric)


def classify_wind(
    wind_mph: float,
    load_weight_lbs: float,
) -> tuple[RiskLevel, bool, str | None]:
    """Classify wind speed (mph) with truck load-weight safety overrides.

    Continuous intervals:
      - < 25.0 -> Low
      - 25.0 <= wind < 35.0 -> Moderate
      - 35.0 <= wind < 45.0 -> High (Severe if load_weight_lbs > 40,000)
      - 45.0 <= wind < 55.0 -> Severe (No Travel if load_weight_lbs > 30,000)
      - >= 55.0 -> No Travel (any load)
    """
    wind = _sanitize_non_negative(wind_mph)
    load = _sanitize_non_negative(load_weight_lbs)

    if wind >= 55.0:
        return RiskLevel.NO_TRAVEL, False, None

    if wind >= 45.0:
        if load > 30000.0:
            detail = (
                f"{load:,.0f} lb load (>30,000 lb limit) elevated "
                f"{wind:.1f} mph wind to No Travel"
            )
            return RiskLevel.NO_TRAVEL, True, detail
        return RiskLevel.SEVERE, False, None

    if wind >= 35.0:
        if load > 40000.0:
            detail = (
                f"{load:,.0f} lb load (>40,000 lb limit) elevated "
                f"{wind:.1f} mph wind to Severe"
            )
            return RiskLevel.SEVERE, True, detail
        return RiskLevel.HIGH, False, None

    if wind >= 25.0:
        return RiskLevel.MODERATE, False, None

    return RiskLevel.LOW, False, None


def classify_rain(rain_in_hr: float) -> RiskLevel:
    """Classify rainfall rate (inches/hour) using continuous intervals."""
    rain = _sanitize_non_negative(rain_in_hr)
    if rain > 1.00:
        return RiskLevel.NO_TRAVEL
    if rain >= 0.50:
        return RiskLevel.SEVERE
    if rain >= 0.25:
        return RiskLevel.HIGH
    if rain >= 0.10:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def classify_snow(snow_in_hr: float) -> RiskLevel:
    """Classify snowfall rate (inches/hour) using continuous intervals."""
    snow = _sanitize_non_negative(snow_in_hr)
    if snow > 3.0:
        return RiskLevel.NO_TRAVEL
    if snow >= 2.0:
        return RiskLevel.SEVERE
    if snow >= 1.0:
        return RiskLevel.HIGH
    if snow >= 0.5:
        return RiskLevel.MODERATE
    return RiskLevel.LOW


def evaluate_checkpoint_risk(
    wind_mph: float | None,
    rain_in_hr: float | None,
    snow_in_hr: float | None,
    load_weight_lbs: float,
) -> CheckpointRiskEvaluation:
    """Evaluate overall checkpoint risk = max(wind_risk, rain_risk, snow_risk)."""
    wind = _sanitize_non_negative(wind_mph)
    rain = _sanitize_non_negative(rain_in_hr)
    snow = _sanitize_non_negative(snow_in_hr)

    wind_risk, wind_override, override_detail = classify_wind(wind, load_weight_lbs)
    rain_risk = classify_rain(rain)
    snow_risk = classify_snow(snow)

    final_risk = max(wind_risk, rain_risk, snow_risk)

    # Record factors >= MODERATE in descending severity, noting load overrides explicitly.
    reasons_with_level: list[tuple[int, str]] = []
    if wind_risk > RiskLevel.LOW:
        if wind_override and override_detail:
            reasons_with_level.append(
                (int(wind_risk), f"Wind {wind:.1f} mph ({override_detail})")
            )
        else:
            reasons_with_level.append(
                (int(wind_risk), f"Wind {wind:.1f} mph → {wind_risk.label}")
            )
    if rain_risk > RiskLevel.LOW:
        reasons_with_level.append(
            (int(rain_risk), f"Rain {rain:.2f} in/hr → {rain_risk.label}")
        )
    if snow_risk > RiskLevel.LOW:
        reasons_with_level.append(
            (int(snow_risk), f"Snow {snow:.2f} in/hr → {snow_risk.label}")
        )

    reasons_with_level.sort(key=lambda item: item[0], reverse=True)
    triggered_by = [text for _, text in reasons_with_level]
    if not triggered_by:
        triggered_by = ["Clear conditions (all weather below advisory thresholds)"]

    effective_override = wind_override and wind_risk == final_risk
    return CheckpointRiskEvaluation(
        risk_level=final_risk,
        wind_risk=wind_risk,
        rain_risk=rain_risk,
        snow_risk=snow_risk,
        load_override_applied=wind_override,
        triggered_by=triggered_by,
        override_detail=override_detail if effective_override or wind_override else None,
    )


def aggregate_route_metrics(
    route_id: str,
    name: str,
    total_miles: float,
    duration_minutes: float,
    departure_iso: str,
    arrival_iso: str,
    geometry: dict,
    checkpoints: Iterable[ScoredCheckpoint],
    corridor_summary: str = "",
    source: str = "osrm",
) -> RouteSummary:
    """Compute risk-mile breakdowns and distance-weighted avg_risk_score."""
    cp_list = list(checkpoints)
    tier_miles: dict[RiskLevel, float] = {
        RiskLevel.NO_TRAVEL: 0.0,
        RiskLevel.SEVERE: 0.0,
        RiskLevel.HIGH: 0.0,
        RiskLevel.MODERATE: 0.0,
        RiskLevel.LOW: 0.0,
    }
    weighted_risk_sum = 0.0
    max_risk = RiskLevel.LOW
    override_triggered = False
    override_miles = 0.0

    for cp in cp_list:
        level = cp.evaluation.risk_level
        tier_miles[level] += cp.segment_miles
        weighted_risk_sum += int(level) * cp.segment_miles
        if level > max_risk:
            max_risk = level
        if cp.evaluation.load_override_applied:
            override_triggered = True
            override_miles += cp.segment_miles

    effective_total = total_miles if total_miles > 0 else sum(
        cp.segment_miles for cp in cp_list
    )
    if effective_total > 0:
        avg_risk = weighted_risk_sum / effective_total
    elif cp_list:
        avg_risk = float(cp_list[0].evaluation.risk_level)
    else:
        avg_risk = float(RiskLevel.LOW)

    def _round_miles(val: float) -> float:
        if val <= 0.0:
            return 0.0
        rounded = round(val, 2)
        return rounded if rounded > 0.0 else 0.01

    return RouteSummary(
        route_id=route_id,
        name=name,
        total_miles=round(total_miles, 2),
        duration_minutes=round(duration_minutes, 1),
        departure_iso=departure_iso,
        arrival_iso=arrival_iso,
        geometry=geometry,
        checkpoints=cp_list,
        no_travel_miles=_round_miles(tier_miles[RiskLevel.NO_TRAVEL]),
        severe_miles=_round_miles(tier_miles[RiskLevel.SEVERE]),
        high_miles=_round_miles(tier_miles[RiskLevel.HIGH]),
        moderate_miles=_round_miles(tier_miles[RiskLevel.MODERATE]),
        low_miles=_round_miles(tier_miles[RiskLevel.LOW]),
        avg_risk_score=round(avg_risk, 3),
        max_risk_level=max_risk,
        load_override_triggered=override_triggered,
        load_override_miles=_round_miles(override_miles),
        corridor_summary=corridor_summary,
        source=source,
    )


def _format_duration_delta(delta_minutes: float) -> str:
    """Format duration difference in minutes cleanly."""
    rounded = int(round(abs(delta_minutes)))
    if rounded == 0:
        return "same travel time"
    hours, mins = divmod(rounded, 60)
    time_str = f"{hours}h {mins}m" if hours else f"{mins} min"
    return f"saving {time_str}" if delta_minutes < 0 else f"adding {time_str}"


def _build_recommendation_reason(
    winner: RouteSummary,
    runner_up: RouteSummary | None,
    load_weight_lbs: float,
) -> str:
    """Generate a specific explanation for why Rank #1 beat the runner-up."""
    if runner_up is None:
        if winner.no_travel_miles > 0:
            return (
                f"No Travel Warning: {winner.no_travel_miles:.1f} No Travel miles "
                f"detected along route."
            )
        return (
            f"Recommended: {winner.severe_miles:.1f} Severe miles, "
            f"{winner.high_miles:.1f} High miles, avg risk {winner.avg_risk_score:.2f}."
        )

    duration_delta = winner.duration_minutes - runner_up.duration_minutes
    time_phrase = _format_duration_delta(duration_delta)

    override_note = ""
    if runner_up.load_override_triggered:
        override_note = f" ({load_weight_lbs:,.0f} lb load triggered wind override)"
    elif winner.load_override_triggered:
        override_note = f" (with {load_weight_lbs:,.0f} lb load wind override active)"

    prefix = (
        "No Travel Warning — lowest-exposure option: "
        if winner.no_travel_miles > 0
        else "Recommended: "
    )

    if winner.no_travel_miles != runner_up.no_travel_miles:
        return (
            f"{prefix}{winner.no_travel_miles:.1f} No Travel miles vs. "
            f"{runner_up.no_travel_miles:.1f} No Travel miles on {runner_up.name}"
            f"{override_note}, {time_phrase}."
        )

    if winner.severe_miles != runner_up.severe_miles:
        return (
            f"{prefix}{winner.severe_miles:.1f} Severe miles vs. "
            f"{runner_up.severe_miles:.1f} Severe miles on {runner_up.name}"
            f"{override_note}, {time_phrase}."
        )

    if winner.high_miles != runner_up.high_miles:
        return (
            f"{prefix}{winner.high_miles:.1f} High miles vs. "
            f"{runner_up.high_miles:.1f} High miles on {runner_up.name}"
            f"{override_note}, {time_phrase}."
        )

    if winner.avg_risk_score != runner_up.avg_risk_score:
        return (
            f"{prefix}lower average risk ({winner.avg_risk_score:.2f} vs. "
            f"{runner_up.avg_risk_score:.2f} on {runner_up.name}){override_note}, "
            f"{time_phrase}."
        )

    return (
        f"{prefix}tied weather risk ({winner.avg_risk_score:.2f}) with "
        f"{runner_up.name}, {time_phrase}."
    )


def _build_alternative_reason(
    route: RouteSummary,
    winner: RouteSummary,
    load_weight_lbs: float,
) -> str:
    """Generate a concise comparison rationale for ranked alternative routes."""
    if route.no_travel_miles > winner.no_travel_miles:
        override_tag = (
            f" ({load_weight_lbs:,.0f} lb load triggered wind override)"
            if route.load_override_triggered
            else ""
        )
        return (
            f"+{route.no_travel_miles - winner.no_travel_miles:.1f} No Travel miles "
            f"vs. {winner.name}{override_tag}."
        )
    if route.severe_miles > winner.severe_miles:
        override_tag = (
            f" ({load_weight_lbs:,.0f} lb load triggered wind override)"
            if route.load_override_triggered
            else ""
        )
        return (
            f"+{route.severe_miles - winner.severe_miles:.1f} Severe miles "
            f"vs. {winner.name}{override_tag}."
        )
    if route.high_miles > winner.high_miles:
        return (
            f"+{route.high_miles - winner.high_miles:.1f} High miles vs. {winner.name}."
        )
    if route.avg_risk_score > winner.avg_risk_score:
        return (
            f"Higher avg risk score ({route.avg_risk_score:.2f} vs. "
            f"{winner.avg_risk_score:.2f} on {winner.name})."
        )
    delta = int(round(route.duration_minutes - winner.duration_minutes))
    if delta > 0:
        return f"+{delta} min longer than {winner.name} at equal risk."
    return f"Alternative corridor vs. {winner.name}."


def rank_routes(
    routes: list[RouteSummary],
    load_weight_lbs: float,
) -> list[RouteSummary]:
    """Sort candidate routes in strict safety-first priority order.

    Priority:
      1. Viable routes (no_travel_miles == 0) ahead of non-viable (no_travel_miles ascending)
      2. Fewest severe_miles
      3. Fewest high_miles
      4. Lowest avg_risk_score
      5. Shortest duration_minutes
    """
    if not routes:
        return []

    sorted_routes = sorted(
        routes,
        key=lambda r: (
            0 if r.no_travel_miles == 0 else 1,
            r.no_travel_miles,
            r.severe_miles,
            r.high_miles,
            r.avg_risk_score,
            r.duration_minutes,
            r.route_id,
        ),
    )

    winner = sorted_routes[0]
    runner_up = sorted_routes[1] if len(sorted_routes) > 1 else None

    for idx, route in enumerate(sorted_routes, start=1):
        route.rank = idx
        route.is_recommended = idx == 1
        if idx == 1:
            route.recommendation_reason = _build_recommendation_reason(
                winner, runner_up, load_weight_lbs
            )
        else:
            route.recommendation_reason = _build_alternative_reason(
                route, winner, load_weight_lbs
            )

    return sorted_routes
