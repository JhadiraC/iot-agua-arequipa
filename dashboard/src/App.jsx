import { useCallback, useEffect, useState } from "react";
import {
  Activity,
  BarChart3,
  Droplets,
  Gauge,
  RefreshCw,
  Server,
  ShieldAlert,
  ShieldCheck,
} from "lucide-react";
import {
  API_BASE_URL,
  fetchAnomalies,
  fetchCloudMetrics,
  fetchCriticalDays,
  fetchHealth,
  fetchStations,
  fetchSummary,
  fetchTelemetry,
} from "./api/client";
import { TabCloudObservability } from "./components/TabCloudObservability";
import { TabDataQuality } from "./components/TabDataQuality";
import { TabExecutiveSummary } from "./components/TabExecutiveSummary";
import { TabTimeSeriesAlerts } from "./components/TabTimeSeriesAlerts";
import { TabVulnerabilitySimulator } from "./components/TabVulnerabilitySimulator";
import { POLL_INTERVALS } from "./constants/config";

const TABS = [
  { id: "resumen", label: "Resumen Ejecutivo", icon: BarChart3 },
  { id: "series", label: "Series Temporales y Alertas", icon: Activity },
  { id: "vulnerabilidad", label: "Vulnerabilidad y Simulador", icon: ShieldAlert },
  { id: "calidad", label: "Calidad de Datos", icon: ShieldCheck },
  { id: "cloud", label: "Observabilidad Cloud", icon: Gauge },
];

export default function App() {
  const [activeTab, setActiveTab] = useState("resumen");

  // Filtros compartidos para Series Temporales (Represa El Pañe por defecto para gráficas limpias)
  const [sistema, setSistema] = useState("Todos");
  const [tipoEstacion, setTipoEstacion] = useState("Todas");
  const [stationId, setStationId] = useState("CHILI-EL-PANE");
  const [fechaInicio, setFechaInicio] = useState("");
  const [fechaFin, setFechaFin] = useState("");

  // Polling configurable (Manual por defecto para proteger cuota gratuita Firestore)
  const [pollMs, setPollMs] = useState(0);

  // Estado de datos reales del backend
  const [health, setHealth] = useState(null);
  const [cloudMetrics, setCloudMetrics] = useState(null);
  const [summary, setSummary] = useState(null);
  const [stations, setStations] = useState([]);
  const [telemetry, setTelemetry] = useState([]);
  const [alerts, setAlerts] = useState([]);
  const [criticalDays, setCriticalDays] = useState(null);
  const [anomaliesData, setAnomaliesData] = useState(null);

  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [lastUpdated, setLastUpdated] = useState(null);

  const loadData = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const [
        healthRes,
        metricsRes,
        summaryRes,
        stationsRes,
        telemetryRes,
        alertsRes,
        criticalRes,
        anomaliesRes,
      ] = await Promise.all([
        fetchHealth(),
        fetchCloudMetrics(),
        fetchSummary(),
        fetchStations(),
        fetchTelemetry({
          sistema,
          station_id: stationId,
          tipo_estacion: tipoEstacion,
          fecha_inicio: fechaInicio,
          fecha_fin: fechaFin,
          limit: 400,
        }),
        fetchTelemetry({
          sistema,
          station_id: stationId,
          tipo_estacion: tipoEstacion,
          only_alerts: true,
          fecha_inicio: fechaInicio,
          fecha_fin: fechaFin,
          limit: 100,
        }),
        fetchCriticalDays(),
        fetchAnomalies(),
      ]);

      setHealth(healthRes);
      setCloudMetrics(metricsRes);
      setSummary(summaryRes);
      setStations(stationsRes);
      setTelemetry(telemetryRes);
      setAlerts(alertsRes);
      setCriticalDays(criticalRes);
      setAnomaliesData(anomaliesRes);
      setLastUpdated(new Date());
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "No se pudo conectar con la API del backend."
      );
    } finally {
      setLoading(false);
    }
  }, [sistema, stationId, tipoEstacion, fechaInicio, fechaFin]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  useEffect(() => {
    if (pollMs <= 0) return undefined;
    const timer = setInterval(loadData, pollMs);
    return () => clearInterval(timer);
  }, [pollMs, loadData]);

  const handleSelectStationFromSummary = (station) => {
    setSistema(station.sistema);
    setTipoEstacion(station.tipo_estacion);
    setStationId(station.station_id);
    setActiveTab("series");
  };

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-[#0F172A]">
      {/* Barra superior institucional (Modo Claro) */}
      <header className="border-b border-[#E2E8F0] bg-white shadow-xs">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 py-4 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="rounded-xl border border-sky-200 bg-sky-50 p-2.5 text-[#0369A1]">
              <Droplets className="h-6 w-6" />
            </div>
            <div>
              <h1 className="text-lg font-bold tracking-tight text-[#0F172A] sm:text-xl">
                SIMHEI – AUTODEMA 2026 | Monitoreo IoT Hídrico Arequipa
              </h1>
              <p className="text-xs text-[#475569]">
                Sistemas Chili y Colca · Backend Serverless FastAPI + Cloud Firestore
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 text-xs">
            <span
              className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 font-semibold ${
                health?.status === "ok"
                  ? "border-emerald-200 bg-emerald-50 text-[#15803D]"
                  : "border-rose-200 bg-rose-50 text-[#B91C1C]"
              }`}
            >
              <Server className="h-3.5 w-3.5" />
              {health?.status === "ok"
                ? `API Online (${health.storage_mode})`
                : "API Desconectada"}
            </span>

            <select
              aria-label="Intervalo de refresco"
              value={pollMs}
              onChange={(e) => setPollMs(Number(e.target.value))}
              className="rounded-lg border border-[#CBD5E1] bg-white px-2.5 py-1.5 text-xs font-medium text-[#0F172A] focus:border-[#0369A1] focus:outline-none"
            >
              {POLL_INTERVALS.map((p) => (
                <option key={p.ms} value={p.ms}>
                  {p.label}
                </option>
              ))}
            </select>

            <button
              type="button"
              onClick={loadData}
              disabled={loading}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#0369A1] px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-sky-800 disabled:opacity-60"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Actualizar
            </button>
          </div>
        </div>

        {/* Navegación de 5 pestañas */}
        <nav className="mx-auto flex max-w-7xl gap-1 overflow-x-auto border-t border-[#E2E8F0] px-4 sm:px-6">
          {TABS.map((tab) => {
            const Icon = tab.icon;
            const isActive = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`inline-flex shrink-0 items-center gap-2 border-b-2 px-4 py-3 text-sm font-semibold transition ${
                  isActive
                    ? "border-[#0369A1] text-[#0369A1]"
                    : "border-transparent text-[#475569] hover:border-slate-300 hover:text-[#0F172A]"
                }`}
              >
                <Icon className="h-4 w-4" />
                {tab.label}
              </button>
            );
          })}
        </nav>
      </header>

      <main className="mx-auto max-w-7xl space-y-6 px-4 py-6 sm:px-6">
        {error && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-[#B91C1C]">
            <strong>Error de conexión con {API_BASE_URL}:</strong> {error}
          </div>
        )}

        {activeTab === "resumen" && (
          <TabExecutiveSummary
            summary={summary}
            stations={stations}
            onSelectStationForCharts={handleSelectStationFromSummary}
          />
        )}

        {activeTab === "series" && (
          <TabTimeSeriesAlerts
            sistema={sistema}
            onSistemaChange={(v) => {
              setSistema(v);
              setStationId("");
            }}
            tipoEstacion={tipoEstacion}
            onTipoEstacionChange={(v) => {
              setTipoEstacion(v);
              setStationId("");
            }}
            stationId={stationId}
            onStationIdChange={setStationId}
            fechaInicio={fechaInicio}
            onFechaInicioChange={setFechaInicio}
            fechaFin={fechaFin}
            onFechaFinChange={setFechaFin}
            stations={stations}
            telemetry={telemetry}
            alerts={alerts}
          />
        )}

        {activeTab === "vulnerabilidad" && (
          <TabVulnerabilitySimulator
            criticalDays={criticalDays}
            stations={stations}
          />
        )}

        {activeTab === "calidad" && (
          <TabDataQuality anomaliesData={anomaliesData} />
        )}

        {activeTab === "cloud" && (
          <TabCloudObservability health={health} cloudMetrics={cloudMetrics} />
        )}
      </main>

      <footer className="border-t border-[#E2E8F0] bg-white py-3 text-center text-xs text-[#475569]">
        SIMHEI – AUTODEMA 2026 (Chili &amp; Colca) · Inspirado en Alvarez Cabana et al. (Environments, 2026)
        {lastUpdated ? ` · Última actualización: ${lastUpdated.toLocaleTimeString("es-PE")}` : ""}
      </footer>
    </div>
  );
}
