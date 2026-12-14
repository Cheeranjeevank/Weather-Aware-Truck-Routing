# Spotter Weather-Aware Truck Routing

Full-stack dispatch decision-support application built with **Django + Django REST Framework** and **React + TypeScript + Vite + MapLibre GL JS**. It compares 3 drivable truck route alternatives using live weather forecasts, step-duration ETA interpolation, and gross load-weight safety overrides, paired with a zero-latency 0–48 hour corridor WebGL heatmap scrubber.

**Live Production Deployment (Vercel Services):** https://weather-aware-truck-routing-ivory-tau.vercel.app

---

## Architecture Overview

```text
Weather-Aware-Truck-Routing/
├── backend/
│   ├── config/
│   │   ├── settings.py          # DRF, CORS, WhiteNoise, environment configuration
│   │   ├── urls.py              # Mounts /api/ routes
│   │   └── wsgi.py
│   ├── routing/
│   │   ├── risk_engine.py       # Pure deterministic threshold, load-override, and ranking engine
│   │   ├── polyline_sampler.py  # Haversine checkpoint resampling & step-duration ETA interpolation
│   │   ├── external_apis.py     # Zero-key Photon/Nominatim geocoding, OSRM 3-route & Open-Meteo batch client
│   │   ├── heatmap_grid.py      # ~80-point 30-mile corridor grid + h0..h48 GeoJSON scorer
│   │   ├── serializers.py       # DRF request validation
│   │   ├── views.py             # GET /api/geocode/, POST /api/routes/analyze/, GET /api/health/
│   │   ├── urls.py
│   │   └── tests/
│   │       ├── conftest.py
│   │       └── test_risk_engine.py
│   ├── manage.py
│   ├── pytest.ini
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/routingApi.ts
│   │   ├── types/routing.ts
│   │   ├── components/
│   │   │   ├── TripControlPanel.tsx  # Autocomplete, departure picker, load presets, interval toggle, demo bar
│   │   │   ├── RouteSummaryCards.tsx # 3-route ranking cards, risk-mile breakdown, rationale
│   │   │   ├── RouteMap.tsx          # MapLibre GL JS routes, checkpoints, popups & weather-heatmap layer
│   │   │   └── ForecastSlider.tsx    # 0-48h forecast scrubber with Play/Pause & risk legend
│   │   ├── App.tsx
│   │   ├── index.css
│   │   └── main.tsx
│   ├── index.html
│   ├── package.json
│   ├── tsconfig.json
│   └── vite.config.ts
└── README.md
```

### Zero-Key External Data Flow

1. **Geocoding (`GET /api/geocode/?q=...`)**
   - Queries **Photon** (`photon.komoot.io`) and automatically falls back to **Nominatim** (`nominatim.openstreetmap.org`) with a custom `User-Agent` if Photon returns zero matches or errors.
   - `POST /api/routes/analyze/` supports both autocomplete coordinate objects (`{label, lat, lon}`) and direct text strings (`"Denver, CO"`).
2. **3-Route Generation (`external_apis.py`)**
   - Queries **OSRM** (`router.project-osrm.org`) with `alternatives=3&steps=true&geometries=geojson&overview=full`.
   - On sparse corridors returning fewer than 3 distinct routes, automatically queries OSRM via perpendicular midpoint waypoints (~15–25 miles offset) with `continue_straight=true`, deduplicating by spatial separation and distance so 3 distinct route options are generated.
3. **Checkpoint Resampling & ETA Interpolation (`polyline_sampler.py`)**
   - Walks GeoJSON coordinates and step durations via the Haversine formula to sample checkpoints at `0, interval, 2*interval, ..., total_miles` (10, 25, or 50 mile intervals, including the exact destination endpoint).
   - Interpolates cumulative step durations along each route polyline (preserving per-segment road speed variations rather than flat average speed) and matches each checkpoint ETA to the nearest UTC hourly Open-Meteo timestamp.
   - Assigns `segment_miles` weights using midpoint boundaries between consecutive checkpoints so `sum(segment_miles) == total_miles`.
4. **Batched Weather & Corridor Heatmap (`heatmap_grid.py` + `external_apis.py`)**
   - Generates an ~80-point spatial grid covering the 3-route bounding box filtered to points within 30 miles of any route corridor.
   - Queries **Open-Meteo** once in a single batched request for all route checkpoints and corridor grid points (`hourly=wind_speed_10m,rain,snowfall`, `wind_speed_unit=mph`, `precipitation_unit=inch`, `timezone=UTC`, `forecast_days=4`).
   - Scores every grid point for hours `h0..h48` against `load_weight_lbs` into a GeoJSON `FeatureCollection` mounted once in MapLibre. Scrubbing the 0–48h slider updates only `map.setPaintProperty('weather-heatmap', 'heatmap-weight', ...)` for 60 FPS interaction with zero re-fetches.

---

## Deterministic Risk Thresholds & Route Ranking

### Weather Thresholds (`RiskLevel`: 1 Low → 5 No Travel)

| Metric | Low (1) | Moderate (2) | High (3) | Severe (4) | No Travel (5) |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Wind (mph)** | `< 25.0` | `25.0 – < 35.0` | `35.0 – < 45.0` | `45.0 – < 55.0` | `>= 55.0` |
| **Rain (in/hr)** | `< 0.10` | `0.10 – < 0.25` | `0.25 – < 0.50` | `0.50 – 1.00` | `> 1.00` |
| **Snow (in/hr)** | `< 0.5` | `0.5 – < 1.0` | `1.0 – < 2.0` | `2.0 – 3.0` | `> 3.0` |

### Load-Weight Safety Overrides
- `wind >= 55.0 mph` → **No Travel** for any load weight
- `45.0 <= wind < 55.0 mph` AND `load_weight_lbs > 30,000` → **No Travel** (elevated from Severe)
- `35.0 <= wind < 45.0 mph` AND `load_weight_lbs > 40,000` → **Severe** (elevated from High)
- Checkpoint `risk_level = max(wind_risk, rain_risk, snow_risk)` with human-readable `triggered_by` reasons.

### Route Ranking Priority
1. Viable routes (`no_travel_miles == 0`) ahead of routes with `no_travel_miles > 0` (`no_travel_miles` ascending)
2. Fewest `severe_miles`
3. Fewest `high_miles`
4. Lowest distance-weighted `avg_risk_score`
5. Shortest `duration_minutes`

---

## Local Setup & Running

### Prerequisites
- Python 3.12+
- Node.js 20+ and npm

### 1. Backend (Django + DRF)

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py runserver 127.0.0.1:8000
```

Run backend unit & integration tests:

```bash
cd backend
.venv/bin/python manage.py test -v 2
# or
.venv/bin/pytest -v
```

### 2. Frontend (React + TypeScript + Vite)

In a separate terminal:

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` (Vite automatically proxies `/api/*` requests to `http://127.0.0.1:8000`).

Production build check:

```bash
cd frontend
npm run build
```

---

## API Reference

- `GET /api/health/` — Service health check (`{"status": "ok"}`).
- `GET /api/geocode/?q=<query>&limit=5` — Address/city search via Photon with Nominatim fallback.
- `POST /api/routes/analyze/` — Analyzes 3 route alternatives and returns ranked routes, weather checkpoints, and the 0–48h GeoJSON heatmap grid:

```json
{
  "origin": "Denver, CO",
  "destination": "Cheyenne, WY",
  "departure_time": "2026-12-14T18:00:00Z",
  "load_weight_lbs": 42000,
  "sample_interval_miles": 25
}
```

---

## Deployment Notes (Vercel & Render)

This repository supports **two production deployment paths**:

### Option A: All-in-One on Vercel (Vercel Services — Beta)
[`vercel.json`](vercel.json) composes both the Vite React frontend (`frontend/`) and Django REST Framework backend (`backend/`, `config.wsgi:application`) into one Vercel project using Vercel Services (currently in Beta on all plans) with zero CORS overhead:
- `/api/*` routes directly to the Python Django service (`maxDuration: 60`).
- `/*` serves the Vite SPA (`frontend/`).
- Set production environment variables on Vercel: `DJANGO_DEBUG=False`, `DJANGO_SECRET_KEY`, and `DJANGO_ALLOWED_HOSTS=.vercel.app`.

### Option B: Split Backend (Render) + Frontend (Vercel)
This repository also ships with [`render.yaml`](render.yaml) (Render Blueprint) and [`frontend/vercel.json`](frontend/vercel.json).

#### Backend on Render (Web Service)
- **One-click Blueprint:** Connect the GitHub repo in Render → **New + → Blueprint** to pick up `render.yaml`, or configure manually:
  - **Root Directory:** `backend`
  - **Build Command:** `pip install -r requirements.txt && python manage.py migrate --noinput && python manage.py collectstatic --noinput`
  - **Start Command:** `gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --workers 2 --timeout 60`
- **Environment Variables:**
  - `DJANGO_SECRET_KEY`: strong random production secret (auto-generated by `render.yaml`)
  - `DJANGO_DEBUG`: `False`
  - `DJANGO_ALLOWED_HOSTS`: `.onrender.com` (`RENDER_EXTERNAL_HOSTNAME` is also allowed automatically)
  - `CORS_ALLOWED_ORIGINS`: `https://<your-vercel-app>.vercel.app` (and optional `CORS_ALLOWED_ORIGIN_REGEXES` for preview URLs)

#### Frontend on Vercel (Standalone)
- **Root Directory:** `frontend` (uses `frontend/vercel.json`)
- **Framework Preset:** Vite
- **Build Command:** `npm run build`
- **Output Directory:** `dist`
- **Environment Variables:**
  - `VITE_API_BASE_URL`: `https://<your-render-service>.onrender.com`
