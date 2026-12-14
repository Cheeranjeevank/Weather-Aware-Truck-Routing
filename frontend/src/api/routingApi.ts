import type {
  AnalyzeRoutesRequest,
  AnalyzeRoutesResponse,
  LocationPoint,
} from "../types/routing";

const API_BASE_URL = (import.meta.env.VITE_API_BASE_URL || "").replace(/\/+$/, "");

function apiUrl(path: string): string {
  return `${API_BASE_URL}${path}`;
}

export async function geocodeLocation(
  query: string,
  signal?: AbortSignal,
): Promise<LocationPoint[]> {
  const trimmed = query.trim();
  if (trimmed.length < 2) {
    return [];
  }
  const params = new URLSearchParams({ q: trimmed, limit: "5" });
  const resp = await fetch(apiUrl(`/api/geocode/?${params.toString()}`), {
    method: "GET",
    headers: { Accept: "application/json" },
    signal,
  });
  const body = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    throw new Error(body.error || "Unable to search locations.");
  }
  return Array.isArray(body.results) ? body.results : [];
}

export async function analyzeWeatherRoutes(
  payload: AnalyzeRoutesRequest,
  signal?: AbortSignal,
): Promise<AnalyzeRoutesResponse> {
  const resp = await fetch(apiUrl("/api/routes/analyze/"), {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      Accept: "application/json",
    },
    body: JSON.stringify(payload),
    signal,
  });
  const body = await resp.json().catch(() => ({}));
  if (!resp.ok) {
    const detailMsg =
      body.details && typeof body.details === "object"
        ? Object.entries(body.details)
            .map(([k, v]) => `${k}: ${Array.isArray(v) ? v.join(", ") : String(v)}`)
            .join("; ")
        : "";
    throw new Error(body.error ? `${body.error}${detailMsg ? ` (${detailMsg})` : ""}` : "Route analysis failed.");
  }
  return body as AnalyzeRoutesResponse;
}
