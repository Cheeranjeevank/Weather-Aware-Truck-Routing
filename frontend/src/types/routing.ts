export type RiskLevelNum = 1 | 2 | 3 | 4 | 5;

export type SampleIntervalMiles = 10 | 25 | 50;

export interface LocationPoint {
  label: string;
  short_name?: string;
  lat: number;
  lon: number;
  provider?: string;
}

export interface Checkpoint {
  index: number;
  lat: number;
  lon: number;
  mile_marker: number;
  segment_miles: number;
  eta_iso: string;
  forecast_hour_iso: string;
  wind_mph: number;
  rain_in_hr: number;
  snow_in_hr: number;
  risk_level: RiskLevelNum;
  risk_label: string;
  wind_risk: RiskLevelNum;
  rain_risk: RiskLevelNum;
  snow_risk: RiskLevelNum;
  load_override_applied: boolean;
  triggered_by: string[];
}

export interface RouteGeometry {
  type: "LineString";
  coordinates: [number, number][];
}

export interface AnalyzedRoute {
  route_id: string;
  name: string;
  corridor_summary: string;
  rank: number;
  is_recommended: boolean;
  recommendation_reason: string;
  total_miles: number;
  duration_minutes: number;
  departure_iso: string;
  arrival_iso: string;
  no_travel_miles: number;
  severe_miles: number;
  high_miles: number;
  moderate_miles: number;
  low_miles: number;
  avg_risk_score: number;
  max_risk_level: RiskLevelNum;
  max_risk_label: string;
  load_override_triggered: boolean;
  load_override_miles: number;
  source: string;
  geometry: RouteGeometry;
  checkpoints: Checkpoint[];
}

export interface HeatmapPointProperties {
  id: number;
  max_wind_mph: number;
  max_rain_in: number;
  max_snow_in: number;
  max_risk: RiskLevelNum;
  [hourKey: `h${number}`]: RiskLevelNum;
}

export interface HeatmapFeature {
  type: "Feature";
  geometry: {
    type: "Point";
    coordinates: [number, number];
  };
  properties: HeatmapPointProperties;
}

export interface HeatmapFeatureCollection {
  type: "FeatureCollection";
  metadata: {
    point_count: number;
    forecast_hours: number;
    base_hour_iso: string;
    end_hour_iso: string;
  };
  features: HeatmapFeature[];
}

export interface AnalyzeRoutesRequest {
  origin: string | LocationPoint;
  destination: string | LocationPoint;
  departure_time: string;
  load_weight_lbs: number;
  sample_interval_miles: SampleIntervalMiles;
}

export interface AnalyzeRoutesResponse {
  origin: LocationPoint;
  destination: LocationPoint;
  departure_time: string;
  load_weight_lbs: number;
  sample_interval_miles: SampleIntervalMiles;
  routes: AnalyzedRoute[];
  heatmap: HeatmapFeatureCollection;
}

export const RISK_COLORS: Record<RiskLevelNum, string> = {
  1: "#22C55E",
  2: "#EAB308",
  3: "#F97316",
  4: "#EF4444",
  5: "#991B1B",
};

export const RISK_LABELS: Record<RiskLevelNum, string> = {
  1: "Low",
  2: "Moderate",
  3: "High",
  4: "Severe",
  5: "No Travel",
};

export interface DemoScenario {
  id: string;
  label: string;
  description: string;
  origin: LocationPoint;
  destination: LocationPoint;
}

export const DEMO_SCENARIOS: DemoScenario[] = [
  {
    id: "denver-cheyenne",
    label: "Denver, CO → Cheyenne, WY",
    description: "I-25 Front Range Wind Corridor",
    origin: {
      label: "Denver, Colorado, United States",
      short_name: "Denver, CO",
      lat: 39.739236,
      lon: -104.984862,
      provider: "preset",
    },
    destination: {
      label: "Cheyenne, Wyoming, United States",
      short_name: "Cheyenne, WY",
      lat: 41.139981,
      lon: -104.820246,
      provider: "preset",
    },
  },
  {
    id: "chicago-minneapolis",
    label: "Chicago, IL → Minneapolis, MN",
    description: "I-90 / I-94 Upper Midwest Corridor",
    origin: {
      label: "Chicago, Illinois, United States",
      short_name: "Chicago, IL",
      lat: 41.878114,
      lon: -87.629798,
      provider: "preset",
    },
    destination: {
      label: "Minneapolis, Minnesota, United States",
      short_name: "Minneapolis, MN",
      lat: 44.977753,
      lon: -93.265011,
      provider: "preset",
    },
  },
];
