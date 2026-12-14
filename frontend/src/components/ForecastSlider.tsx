import type React from "react";
import { Eye, EyeOff, Pause, Play } from "lucide-react";
import { RISK_COLORS, RISK_LABELS, type RiskLevelNum } from "../types/routing";

interface ForecastSliderProps {
  hourOffset: number;
  isPlaying: boolean;
  baseHourIso: string | null;
  showHeatmap: boolean;
  onHourChange: (hour: number) => void;
  onTogglePlay: () => void;
  onToggleHeatmap: () => void;
}

function formatForecastTimestamp(baseHourIso: string | null, hourOffset: number): {
  localStr: string;
  utcStr: string;
} {
  const baseDate = baseHourIso ? new Date(baseHourIso) : new Date();
  const safeBase = Number.isNaN(baseDate.getTime()) ? new Date() : baseDate;
  const target = new Date(safeBase.getTime() + hourOffset * 3600 * 1000);

  const localStr = new Intl.DateTimeFormat(undefined, {
    weekday: "short",
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(target);

  const utcStr = target.toISOString().slice(11, 16) + " UTC";
  return { localStr, utcStr };
}

const LEGEND_TIERS: RiskLevelNum[] = [1, 2, 3, 4, 5];

export function ForecastSlider({
  hourOffset,
  isPlaying,
  baseHourIso,
  showHeatmap,
  onHourChange,
  onTogglePlay,
  onToggleHeatmap,
}: ForecastSliderProps) {
  const { localStr, utcStr } = formatForecastTimestamp(baseHourIso, hourOffset);

  return (
    <div className="pointer-events-auto rounded-2xl border border-slate-700/80 bg-slate-950/90 px-4 py-3 shadow-2xl backdrop-blur-md">
      {/* Top Row: Play/Pause, Forecast Timestamp, Heatmap Toggle */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <button
            type="button"
            onClick={onTogglePlay}
            aria-label={isPlaying ? "Pause 48-hour forecast playback" : "Play 48-hour forecast playback"}
            className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-emerald-500/40 bg-emerald-500/15 text-emerald-300 transition hover:bg-emerald-500/25 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-400"
          >
            {isPlaying ? (
              <Pause className="h-4 w-4" aria-hidden="true" />
            ) : (
              <Play className="h-4 w-4 translate-x-0.5" aria-hidden="true" />
            )}
          </button>

          <div>
            <div className="flex items-center gap-2">
              <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 font-mono text-xs font-semibold text-emerald-300">
                Departure +{hourOffset}h
              </span>
              <span className="text-xs font-semibold text-slate-100">{localStr}</span>
              <span className="hidden font-mono text-[11px] text-slate-400 sm:inline">
                ({utcStr})
              </span>
            </div>
          </div>
        </div>

        <button
          type="button"
          onClick={onToggleHeatmap}
          aria-pressed={showHeatmap}
          className={`inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs font-medium transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-400 ${
            showHeatmap
              ? "border-emerald-500/50 bg-emerald-500/15 text-emerald-200"
              : "border-slate-700 bg-slate-900 text-slate-300 hover:border-slate-500"
          }`}
        >
          {showHeatmap ? (
            <Eye className="h-3.5 w-3.5" aria-hidden="true" />
          ) : (
            <EyeOff className="h-3.5 w-3.5" aria-hidden="true" />
          )}
          <span>{showHeatmap ? "Heatmap On" : "Heatmap Off"}</span>
        </button>
      </div>

      {/* Native Range Scrubber (Zero-Latency 60 FPS Paint Update) */}
      <div className="mt-1.5 flex items-center gap-3">
        <label htmlFor="forecast-hour-slider" className="visually-hidden">
          Forecast horizon hours after departure
        </label>
        <span className="font-mono text-[11px] text-slate-400">0h</span>
        <input
          id="forecast-hour-slider"
          type="range"
          min={0}
          max={48}
          step={1}
          value={hourOffset}
          aria-valuetext={`Departure plus ${hourOffset} hours (${localStr})`}
          onChange={(e) => onHourChange(Number(e.target.value))}
          style={
            {
              "--control-value": hourOffset,
              "--attr-min": 0,
              "--attr-max": 48,
            } as React.CSSProperties
          }
          className="forecast-slider"
        />
        <span className="font-mono text-[11px] text-slate-400">48h</span>
      </div>

      {/* Compact Color Legend */}
      <div className="mt-1 flex flex-wrap items-center justify-between gap-2 border-t border-slate-800/80 pt-2">
        <span className="text-[11px] font-medium text-slate-400">
          Corridor Weather Risk:
        </span>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          {LEGEND_TIERS.map((tier) => (
            <span
              key={tier}
              className="inline-flex items-center gap-1.5 text-[11px] text-slate-200"
            >
              <span
                className="h-2.5 w-2.5 rounded-full ring-1 ring-white/20"
                style={{ backgroundColor: RISK_COLORS[tier] }}
                aria-hidden="true"
              />
              {RISK_LABELS[tier]}
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
