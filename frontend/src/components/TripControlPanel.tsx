import React, { useEffect, useId, useRef, useState } from "react";
import {
  ArrowUpDown,
  CalendarClock,
  Compass,
  Loader2,
  MapPin,
  Scale,
  Sparkles,
} from "lucide-react";
import { geocodeLocation } from "../api/routingApi";
import {
  DEMO_SCENARIOS,
  type DemoScenario,
  type LocationPoint,
  type SampleIntervalMiles,
} from "../types/routing";

interface LocationAutocompleteProps {
  label: string;
  placeholder: string;
  value: string;
  selectedPoint: LocationPoint | null;
  onChange: (text: string, point: LocationPoint | null) => void;
  enterKeyHint?: "next" | "done";
}

function LocationAutocomplete({
  label,
  placeholder,
  value,
  selectedPoint,
  onChange,
  enterKeyHint = "next",
}: LocationAutocompleteProps) {
  const inputId = useId();
  const listboxId = useId();
  const hintId = useId();

  const [suggestions, setSuggestions] = useState<LocationPoint[]>([]);
  const [isOpen, setIsOpen] = useState(false);
  const [isFetching, setIsFetching] = useState(false);
  const [activeIndex, setActiveIndex] = useState(-1);

  const containerRef = useRef<HTMLDivElement | null>(null);
  const debounceRef = useRef<number | null>(null);
  const abortRef = useRef<AbortController | null>(null);

  useEffect(() => {
    const handleOutside = (e: MouseEvent) => {
      if (containerRef.current && !containerRef.current.contains(e.target as Node)) {
        setIsOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutside);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      if (debounceRef.current) window.clearTimeout(debounceRef.current);
      abortRef.current?.abort();
    };
  }, []);

  const triggerSearch = (query: string) => {
    if (debounceRef.current) window.clearTimeout(debounceRef.current);
    abortRef.current?.abort();

    const trimmed = query.trim();
    if (trimmed.length < 2) {
      setSuggestions([]);
      setIsOpen(false);
      setIsFetching(false);
      return;
    }

    debounceRef.current = window.setTimeout(async () => {
      const controller = new AbortController();
      abortRef.current = controller;
      setIsFetching(true);
      try {
        const results = await geocodeLocation(trimmed, controller.signal);
        setSuggestions(results);
        setActiveIndex(results.length > 0 ? 0 : -1);
        setIsOpen(results.length > 0);
      } catch (err) {
        if ((err as Error).name !== "AbortError") {
          setSuggestions([]);
          setIsOpen(false);
        }
      } finally {
        setIsFetching(false);
      }
    }, 300);
  };

  const selectSuggestion = (item: LocationPoint) => {
    onChange(item.short_name || item.label, item);
    setSuggestions([]);
    setIsOpen(false);
    setActiveIndex(-1);
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.nativeEvent.isComposing || !isOpen || suggestions.length === 0) return;

    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActiveIndex((prev) => (prev + 1) % suggestions.length);
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActiveIndex((prev) => (prev <= 0 ? suggestions.length - 1 : prev - 1));
    } else if (e.key === "Enter" && activeIndex >= 0) {
      e.preventDefault();
      selectSuggestion(suggestions[activeIndex]);
    } else if (e.key === "Escape") {
      setIsOpen(false);
    }
  };

  return (
    <div ref={containerRef} className="relative flex flex-col gap-1">
      <div className="flex items-center justify-between">
        <label
          htmlFor={inputId}
          className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300"
        >
          <MapPin className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
          {label}
        </label>
        {selectedPoint ? (
          <span
            id={hintId}
            className="font-mono text-[11px] text-emerald-400/90"
          >
            {selectedPoint.lat.toFixed(2)}°, {selectedPoint.lon.toFixed(2)}°
          </span>
        ) : (
          <span id={hintId} className="text-[11px] text-slate-400">
            City, state or address
          </span>
        )}
      </div>

      <div className="relative">
        <input
          id={inputId}
          name={label.toLowerCase()}
          type="text"
          role="combobox"
          aria-autocomplete="list"
          aria-expanded={isOpen}
          aria-controls={listboxId}
          aria-activedescendant={
            isOpen && activeIndex >= 0 ? `${listboxId}-opt-${activeIndex}` : undefined
          }
          aria-describedby={hintId}
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="none"
          spellCheck={false}
          enterKeyHint={enterKeyHint}
          required
          value={value}
          placeholder={placeholder}
          onChange={(e) => {
            const next = e.target.value;
            onChange(next, null);
            triggerSearch(next);
          }}
          onFocus={() => {
            if (suggestions.length > 0 && !selectedPoint) {
              setIsOpen(true);
            }
          }}
          onKeyDown={handleKeyDown}
          className="w-full rounded-lg border border-slate-700 bg-slate-900/90 px-3 py-2 pr-8 text-sm text-slate-100 placeholder:text-slate-500 transition focus:border-emerald-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500/40"
        />
        {isFetching && (
          <Loader2
            className="pointer-events-none absolute right-2.5 top-2.5 h-4 w-4 animate-spin text-slate-400"
            aria-hidden="true"
          />
        )}
      </div>

      {isOpen && suggestions.length > 0 && (
        <ul
          id={listboxId}
          role="listbox"
          aria-label={`${label} suggestions`}
          className="absolute left-0 right-0 top-full z-40 mt-1 max-h-56 overflow-y-auto rounded-lg border border-slate-700 bg-slate-900/95 p-1 shadow-2xl backdrop-blur-md"
        >
          {suggestions.map((item, idx) => {
            const isActive = idx === activeIndex;
            return (
              <li
                key={`${item.lat}-${item.lon}-${idx}`}
                id={`${listboxId}-opt-${idx}`}
                role="option"
                aria-selected={isActive}
                onMouseDown={(e) => {
                  e.preventDefault();
                  selectSuggestion(item);
                }}
                onMouseEnter={() => setActiveIndex(idx)}
                className={`cursor-pointer rounded-md px-2.5 py-2 text-xs transition ${
                  isActive
                    ? "bg-emerald-500/20 text-emerald-200"
                    : "text-slate-200 hover:bg-slate-800"
                }`}
              >
                <div className="font-medium leading-snug">{item.short_name || item.label}</div>
                <div className="mt-0.5 flex items-center justify-between text-[11px] text-slate-400">
                  <span className="truncate pr-2">{item.label}</span>
                  <span className="shrink-0 font-mono text-[10px] text-slate-500">
                    {item.provider}
                  </span>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

export interface TripControlPanelProps {
  originText: string;
  originPoint: LocationPoint | null;
  destinationText: string;
  destinationPoint: LocationPoint | null;
  departureLocal: string;
  loadWeightLbs: string;
  sampleInterval: SampleIntervalMiles;
  isLoading: boolean;
  errorMessage: string | null;
  onOriginChange: (text: string, point: LocationPoint | null) => void;
  onDestinationChange: (text: string, point: LocationPoint | null) => void;
  onSwapLocations: () => void;
  onDepartureChange: (val: string) => void;
  onLoadWeightChange: (val: string) => void;
  onQuickWeightSelect: (weightLbs: number) => void;
  onIntervalChange: (interval: SampleIntervalMiles) => void;
  onSelectDemo: (scenario: DemoScenario) => void;
  onSubmit: (e: React.FormEvent) => void;
}

const LOAD_PRESETS = [
  { label: "20k lb", tier: "Light", weight: 20000 },
  { label: "35k lb", tier: "Medium", weight: 35000 },
  { label: "44k lb", tier: "Heavy", weight: 44000 },
] as const;

const INTERVAL_OPTIONS: SampleIntervalMiles[] = [10, 25, 50];

export function TripControlPanel({
  originText,
  originPoint,
  destinationText,
  destinationPoint,
  departureLocal,
  loadWeightLbs,
  sampleInterval,
  isLoading,
  errorMessage,
  onOriginChange,
  onDestinationChange,
  onSwapLocations,
  onDepartureChange,
  onLoadWeightChange,
  onQuickWeightSelect,
  onIntervalChange,
  onSelectDemo,
  onSubmit,
}: TripControlPanelProps) {
  const numericWeight = Number(loadWeightLbs) || 0;

  let loadRuleHint = "Standard thresholds active (<30,000 lb)";
  let loadRuleBadgeStyle = "border-slate-700 bg-slate-800/70 text-slate-300";
  if (numericWeight > 40000) {
    loadRuleHint = "Heavy override active: 35+ mph wind → Severe; 45+ mph → No Travel";
    loadRuleBadgeStyle = "border-red-500/40 bg-red-500/10 text-red-200";
  } else if (numericWeight > 30000) {
    loadRuleHint = "Medium override active: 45+ mph wind → No Travel";
    loadRuleBadgeStyle = "border-amber-500/40 bg-amber-500/10 text-amber-200";
  }

  return (
    <section aria-labelledby="trip-planner-heading" className="space-y-4">
      {/* Demo Scenarios Bar */}
      <div className="rounded-xl border border-slate-800 bg-slate-900/70 p-3">
        <div className="mb-2 flex items-center justify-between">
          <span className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-emerald-400">
            <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
            Quick Demo Corridors
          </span>
          <span className="text-[11px] text-slate-400">One-click load &amp; analyze</span>
        </div>
        <div className="grid grid-cols-1 gap-2 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
          {DEMO_SCENARIOS.map((scenario) => (
            <button
              key={scenario.id}
              type="button"
              onClick={() => onSelectDemo(scenario)}
              className="group rounded-lg border border-slate-700/80 bg-slate-950/70 px-2.5 py-2 text-left transition hover:border-emerald-500/60 hover:bg-slate-800/80 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-400"
            >
              <div className="text-xs font-semibold text-slate-100 group-hover:text-emerald-300">
                {scenario.label}
              </div>
              <div className="mt-0.5 text-[11px] text-slate-400">
                {scenario.description}
              </div>
            </button>
          ))}
        </div>
      </div>

      {/* Main Trip Parameters Form */}
      <form
        aria-labelledby="trip-planner-heading"
        onSubmit={onSubmit}
        className="space-y-3.5 rounded-xl border border-slate-800 bg-slate-900/60 p-3.5"
      >
        <h2 id="trip-planner-heading" className="visually-hidden">
          Truck Route &amp; Weather Analysis Controls
        </h2>

        {/* Origin / Swap / Destination */}
        <div className="relative space-y-2.5">
          <LocationAutocomplete
            label="Origin"
            placeholder="e.g. Denver, CO"
            value={originText}
            selectedPoint={originPoint}
            onChange={onOriginChange}
            enterKeyHint="next"
          />

          <div className="flex justify-end">
            <button
              type="button"
              onClick={onSwapLocations}
              aria-label="Swap origin and destination"
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-900 px-2.5 py-1 text-[11px] font-medium text-slate-300 transition hover:border-slate-500 hover:bg-slate-800 hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-400"
            >
              <ArrowUpDown className="h-3 w-3" aria-hidden="true" />
              Swap
            </button>
          </div>

          <LocationAutocomplete
            label="Destination"
            placeholder="e.g. Cheyenne, WY"
            value={destinationText}
            selectedPoint={destinationPoint}
            onChange={onDestinationChange}
            enterKeyHint="done"
          />
        </div>

        {/* Departure Date/Time */}
        <div className="flex flex-col gap-1">
          <label
            htmlFor="departure-time-input"
            className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300"
          >
            <CalendarClock className="h-3.5 w-3.5 text-sky-400" aria-hidden="true" />
            Departure Time
          </label>
          <input
            id="departure-time-input"
            name="departureTime"
            type="datetime-local"
            required
            value={departureLocal}
            onChange={(e) => onDepartureChange(e.target.value)}
            className="w-full rounded-lg border border-slate-700 bg-slate-900/90 px-3 py-2 text-sm text-slate-100 transition focus:border-emerald-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500/40"
          />
        </div>

        {/* Load Weight & Presets */}
        <div className="space-y-2">
          <div className="flex items-center justify-between">
            <label
              htmlFor="load-weight-input"
              className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300"
            >
              <Scale className="h-3.5 w-3.5 text-amber-400" aria-hidden="true" />
              Load Weight (lbs)
            </label>
            <span className="font-mono text-xs text-slate-400">
              {numericWeight > 0 ? `${numericWeight.toLocaleString()} lb` : "Enter > 0"}
            </span>
          </div>

          <input
            id="load-weight-input"
            name="loadWeightLbs"
            type="number"
            min={1}
            step={500}
            inputMode="numeric"
            required
            value={loadWeightLbs}
            onChange={(e) => onLoadWeightChange(e.target.value)}
            aria-describedby="load-rule-hint"
            className="w-full rounded-lg border border-slate-700 bg-slate-900/90 px-3 py-2 text-sm text-slate-100 transition focus:border-emerald-500 focus:outline-none focus-visible:ring-2 focus-visible:ring-emerald-500/40"
          />

          <div className="grid grid-cols-3 gap-1.5">
            {LOAD_PRESETS.map((preset) => {
              const active = numericWeight === preset.weight;
              return (
                <button
                  key={preset.weight}
                  type="button"
                  onClick={() => onQuickWeightSelect(preset.weight)}
                  aria-pressed={active}
                  className={`rounded-lg border px-2 py-1.5 text-center text-xs transition focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-400 ${
                    active
                      ? "border-emerald-500 bg-emerald-500/15 font-semibold text-emerald-200"
                      : "border-slate-700 bg-slate-950/60 text-slate-300 hover:border-slate-500 hover:text-white"
                  }`}
                >
                  <div>{preset.label}</div>
                  <div className="text-[10px] text-slate-400">{preset.tier}</div>
                </button>
              );
            })}
          </div>

          <p
            id="load-rule-hint"
            className={`rounded-md border px-2.5 py-1.5 text-[11px] leading-snug ${loadRuleBadgeStyle}`}
          >
            {loadRuleHint}
          </p>
        </div>

        {/* Checkpoint Sampling Interval */}
        <fieldset className="space-y-1.5">
          <legend className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-300">
            <Compass className="h-3.5 w-3.5 text-indigo-400" aria-hidden="true" />
            Checkpoint Interval
          </legend>
          <div className="grid grid-cols-3 gap-1.5 rounded-lg border border-slate-800 bg-slate-950/70 p-1">
            {INTERVAL_OPTIONS.map((opt) => {
              const checked = sampleInterval === opt;
              const radioId = `interval-${opt}`;
              return (
                <label
                  key={opt}
                  htmlFor={radioId}
                  className={`flex cursor-pointer items-center justify-center rounded-md py-1.5 text-xs font-medium transition has-[:focus-visible]:outline has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-emerald-400 ${
                    checked
                      ? "bg-emerald-500 text-slate-950 font-semibold shadow-sm"
                      : "text-slate-300 hover:bg-slate-800 hover:text-white"
                  }`}
                >
                  <input
                    id={radioId}
                    type="radio"
                    name="sampleInterval"
                    value={opt}
                    checked={checked}
                    onChange={() => onIntervalChange(opt)}
                    className="visually-hidden"
                  />
                  <span>{opt} mi</span>
                </label>
              );
            })}
          </div>
        </fieldset>

        {errorMessage && (
          <div
            role="alert"
            className="rounded-lg border border-red-500/40 bg-red-950/60 px-3 py-2 text-xs text-red-200"
          >
            {errorMessage}
          </div>
        )}

        <button
          type="submit"
          disabled={isLoading}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-emerald-500 px-4 py-2.5 text-sm font-semibold text-slate-950 shadow-lg shadow-emerald-950/50 transition hover:bg-emerald-400 disabled:cursor-not-allowed disabled:opacity-60 focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-300"
        >
          {isLoading ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              Analyzing 3 Routes &amp; 48h Weather...
            </>
          ) : (
            "Analyze Weather Routes"
          )}
        </button>
      </form>
    </section>
  );
}
