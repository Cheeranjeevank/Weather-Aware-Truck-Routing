import {
  AlertTriangle,
  Clock,
  Navigation,
  OctagonAlert,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import { RISK_COLORS, type AnalyzedRoute } from "../types/routing";

interface RouteSummaryCardsProps {
  routes: AnalyzedRoute[];
  selectedRouteId: string | null;
  onSelectRoute: (routeId: string) => void;
}

function formatDuration(minutes: number): string {
  const totalMins = Math.max(0, Math.round(minutes));
  const hrs = Math.floor(totalMins / 60);
  const mins = totalMins % 60;
  if (hrs === 0) return `${mins}m`;
  return `${hrs}h ${mins}m`;
}

function formatArrivalEta(isoStr: string): string {
  const date = new Date(isoStr);
  if (Number.isNaN(date.getTime())) return isoStr;
  return new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export function RouteSummaryCards({
  routes,
  selectedRouteId,
  onSelectRoute,
}: RouteSummaryCardsProps) {
  if (routes.length === 0) {
    return (
      <div className="rounded-xl border border-dashed border-slate-800 bg-slate-900/40 p-5 text-center">
        <Navigation className="mx-auto h-6 w-6 text-slate-500" aria-hidden="true" />
        <h3 className="mt-2 text-sm font-semibold text-slate-200">
          Ready to Evaluate Freight Corridors
        </h3>
        <p className="mt-1 text-xs leading-relaxed text-slate-400">
          Choose a quick demo corridor above or enter an origin, destination, and
          load weight to compare 3 weather-scored truck routes.
        </p>
      </div>
    );
  }

  return (
    <section aria-labelledby="route-comparison-heading" className="space-y-2.5">
      <div className="flex items-center justify-between px-0.5">
        <h2
          id="route-comparison-heading"
          className="text-xs font-semibold uppercase tracking-wider text-slate-300"
        >
          Ranked Route Alternatives ({routes.length})
        </h2>
        <span className="text-[11px] text-slate-400">Click card to focus map</span>
      </div>

      <div className="space-y-2.5">
        {routes.map((route) => {
          const isSelected = route.route_id === selectedRouteId;
          const hasNoTravel = route.no_travel_miles > 0;
          const total = Math.max(route.total_miles, 0.01);

          const breakdownSegments = [
            { key: "low", label: "Low", miles: route.low_miles, color: RISK_COLORS[1] },
            { key: "mod", label: "Mod", miles: route.moderate_miles, color: RISK_COLORS[2] },
            { key: "high", label: "High", miles: route.high_miles, color: RISK_COLORS[3] },
            { key: "sev", label: "Severe", miles: route.severe_miles, color: RISK_COLORS[4] },
            { key: "nt", label: "No Travel", miles: route.no_travel_miles, color: RISK_COLORS[5] },
          ];

          return (
            <button
              key={route.route_id}
              type="button"
              onClick={() => onSelectRoute(route.route_id)}
              aria-pressed={isSelected}
              className={`w-full rounded-xl border p-3.5 text-left transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-400 ${
                isSelected
                  ? route.is_recommended
                    ? "border-emerald-500 bg-emerald-950/25 shadow-lg shadow-emerald-950/40"
                    : "border-sky-400 bg-sky-950/25 shadow-lg shadow-sky-950/40"
                  : "border-slate-800 bg-slate-900/70 hover:border-slate-600 hover:bg-slate-900"
              }`}
            >
              {/* Header Badges */}
              <div className="flex flex-wrap items-center justify-between gap-1.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="rounded-md bg-slate-800 px-2 py-0.5 text-[11px] font-bold text-slate-200">
                    Rank #{route.rank}
                  </span>

                  {route.is_recommended && !hasNoTravel && (
                    <span className="inline-flex items-center gap-1 rounded-md border border-emerald-500/40 bg-emerald-500/15 px-2 py-0.5 text-[11px] font-semibold text-emerald-300">
                      <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                      Recommended
                    </span>
                  )}

                  {route.is_recommended && hasNoTravel && (
                    <span className="inline-flex items-center gap-1 rounded-md border border-emerald-500/40 bg-emerald-500/15 px-2 py-0.5 text-[11px] font-semibold text-emerald-300">
                      <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                      Best Option
                    </span>
                  )}

                  {hasNoTravel && (
                    <span className="inline-flex items-center gap-1 rounded-md border border-red-500/50 bg-red-500/20 px-2 py-0.5 text-[11px] font-semibold text-red-200">
                      <OctagonAlert className="h-3 w-3" aria-hidden="true" />
                      No Travel Warning
                    </span>
                  )}

                  {route.load_override_triggered && (
                    <span className="inline-flex items-center gap-1 rounded-md border border-amber-500/40 bg-amber-500/15 px-2 py-0.5 text-[11px] font-semibold text-amber-200">
                      <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                      Load Override
                    </span>
                  )}
                </div>

                <span className="font-mono text-xs font-semibold text-slate-300">
                  Avg {route.avg_risk_score.toFixed(2)}
                </span>
              </div>

              {/* Route Title & Metrics */}
              <div className="mt-2 flex items-baseline justify-between gap-2">
                <div>
                  <span className="text-sm font-bold text-slate-100">{route.name}</span>
                  {route.corridor_summary && (
                    <span className="ml-1.5 text-xs text-slate-400">
                      {route.corridor_summary}
                    </span>
                  )}
                </div>
                <span className="shrink-0 text-sm font-semibold text-slate-200">
                  {route.total_miles.toFixed(1)} mi
                </span>
              </div>

              <div className="mt-1 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-300">
                <span className="inline-flex items-center gap-1">
                  <Clock className="h-3.5 w-3.5 text-slate-400" aria-hidden="true" />
                  {formatDuration(route.duration_minutes)}
                </span>
                <span className="text-slate-400">
                  ETA <span className="font-medium text-slate-200">{formatArrivalEta(route.arrival_iso)}</span>
                </span>
              </div>

              {/* Risk-Mile Breakdown Bar */}
              <div className="mt-2.5">
                <div
                  className="flex h-2 w-full overflow-hidden rounded-full bg-slate-800"
                  role="img"
                  aria-label={`Risk breakdown: ${route.low_miles} Low, ${route.moderate_miles} Moderate, ${route.high_miles} High, ${route.severe_miles} Severe, ${route.no_travel_miles} No Travel miles`}
                >
                  {breakdownSegments.map((seg) => {
                    if (seg.miles <= 0) return null;
                    const pct = (seg.miles / total) * 100;
                    return (
                      <div
                        key={seg.key}
                        style={{ width: `${pct}%`, backgroundColor: seg.color }}
                        title={`${seg.label}: ${seg.miles.toFixed(1)} mi`}
                      />
                    );
                  })}
                </div>

                <div className="mt-1.5 flex flex-wrap gap-x-2.5 gap-y-1 text-[11px]">
                  {breakdownSegments
                    .filter((seg) => seg.miles > 0 || seg.key === "low")
                    .map((seg) => (
                      <span
                        key={seg.key}
                        className="inline-flex items-center gap-1 text-slate-300"
                      >
                        <span
                          className="h-2 w-2 rounded-full"
                          style={{ backgroundColor: seg.color }}
                          aria-hidden="true"
                        />
                        <span>
                          {seg.label}:{" "}
                          <strong className="font-semibold text-slate-100">
                            {seg.miles.toFixed(1)}
                          </strong>{" "}
                          mi
                        </span>
                      </span>
                    ))}
                </div>
              </div>

              {/* Recommendation Rationale */}
              <div
                className={`mt-2.5 flex items-start gap-1.5 rounded-lg px-2.5 py-2 text-[11px] leading-relaxed ${
                  route.is_recommended
                    ? "bg-emerald-500/10 text-emerald-100"
                    : "bg-slate-950/60 text-slate-300"
                }`}
              >
                <ShieldAlert
                  className={`mt-0.5 h-3.5 w-3.5 shrink-0 ${
                    route.is_recommended ? "text-emerald-400" : "text-slate-400"
                  }`}
                  aria-hidden="true"
                />
                <span>{route.recommendation_reason}</span>
              </div>
            </button>
          );
        })}
      </div>
    </section>
  );
}
