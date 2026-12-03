const RAW_API_URL =
  import.meta.env.VITE_API_URL ||
  import.meta.env.VITE_API_BASE_URL ||
  "http://127.0.0.1:8080";
export const API_BASE_URL = RAW_API_URL.trim().replace(/\/+$/, "");

function buildUrl(path, params = {}) {
  const url = new URL(`${API_BASE_URL}${path}`);
  Object.entries(params).forEach(([key, value]) => {
    if (
      value !== undefined &&
      value !== null &&
      value !== "" &&
      value !== "Todos" &&
      value !== "Todas"
    ) {
      url.searchParams.set(key, String(value));
    }
  });
  return url.toString();
}

async function requestJson(path, params = {}, options = {}) {
  const response = await fetch(buildUrl(path, params), {
    headers: { Accept: "application/json", ...(options.headers || {}) },
    ...options,
  });
  if (!response.ok) {
    const text = await response.text().catch(() => "");
    throw new Error(`HTTP ${response.status}: ${text || response.statusText}`);
  }
  return response.json();
}

export function fetchHealth() {
  return requestJson("/health");
}

export function fetchCloudMetrics() {
  return requestJson("/api/v1/cloud-metrics");
}

export function fetchSummary() {
  return requestJson("/api/v1/summary");
}

export function fetchStations({ sistema, tipo_estacion } = {}) {
  return requestJson("/api/v1/stations", { sistema, tipo_estacion });
}

export function fetchTelemetry({
  sistema,
  station_id,
  tipo_estacion,
  only_alerts,
  fecha_inicio,
  fecha_fin,
  limit = 400,
} = {}) {
  return requestJson("/api/v1/telemetry", {
    sistema,
    station_id,
    tipo_estacion,
    only_alerts: only_alerts ? "true" : undefined,
    fecha_inicio,
    fecha_fin,
    limit,
  });
}

export function getExportCsvUrl({
  sistema,
  station_id,
  tipo_estacion,
  only_alerts,
  fecha_inicio,
  fecha_fin,
} = {}) {
  return buildUrl("/api/v1/export/csv", {
    sistema,
    station_id,
    tipo_estacion,
    only_alerts: only_alerts ? "true" : undefined,
    fecha_inicio,
    fecha_fin,
    limit: 5000,
  });
}

export function fetchCriticalDays(sistema) {
  return requestJson("/api/v1/analytics/critical-days", { sistema });
}

export function simulateAutonomy(body) {
  return requestJson(
    "/api/v1/analytics/simulate-autonomy",
    {},
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    }
  );
}

export function fetchAnomalies() {
  return requestJson("/api/v1/anomalies");
}
