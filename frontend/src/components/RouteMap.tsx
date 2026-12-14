import { useEffect, useRef } from "react";
import maplibregl from "maplibre-gl";
import { Maximize2 } from "lucide-react";
import {
  RISK_COLORS,
  type AnalyzedRoute,
  type HeatmapFeatureCollection,
  type LocationPoint,
} from "../types/routing";

const BASEMAP_STYLE = "https://basemaps.cartocdn.com/gl/dark-matter-gl-style/style.json";

interface RouteMapProps {
  routes: AnalyzedRoute[];
  selectedRouteId: string | null;
  origin: LocationPoint | null;
  destination: LocationPoint | null;
  heatmap: HeatmapFeatureCollection | null;
  hourOffset: number;
  showHeatmap: boolean;
  onSelectRoute: (routeId: string) => void;
}

function buildHeatmapWeightExpr(hourOffset: number): maplibregl.ExpressionSpecification {
  return [
    "interpolate",
    ["linear"],
    ["get", `h${hourOffset}`],
    1,
    0.08,
    2,
    0.36,
    3,
    0.64,
    4,
    0.86,
    5,
    1.0,
  ];
}

function escapeHtml(raw: string): string {
  return raw
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;")
    .replace(/'/g, "&#39;");
}

function formatPopupEta(isoStr: string): string {
  const date = new Date(isoStr);
  if (Number.isNaN(date.getTime())) return escapeHtml(isoStr);
  const local = new Intl.DateTimeFormat(undefined, {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
  const utc = date.toISOString().slice(11, 16) + " UTC";
  return `${escapeHtml(local)} <span style="color:#94a3b8;">(${escapeHtml(utc)})</span>`;
}

function buildCheckpointPopupHtml(props: Record<string, unknown>): string {
  const riskLevel = Number(props.risk_level || 1) as 1 | 2 | 3 | 4 | 5;
  const badgeColor = RISK_COLORS[riskLevel] || "#22C55E";
  const riskLabel = escapeHtml(String(props.risk_label || "Low"));
  const routeName = escapeHtml(String(props.route_name || "Route"));
  const mileMarker = Number(props.mile_marker || 0).toFixed(1);
  const etaHtml = formatPopupEta(String(props.eta_iso || ""));
  const wind = Number(props.wind_mph || 0).toFixed(1);
  const rain = Number(props.rain_in_hr || 0).toFixed(2);
  const snow = Number(props.snow_in_hr || 0).toFixed(2);

  let reasons: string[] = [];
  if (typeof props.triggered_by_json === "string") {
    try {
      const parsed = JSON.parse(props.triggered_by_json);
      if (Array.isArray(parsed)) reasons = parsed.map(String);
    } catch {
      reasons = [];
    }
  }
  const reasonItems = reasons.length
    ? reasons.map((r) => `<li style="margin-top:2px;">• ${escapeHtml(r)}</li>`).join("")
    : "<li>• Clear conditions</li>";

  return `
    <div style="font-family: ui-sans-serif, system-ui, sans-serif; font-size: 12px; line-height: 1.45;">
      <div style="display:flex; align-items:center; justify-content:space-between; gap:8px; margin-bottom:6px;">
        <div>
          <div style="font-weight:700; color:#f8fafc; font-size:13px;">${routeName} · Mile ${mileMarker}</div>
          <div style="color:#cbd5e1; font-size:11px; margin-top:1px;">ETA: ${etaHtml}</div>
        </div>
        <span style="display:inline-flex; align-items:center; gap:5px; padding:2px 8px; border-radius:9999px; font-weight:700; font-size:11px; background:rgba(15,23,42,0.9); border:1px solid ${badgeColor}; color:#f8fafc; white-space:nowrap;">
          <span style="width:7px; height:7px; border-radius:9999px; background:${badgeColor}; display:inline-block;"></span>
          ${riskLabel}
        </span>
      </div>
      <div style="display:grid; grid-template-columns:repeat(3,1fr); gap:6px; padding:6px 8px; border-radius:8px; background:rgba(30,41,59,0.75); margin-bottom:6px; text-align:center;">
        <div>
          <div style="color:#94a3b8; font-size:10px; text-transform:uppercase;">Wind</div>
          <div style="font-weight:700; color:#f8fafc;">${wind} mph</div>
        </div>
        <div>
          <div style="color:#94a3b8; font-size:10px; text-transform:uppercase;">Rain</div>
          <div style="font-weight:700; color:#f8fafc;">${rain} in/h</div>
        </div>
        <div>
          <div style="color:#94a3b8; font-size:10px; text-transform:uppercase;">Snow</div>
          <div style="font-weight:700; color:#f8fafc;">${snow} in/h</div>
        </div>
      </div>
      <div style="color:#cbd5e1; font-size:11px;">
        <div style="font-weight:600; color:#94a3b8; text-transform:uppercase; font-size:10px; letter-spacing:0.04em;">Trigger Reason</div>
        <ul style="list-style:none; margin:2px 0 0 0; padding:0;">${reasonItems}</ul>
      </div>
    </div>
  `;
}

function buildRoutesGeoJson(
  routes: AnalyzedRoute[],
  selectedRouteId: string | null,
): GeoJSON.FeatureCollection {
  return {
    type: "FeatureCollection",
    features: routes.map((route) => ({
      type: "Feature",
      properties: {
        route_id: route.route_id,
        name: route.name,
        selected: route.route_id === selectedRouteId,
        is_recommended: route.is_recommended,
      },
      geometry: route.geometry,
    })),
  };
}

function buildCheckpointsGeoJson(
  routes: AnalyzedRoute[],
  selectedRouteId: string | null,
): GeoJSON.FeatureCollection {
  const features: GeoJSON.Feature[] = [];
  for (const route of routes) {
    const isSelected = route.route_id === selectedRouteId;
    for (const cp of route.checkpoints) {
      features.push({
        type: "Feature",
        properties: {
          route_id: route.route_id,
          route_name: route.name,
          selected: isSelected,
          mile_marker: cp.mile_marker,
          eta_iso: cp.eta_iso,
          wind_mph: cp.wind_mph,
          rain_in_hr: cp.rain_in_hr,
          snow_in_hr: cp.snow_in_hr,
          risk_level: cp.risk_level,
          risk_label: cp.risk_label,
          triggered_by_json: JSON.stringify(cp.triggered_by),
        },
        geometry: {
          type: "Point",
          coordinates: [cp.lon, cp.lat],
        },
      });
    }
  }
  return { type: "FeatureCollection", features };
}

function buildEndpointsGeoJson(
  origin: LocationPoint | null,
  destination: LocationPoint | null,
): GeoJSON.FeatureCollection {
  const features: GeoJSON.Feature[] = [];
  if (origin) {
    features.push({
      type: "Feature",
      properties: { kind: "A", label: origin.short_name || origin.label },
      geometry: { type: "Point", coordinates: [origin.lon, origin.lat] },
    });
  }
  if (destination) {
    features.push({
      type: "Feature",
      properties: { kind: "B", label: destination.short_name || destination.label },
      geometry: { type: "Point", coordinates: [destination.lon, destination.lat] },
    });
  }
  return { type: "FeatureCollection", features };
}

export function RouteMap({
  routes,
  selectedRouteId,
  origin,
  destination,
  heatmap,
  hourOffset,
  showHeatmap,
  onSelectRoute,
}: RouteMapProps) {
  const containerRef = useRef<HTMLDivElement | null>(null);
  const mapRef = useRef<maplibregl.Map | null>(null);
  const isLoadedRef = useRef(false);
  const hoverPopupRef = useRef<maplibregl.Popup | null>(null);
  const pinnedPopupRef = useRef<maplibregl.Popup | null>(null);

  const onSelectRouteRef = useRef(onSelectRoute);
  onSelectRouteRef.current = onSelectRoute;

  const latestPropsRef = useRef({
    routes,
    selectedRouteId,
    origin,
    destination,
    heatmap,
    hourOffset,
    showHeatmap,
  });
  latestPropsRef.current = {
    routes,
    selectedRouteId,
    origin,
    destination,
    heatmap,
    hourOffset,
    showHeatmap,
  };

  const fitMapToRoutes = (targetRoutes: AnalyzedRoute[]) => {
    const map = mapRef.current;
    if (!map || !isLoadedRef.current || targetRoutes.length === 0) return;

    const bounds = new maplibregl.LngLatBounds();
    let hasPoint = false;
    for (const r of targetRoutes) {
      for (const coord of r.geometry.coordinates) {
        bounds.extend(coord);
        hasPoint = true;
      }
    }
    if (hasPoint) {
      map.fitBounds(bounds, {
        padding: { top: 55, right: 55, bottom: 170, left: 55 },
        duration: 650,
        maxZoom: 11,
      });
    }
  };

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const map = new maplibregl.Map({
      container,
      style: BASEMAP_STYLE,
      center: [-98.5, 39.8],
      zoom: 4,
      attributionControl: false,
    });
    mapRef.current = map;

    map.addControl(new maplibregl.NavigationControl({ showCompass: true }), "top-right");
    map.addControl(new maplibregl.AttributionControl({ compact: true }), "top-left");

    map.on("load", () => {
      isLoadedRef.current = true;
      const snap = latestPropsRef.current;

      map.addSource("corridor-heatmap-source", {
        type: "geojson",
        data: (snap.heatmap as unknown as GeoJSON.GeoJSON) || {
          type: "FeatureCollection",
          features: [],
        },
      });

      map.addLayer({
        id: "weather-heatmap",
        type: "heatmap",
        source: "corridor-heatmap-source",
        layout: {
          visibility: snap.showHeatmap ? "visible" : "none",
        },
        paint: {
          "heatmap-weight": buildHeatmapWeightExpr(snap.hourOffset),
          "heatmap-intensity": [
            "interpolate",
            ["linear"],
            ["zoom"],
            4,
            1.05,
            8,
            1.45,
            11,
            1.8,
          ],
          "heatmap-radius": [
            "interpolate",
            ["linear"],
            ["zoom"],
            4,
            24,
            7,
            40,
            10,
            60,
          ],
          "heatmap-color": [
            "interpolate",
            ["linear"],
            ["heatmap-density"],
            0,
            "rgba(0, 0, 0, 0)",
            0.12,
            "rgba(34, 197, 94, 0.34)",
            0.35,
            "rgba(234, 179, 8, 0.58)",
            0.58,
            "rgba(249, 115, 22, 0.74)",
            0.80,
            "rgba(239, 68, 68, 0.86)",
            1.0,
            "rgba(153, 27, 27, 0.94)",
          ],
          "heatmap-opacity": 0.78,
        },
      });

      map.addSource("routes-source", {
        type: "geojson",
        data: buildRoutesGeoJson(snap.routes, snap.selectedRouteId),
      });

      map.addLayer({
        id: "routes-alt-layer",
        type: "line",
        source: "routes-source",
        filter: ["!=", ["get", "selected"], true],
        layout: {
          "line-join": "round",
          "line-cap": "round",
        },
        paint: {
          "line-color": "#94a3b8",
          "line-width": 4,
          "line-opacity": 0.65,
          "line-dasharray": [2.2, 1.8],
        },
      });

      map.addLayer({
        id: "routes-selected-casing",
        type: "line",
        source: "routes-source",
        filter: ["==", ["get", "selected"], true],
        layout: {
          "line-join": "round",
          "line-cap": "round",
        },
        paint: {
          "line-color": "#020617",
          "line-width": 9,
          "line-opacity": 0.85,
        },
      });

      map.addLayer({
        id: "routes-selected-layer",
        type: "line",
        source: "routes-source",
        filter: ["==", ["get", "selected"], true],
        layout: {
          "line-join": "round",
          "line-cap": "round",
        },
        paint: {
          "line-color": [
            "case",
            ["==", ["get", "is_recommended"], true],
            "#10B981",
            "#38BDF8",
          ],
          "line-width": 5.5,
          "line-opacity": 0.96,
        },
      });

      map.addSource("checkpoints-source", {
        type: "geojson",
        data: buildCheckpointsGeoJson(snap.routes, snap.selectedRouteId),
      });

      const riskColorExpr: maplibregl.ExpressionSpecification = [
        "match",
        ["get", "risk_level"],
        1,
        RISK_COLORS[1],
        2,
        RISK_COLORS[2],
        3,
        RISK_COLORS[3],
        4,
        RISK_COLORS[4],
        5,
        RISK_COLORS[5],
        RISK_COLORS[1],
      ];

      map.addLayer({
        id: "checkpoints-alt-layer",
        type: "circle",
        source: "checkpoints-source",
        filter: ["!=", ["get", "selected"], true],
        paint: {
          "circle-radius": 4.5,
          "circle-color": riskColorExpr,
          "circle-opacity": 0.6,
          "circle-stroke-width": 1.2,
          "circle-stroke-color": "#020617",
        },
      });

      map.addLayer({
        id: "checkpoints-selected-layer",
        type: "circle",
        source: "checkpoints-source",
        filter: ["==", ["get", "selected"], true],
        paint: {
          "circle-radius": 7,
          "circle-color": riskColorExpr,
          "circle-opacity": 1.0,
          "circle-stroke-width": 2,
          "circle-stroke-color": "#020617",
        },
      });

      map.addSource("endpoints-source", {
        type: "geojson",
        data: buildEndpointsGeoJson(snap.origin, snap.destination),
      });

      map.addLayer({
        id: "endpoints-circle-layer",
        type: "circle",
        source: "endpoints-source",
        paint: {
          "circle-radius": 10,
          "circle-color": [
            "case",
            ["==", ["get", "kind"], "A"],
            "#10B981",
            "#38BDF8",
          ],
          "circle-stroke-width": 2.5,
          "circle-stroke-color": "#020617",
        },
      });

      map.addLayer({
        id: "endpoints-label-layer",
        type: "symbol",
        source: "endpoints-source",
        layout: {
          "text-field": ["get", "kind"],
          "text-size": 11,
          "text-font": ["Open Sans Bold", "Arial Unicode MS Bold"],
          "text-allow-overlap": true,
        },
        paint: {
          "text-color": "#020617",
        },
      });

      // Clicking any route line selects that route
      for (const layerId of ["routes-alt-layer", "routes-selected-layer"]) {
        map.on("click", layerId, (e) => {
          const feature = e.features?.[0];
          const routeId = feature?.properties?.route_id;
          if (typeof routeId === "string") {
            onSelectRouteRef.current(routeId);
          }
        });
        map.on("mouseenter", layerId, () => {
          map.getCanvas().style.cursor = "pointer";
        });
        map.on("mouseleave", layerId, () => {
          map.getCanvas().style.cursor = "";
        });
      }

      // Hover & click popups on checkpoints
      for (const layerId of ["checkpoints-selected-layer", "checkpoints-alt-layer"]) {
        map.on("mouseenter", layerId, (e) => {
          map.getCanvas().style.cursor = "pointer";
          const feature = e.features?.[0];
          if (!feature || feature.geometry.type !== "Point") return;
          const coords = feature.geometry.coordinates as [number, number];
          const html = buildCheckpointPopupHtml(feature.properties || {});
          hoverPopupRef.current?.remove();
          hoverPopupRef.current = new maplibregl.Popup({
            closeButton: false,
            closeOnClick: false,
            offset: 12,
            className: "spotter-popup",
          })
            .setLngLat(coords)
            .setHTML(html)
            .addTo(map);
        });

        map.on("mouseleave", layerId, () => {
          map.getCanvas().style.cursor = "";
          hoverPopupRef.current?.remove();
          hoverPopupRef.current = null;
        });

        map.on("click", layerId, (e) => {
          const feature = e.features?.[0];
          if (!feature || feature.geometry.type !== "Point") return;
          const coords = feature.geometry.coordinates as [number, number];
          const props = feature.properties || {};
          if (typeof props.route_id === "string") {
            onSelectRouteRef.current(props.route_id);
          }
          hoverPopupRef.current?.remove();
          pinnedPopupRef.current?.remove();
          pinnedPopupRef.current = new maplibregl.Popup({
            closeButton: true,
            closeOnClick: true,
            offset: 12,
            className: "spotter-popup",
          })
            .setLngLat(coords)
            .setHTML(buildCheckpointPopupHtml(props))
            .addTo(map);
        });
      }

      if (snap.routes.length > 0) {
        fitMapToRoutes(snap.routes);
      }
    });

    return () => {
      hoverPopupRef.current?.remove();
      pinnedPopupRef.current?.remove();
      isLoadedRef.current = false;
      map.remove();
      mapRef.current = null;
    };
  }, []);

  // Mount / update heatmap GeoJSON source ONLY when analysis response changes
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !isLoadedRef.current) return;
    const source = map.getSource("corridor-heatmap-source") as maplibregl.GeoJSONSource | undefined;
    if (source) {
      source.setData(
        (heatmap as unknown as GeoJSON.GeoJSON) || {
          type: "FeatureCollection",
          features: [],
        },
      );
    }
  }, [heatmap]);

  // Update routes, checkpoints, endpoints when routes or selection change
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !isLoadedRef.current) return;

    const routesSource = map.getSource("routes-source") as maplibregl.GeoJSONSource | undefined;
    if (routesSource) {
      routesSource.setData(buildRoutesGeoJson(routes, selectedRouteId));
    }

    const cpSource = map.getSource("checkpoints-source") as maplibregl.GeoJSONSource | undefined;
    if (cpSource) {
      cpSource.setData(buildCheckpointsGeoJson(routes, selectedRouteId));
    }

    const epSource = map.getSource("endpoints-source") as maplibregl.GeoJSONSource | undefined;
    if (epSource) {
      epSource.setData(buildEndpointsGeoJson(origin, destination));
    }
  }, [routes, selectedRouteId, origin, destination]);

  const prevRoutesRef = useRef<AnalyzedRoute[]>(routes);

  // Fit bounds to all 3 routes when a new route set arrives; focus single route when selection changes
  useEffect(() => {
    if (routes.length === 0) {
      prevRoutesRef.current = routes;
      return;
    }
    if (prevRoutesRef.current !== routes) {
      prevRoutesRef.current = routes;
      fitMapToRoutes(routes);
      return;
    }
    if (selectedRouteId) {
      const chosen = routes.find((r) => r.route_id === selectedRouteId);
      if (chosen) {
        fitMapToRoutes([chosen]);
      }
    }
  }, [routes, selectedRouteId]);

  // Zero-latency 60 FPS forecast scrubbing: update ONLY paint property on weather-heatmap
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !isLoadedRef.current || !map.getLayer("weather-heatmap")) return;
    map.setPaintProperty(
      "weather-heatmap",
      "heatmap-weight",
      buildHeatmapWeightExpr(hourOffset),
    );
  }, [hourOffset]);

  // Toggle heatmap visibility cleanly without re-mounting source
  useEffect(() => {
    const map = mapRef.current;
    if (!map || !isLoadedRef.current || !map.getLayer("weather-heatmap")) return;
    map.setLayoutProperty(
      "weather-heatmap",
      "visibility",
      showHeatmap ? "visible" : "none",
    );
  }, [showHeatmap]);

  return (
    <div className="relative h-full w-full">
      <div
        ref={containerRef}
        className="h-full w-full"
        aria-label="Interactive truck routing and weather risk map"
      />

      {routes.length > 0 && (
        <button
          type="button"
          onClick={() => fitMapToRoutes(routes)}
          className="absolute right-12 top-2.5 z-10 inline-flex items-center gap-1.5 rounded-lg border border-slate-700/80 bg-slate-950/85 px-2.5 py-1.5 text-xs font-medium text-slate-200 shadow-lg backdrop-blur-md transition hover:border-emerald-500/60 hover:text-white focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-emerald-400"
        >
          <Maximize2 className="h-3.5 w-3.5 text-emerald-400" aria-hidden="true" />
          Fit All 3 Routes
        </button>
      )}
    </div>
  );
}
