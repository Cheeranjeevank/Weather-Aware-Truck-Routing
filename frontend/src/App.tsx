import { useEffect, useRef, useState } from "react";
import { Truck } from "lucide-react";
import { analyzeWeatherRoutes } from "./api/routingApi";
import { ForecastSlider } from "./components/ForecastSlider";
import { RouteMap } from "./components/RouteMap";
import { RouteSummaryCards } from "./components/RouteSummaryCards";
import { TripControlPanel } from "./components/TripControlPanel";
import type {
  AnalyzeRoutesResponse,
  DemoScenario,
  LocationPoint,
  SampleIntervalMiles,
} from "./types/routing";

function getDefaultDepartureLocal(): string {
  const now = new Date();
  now.setMinutes(0, 0, 0);
  now.setHours(now.getHours() + 1);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}T${pad(now.getHours())}:${pad(now.getMinutes())}`;
}

function localDatetimeToUtcIso(localStr: string): string {
  const parsed = new Date(localStr);
  if (Number.isNaN(parsed.getTime())) {
    return new Date().toISOString();
  }
  return parsed.toISOString();
}

export function App() {
  const [originText, setOriginText] = useState("Denver, CO");
  const [originPoint, setOriginPoint] = useState<LocationPoint | null>(null);
  const [destinationText, setDestinationText] = useState("Cheyenne, WY");
  const [destinationPoint, setDestinationPoint] = useState<LocationPoint | null>(null);
  const [departureLocal, setDepartureLocal] = useState<string>(getDefaultDepartureLocal);
  const [loadWeightLbs, setLoadWeightLbs] = useState<string>("25000");
  const [sampleInterval, setSampleInterval] = useState<SampleIntervalMiles>(25);

  const [analysis, setAnalysis] = useState<AnalyzeRoutesResponse | null>(null);
  const [selectedRouteId, setSelectedRouteId] = useState<string | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const [hourOffset, setHourOffset] = useState(0);
  const [isPlaying, setIsPlaying] = useState(false);
  const [showHeatmap, setShowHeatmap] = useState(true);

  const abortRef = useRef<AbortController | null>(null);

  const runAnalysis = async (params: {
    origin: string | LocationPoint;
    destination: string | LocationPoint;
    departureLocalStr: string;
    weightLbs: number;
    intervalMiles: SampleIntervalMiles;
  }) => {
    if (params.weightLbs <= 0 || Number.isNaN(params.weightLbs)) {
      setErrorMessage("Load weight must be greater than 0 lbs.");
      return;
    }
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;

    setIsLoading(true);
    setErrorMessage(null);
    setIsPlaying(false);

    try {
      const result = await analyzeWeatherRoutes(
        {
          origin: params.origin,
          destination: params.destination,
          departure_time: localDatetimeToUtcIso(params.departureLocalStr),
          load_weight_lbs: params.weightLbs,
          sample_interval_miles: params.intervalMiles,
        },
        controller.signal,
      );
      if (abortRef.current !== controller) return;
      setAnalysis(result);
      setOriginPoint(result.origin);
      setDestinationPoint(result.destination);
      setSelectedRouteId(result.routes[0]?.route_id ?? null);
      setHourOffset(0);
    } catch (err) {
      if ((err as Error).name !== "AbortError" && abortRef.current === controller) {
        setErrorMessage((err as Error).message || "Failed to analyze routes.");
      }
    } finally {
      if (abortRef.current === controller) {
        setIsLoading(false);
      }
    }
  };

  // Playback timer for 0-48h forecast scrubber
  useEffect(() => {
    if (!isPlaying) return;
    const timerId = window.setInterval(() => {
      setHourOffset((prev) => (prev >= 48 ? 0 : prev + 1));
    }, 320);
    return () => window.clearInterval(timerId);
  }, [isPlaying]);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const originInput = originPoint ?? originText.trim();
    const destInput = destinationPoint ?? destinationText.trim();
    if (!originInput || !destInput) {
      setErrorMessage("Please enter both an origin and destination.");
      return;
    }
    void runAnalysis({
      origin: originInput,
      destination: destInput,
      departureLocalStr: departureLocal,
      weightLbs: Number(loadWeightLbs),
      intervalMiles: sampleInterval,
    });
  };

  const handleSwapLocations = () => {
    setOriginText(destinationText);
    setOriginPoint(destinationPoint);
    setDestinationText(originText);
    setDestinationPoint(originPoint);
  };

  const handleSelectDemo = (scenario: DemoScenario) => {
    setOriginText(scenario.origin.short_name || scenario.origin.label);
    setOriginPoint(scenario.origin);
    setDestinationText(scenario.destination.short_name || scenario.destination.label);
    setDestinationPoint(scenario.destination);

    void runAnalysis({
      origin: scenario.origin,
      destination: scenario.destination,
      departureLocalStr: departureLocal,
      weightLbs: Number(loadWeightLbs) || 25000,
      intervalMiles: sampleInterval,
    });
  };

  const handleQuickWeightSelect = (weightLbs: number) => {
    setLoadWeightLbs(String(weightLbs));
    if (analysis) {
      void runAnalysis({
        origin: originPoint ?? originText.trim(),
        destination: destinationPoint ?? destinationText.trim(),
        departureLocalStr: departureLocal,
        weightLbs,
        intervalMiles: sampleInterval,
      });
    }
  };

  const handleIntervalChange = (nextInterval: SampleIntervalMiles) => {
    setSampleInterval(nextInterval);
    if (analysis) {
      void runAnalysis({
        origin: originPoint ?? originText.trim(),
        destination: destinationPoint ?? destinationText.trim(),
        departureLocalStr: departureLocal,
        weightLbs: Number(loadWeightLbs) || 25000,
        intervalMiles: nextInterval,
      });
    }
  };

  return (
    <div className="flex min-h-screen flex-col bg-slate-950 text-slate-100 lg:h-screen lg:flex-row lg:overflow-hidden">
      {/* Left Sidebar Control & Ranking Panel */}
      <aside
        aria-label="Dispatch route planning and weather summary"
        className="custom-scroll flex w-full shrink-0 flex-col border-b border-slate-800 bg-slate-950 lg:h-full lg:w-[420px] lg:border-b-0 lg:border-r xl:w-[450px]"
      >
        <header className="flex items-center justify-between border-b border-slate-800/90 px-4 py-3.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-emerald-500/15 ring-1 ring-emerald-500/40">
              <Truck className="h-5 w-5 text-emerald-400" aria-hidden="true" />
            </div>
            <div>
              <h1 className="text-base font-bold tracking-tight text-white">
                Spotter Truck Routing
              </h1>
              <p className="text-[11px] text-slate-400">
                Weather-Aware Dispatch &amp; Load Risk Engine
              </p>
            </div>
          </div>
          <span className="rounded-full border border-emerald-500/30 bg-emerald-500/10 px-2.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-emerald-300">
            Zero-Key Live
          </span>
        </header>

        <div className="custom-scroll flex-1 space-y-4 overflow-y-auto p-4">
          <TripControlPanel
            originText={originText}
            originPoint={originPoint}
            destinationText={destinationText}
            destinationPoint={destinationPoint}
            departureLocal={departureLocal}
            loadWeightLbs={loadWeightLbs}
            sampleInterval={sampleInterval}
            isLoading={isLoading}
            errorMessage={errorMessage}
            onOriginChange={(text, pt) => {
              setOriginText(text);
              setOriginPoint(pt);
            }}
            onDestinationChange={(text, pt) => {
              setDestinationText(text);
              setDestinationPoint(pt);
            }}
            onSwapLocations={handleSwapLocations}
            onDepartureChange={setDepartureLocal}
            onLoadWeightChange={setLoadWeightLbs}
            onQuickWeightSelect={handleQuickWeightSelect}
            onIntervalChange={handleIntervalChange}
            onSelectDemo={handleSelectDemo}
            onSubmit={handleSubmit}
          />

          <RouteSummaryCards
            routes={analysis?.routes ?? []}
            selectedRouteId={selectedRouteId}
            onSelectRoute={setSelectedRouteId}
          />
        </div>
      </aside>

      {/* Main Interactive Map & 0-48h Heatmap Stage */}
      <main className="relative h-[62vh] min-h-[420px] flex-1 bg-slate-900 lg:h-full">
        <RouteMap
          routes={analysis?.routes ?? []}
          selectedRouteId={selectedRouteId}
          origin={analysis?.origin ?? originPoint}
          destination={analysis?.destination ?? destinationPoint}
          heatmap={analysis?.heatmap ?? null}
          hourOffset={hourOffset}
          showHeatmap={showHeatmap}
          onSelectRoute={setSelectedRouteId}
        />

        {/* Floating 0-48h Forecast Scrubber */}
        <div className="pointer-events-none absolute inset-x-3 bottom-3 z-10 mx-auto max-w-3xl sm:inset-x-6 sm:bottom-5">
          <ForecastSlider
            hourOffset={hourOffset}
            isPlaying={isPlaying}
            baseHourIso={analysis?.heatmap?.metadata?.base_hour_iso ?? null}
            showHeatmap={showHeatmap}
            onHourChange={(nextHour) => {
              setIsPlaying(false);
              setHourOffset(nextHour);
            }}
            onTogglePlay={() => setIsPlaying((p) => !p)}
            onToggleHeatmap={() => setShowHeatmap((s) => !s)}
          />
        </div>
      </main>
    </div>
  );
}

export default App;
