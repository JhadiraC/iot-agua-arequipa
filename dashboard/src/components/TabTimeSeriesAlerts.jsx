import {
  CartesianGrid,
  Legend,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { AlertTriangle, CloudSun, Download } from "lucide-react";
import { getExportCsvUrl } from "../api/client";
import {
  RECHARTS_LIGHT_TOOLTIP,
  SISTEMAS,
  THRESHOLDS,
  TIPOS_ESTACION,
} from "../constants/config";

export function TabTimeSeriesAlerts({
  sistema,
  onSistemaChange,
  tipoEstacion,
  onTipoEstacionChange,
  stationId,
  onStationIdChange,
  fechaInicio,
  onFechaInicioChange,
  fechaFin,
  onFechaFinChange,
  stations,
  telemetry,
  alerts,
}) {
  const filteredStations = stations.filter((s) => {
    if (sistema !== "Todos" && s.sistema !== sistema) return false;
    if (tipoEstacion !== "Todas" && s.tipo_estacion !== tipoEstacion) return false;
    return true;
  });

  // Orden cronologico izquierda -> derecha
  const chartData = [...telemetry].reverse().map((r) => ({
    ...r,
    etiqueta: stationId ? r.fecha : `${r.fecha} (${r.station_id.split("-").slice(-1)[0]})`,
  }));

  const hasNasaPrecip = chartData.some((r) => r.nasa_precip_mm != null);
  const hasSenamhiPrecip = chartData.some((r) => r.senamhi_precip_mm != null);

  const avgMetric = (key) => {
    const vals = chartData.map((r) => r[key]).filter((v) => typeof v === "number" && !Number.isNaN(v));
    if (vals.length === 0) return null;
    return vals.reduce((acc, v) => acc + v, 0) / vals.length;
  };
  const avgTemp = avgMetric("nasa_temp_c");
  const avgTmax = avgMetric("senamhi_tmax_c") ?? avgMetric("nasa_tmax_c");
  const avgTmin = avgMetric("senamhi_tmin_c") ?? avgMetric("nasa_tmin_c");
  const avgRh = avgMetric("nasa_rh_pct");
  const avgRad = avgMetric("nasa_rad_mj_m2");
  const hasWeatherContext = avgTemp != null || avgTmax != null || avgRh != null || avgRad != null;

  const exportUrl = getExportCsvUrl({
    sistema,
    station_id: stationId,
    tipo_estacion: tipoEstacion,
    fecha_inicio: fechaInicio,
    fecha_fin: fechaFin,
  });

  return (
    <div className="space-y-6">
      {/* Barra de filtros + descarga CSV */}
      <section className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <div className="flex flex-wrap items-end gap-3">
            <div>
              <label className="mb-1 block text-xs font-semibold text-[#475569]">
                Sistema
              </label>
              <select
                value={sistema}
                onChange={(e) => onSistemaChange(e.target.value)}
                className="rounded-lg border border-[#CBD5E1] bg-white px-3 py-2 text-sm text-[#0F172A] focus:border-[#0369A1] focus:outline-none"
              >
                {SISTEMAS.map((s) => (
                  <option key={s} value={s}>
                    {s}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#475569]">
                Tipo de Estación
              </label>
              <select
                value={tipoEstacion}
                onChange={(e) => onTipoEstacionChange(e.target.value)}
                className="rounded-lg border border-[#CBD5E1] bg-white px-3 py-2 text-sm text-[#0F172A] focus:border-[#0369A1] focus:outline-none"
              >
                {TIPOS_ESTACION.map((t) => (
                  <option key={t.value} value={t.value}>
                    {t.label}
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#475569]">
                Estación
              </label>
              <select
                value={stationId}
                onChange={(e) => onStationIdChange(e.target.value)}
                className="min-w-[210px] rounded-lg border border-[#CBD5E1] bg-white px-3 py-2 text-sm text-[#0F172A] focus:border-[#0369A1] focus:outline-none"
              >
                <option value="">Todas ({filteredStations.length})</option>
                {filteredStations.map((st) => (
                  <option key={st.station_id} value={st.station_id}>
                    {st.estacion} ({st.sistema})
                  </option>
                ))}
              </select>
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#475569]">
                Desde
              </label>
              <input
                type="date"
                value={fechaInicio}
                onChange={(e) => onFechaInicioChange(e.target.value)}
                className="rounded-lg border border-[#CBD5E1] bg-white px-3 py-1.5 text-sm text-[#0F172A] focus:border-[#0369A1] focus:outline-none"
              />
            </div>

            <div>
              <label className="mb-1 block text-xs font-semibold text-[#475569]">
                Hasta
              </label>
              <input
                type="date"
                value={fechaFin}
                onChange={(e) => onFechaFinChange(e.target.value)}
                className="rounded-lg border border-[#CBD5E1] bg-white px-3 py-1.5 text-sm text-[#0F172A] focus:border-[#0369A1] focus:outline-none"
              />
            </div>
          </div>

          <a
            href={exportUrl}
            download="autodema_2026_telemetry.csv"
            className="inline-flex items-center gap-2 rounded-lg bg-[#0369A1] px-4 py-2 text-sm font-semibold text-white shadow-sm transition hover:bg-sky-800"
          >
            <Download className="h-4 w-4" />
            Exportar CSV
          </a>
        </div>
      </section>

      {/* Contexto Meteorológico Multi-Fuente (NASA POWER / SENAMHI) */}
      <section className="rounded-xl border border-[#E2E8F0] bg-white p-4 shadow-sm">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <CloudSun className="h-4 w-4 text-[#0369A1]" />
            <h3 className="text-sm font-bold text-[#0F172A]">
              Contexto Meteorológico (NASA POWER / SENAMHI)
            </h3>
          </div>
          <span className="rounded-md bg-[#F8FAFC] px-2.5 py-0.5 text-xs font-medium text-[#475569]">
            {hasSenamhiPrecip
              ? "AUTODEMA + NASA POWER + SENAMHI activos"
              : hasWeatherContext
              ? "AUTODEMA + NASA POWER activos · SENAMHI pendiente de carga"
              : "Sin enriquecimiento meteorológico en las lecturas filtradas"}
          </span>
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <div className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-3">
            <p className="text-xs font-medium text-[#475569]">Temperatura Promedio (Máx / Mín)</p>
            <p className="mt-1 text-lg font-bold text-[#0F172A] tabular-nums">
              {avgTemp != null ? `${avgTemp.toFixed(1)} °C` : "—"}
            </p>
            <p className="text-[11px] text-[#475569]">
              {avgTmax != null && avgTmin != null
                ? `Máx ${avgTmax.toFixed(1)} °C · Mín ${avgTmin.toFixed(1)} °C`
                : "Esperando datos NASA / SENAMHI"}
            </p>
          </div>
          <div className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-3">
            <p className="text-xs font-medium text-[#475569]">Humedad Relativa (NASA RH2M)</p>
            <p className="mt-1 text-lg font-bold text-[#0369A1] tabular-nums">
              {avgRh != null ? `${avgRh.toFixed(1)} %` : "—"}
            </p>
            <p className="text-[11px] text-[#475569]">Promedio del periodo filtrado</p>
          </div>
          <div className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-3">
            <p className="text-xs font-medium text-[#475569]">Radiación Solar (NASA ALLSKY)</p>
            <p className="mt-1 text-lg font-bold text-[#B45309] tabular-nums">
              {avgRad != null ? `${avgRad.toFixed(2)} MJ/m²` : "—"}
            </p>
            <p className="text-[11px] text-[#475569]">Referencia de evaporación altoandina</p>
          </div>
        </div>
      </section>

      {/* Gráficos de Series Temporales */}
      <section className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {/* 1. % de llenado y Volumen útil */}
        <div className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm lg:col-span-2">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <div>
              <h3 className="text-sm font-bold text-[#0F172A]">
                % de Llenado y Volumen Útil (Hm³)
              </h3>
              <p className="text-xs text-[#475569]">
                Umbral crítico bajo (25%) y nivel máximo de rebose (95%)
              </p>
            </div>
            <span className="rounded-md bg-slate-100 px-2.5 py-1 text-xs font-medium text-[#475569]">
              {chartData.length} lecturas mostradas
            </span>
          </div>

          {chartData.length === 0 ? (
            <div className="flex h-60 items-center justify-center text-sm text-[#475569]">
              Sin lecturas para los filtros seleccionados.
            </div>
          ) : (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart data={chartData} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis dataKey="etiqueta" tick={{ fill: "#475569", fontSize: 10 }} minTickGap={30} />
                  <YAxis yAxisId="pct" domain={[0, 110]} tick={{ fill: "#475569", fontSize: 11 }} unit="%" />
                  <YAxis yAxisId="vol" orientation="right" tick={{ fill: "#475569", fontSize: 11 }} unit=" Hm³" />
                  <Tooltip contentStyle={RECHARTS_LIGHT_TOOLTIP} />
                  <Legend wrapperStyle={{ fontSize: "12px" }} />
                  <ReferenceLine yAxisId="pct" y={THRESHOLDS.criticalLowPct} stroke="#B91C1C" strokeDasharray="4 4" />
                  <ReferenceLine yAxisId="pct" y={THRESHOLDS.overflowHighPct} stroke="#B45309" strokeDasharray="4 4" />
                  <Line
                    yAxisId="pct"
                    type="monotone"
                    dataKey="porcentaje_llenado"
                    name="% Llenado"
                    stroke="#0369A1"
                    strokeWidth={2}
                    dot={false}
                    connectNulls
                    isAnimationActive={false}
                  />
                  <Line
                    yAxisId="vol"
                    type="monotone"
                    dataKey="volumen_util_hm3"
                    name="Volumen Útil (Hm³)"
                    stroke="#0D9488"
                    strokeWidth={1.8}
                    dot={false}
                    connectNulls
                    isAnimationActive={false}
                  />
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </div>

        {/* 2. Precipitación (mm) — Comparativa Multi-Fuente */}
        <div className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
          <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-bold text-[#0F172A]">Precipitación Diaria (mm)</h3>
            {!hasSenamhiPrecip && (
              <span className="text-[11px] font-medium text-[#475569]">
                SENAMHI: sin archivos cargados aún
              </span>
            )}
          </div>
          <p className="mb-3 text-xs text-[#475569]">
            Comparativa AUTODEMA vs. NASA POWER / SENAMHI (alerta lluvia intensa ≥ 15 mm)
          </p>
          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                <XAxis dataKey="etiqueta" tick={{ fill: "#475569", fontSize: 10 }} minTickGap={32} />
                <YAxis tick={{ fill: "#475569", fontSize: 11 }} unit=" mm" />
                <Tooltip contentStyle={RECHARTS_LIGHT_TOOLTIP} />
                <Legend wrapperStyle={{ fontSize: "11px" }} />
                <ReferenceLine
                  y={THRESHOLDS.highPrecipMm}
                  stroke="#B45309"
                  strokeDasharray="4 4"
                  label={{ value: "15 mm", fill: "#B45309", fontSize: 10, position: "insideTopRight" }}
                />
                <Line
                  type="monotone"
                  dataKey="precipitacion_mm"
                  name="AUTODEMA (mm)"
                  stroke="#2563EB"
                  strokeWidth={2}
                  dot={false}
                  connectNulls
                  isAnimationActive={false}
                />
                {hasNasaPrecip && (
                  <Line
                    type="monotone"
                    dataKey="nasa_precip_mm"
                    name="NASA POWER (mm)"
                    stroke="#0D9488"
                    strokeWidth={1.8}
                    strokeDasharray="4 2"
                    dot={false}
                    connectNulls
                    isAnimationActive={false}
                  />
                )}
                {hasSenamhiPrecip && (
                  <Line
                    type="monotone"
                    dataKey="senamhi_precip_mm"
                    name="SENAMHI (mm)"
                    stroke="#7C3AED"
                    strokeWidth={1.8}
                    dot={false}
                    connectNulls
                    isAnimationActive={false}
                  />
                )}
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>

        {/* 3. Caudal Ingreso vs. Descarga */}
        <div className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
          <h3 className="mb-1 text-sm font-bold text-[#0F172A]">
            Caudal Ingreso vs. Descarga (m³/s)
          </h3>
          <p className="mb-3 text-xs text-[#475569]">
            Balance operativo diario de aportes y descargas
          </p>
          <div className="h-56 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData} margin={{ top: 8, right: 16, left: 0, bottom: 4 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                <XAxis dataKey="etiqueta" tick={{ fill: "#475569", fontSize: 10 }} minTickGap={32} />
                <YAxis tick={{ fill: "#475569", fontSize: 11 }} unit=" m³/s" />
                <Tooltip contentStyle={RECHARTS_LIGHT_TOOLTIP} />
                <Legend wrapperStyle={{ fontSize: "12px" }} />
                <Line
                  type="monotone"
                  dataKey="caudal_ingreso_m3s"
                  name="Ingreso (m³/s)"
                  stroke="#15803D"
                  strokeWidth={2}
                  dot={false}
                  connectNulls
                  isAnimationActive={false}
                />
                <Line
                  type="monotone"
                  dataKey="caudal_descarga_m3s"
                  name="Descarga (m³/s)"
                  stroke="#EA580C"
                  strokeWidth={2}
                  dot={false}
                  connectNulls
                  isAnimationActive={false}
                />
              </LineChart>
            </ResponsiveContainer>
          </div>
        </div>
      </section>

      {/* Tabla de Alertas */}
      <section className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
        <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-[#B45309]" />
            <h3 className="text-base font-bold text-[#0F172A]">
              Alertas Registradas ({alerts.length})
            </h3>
          </div>
          <span className="text-xs text-[#475569]">
            CRÍTICA: &lt;25% llenado · ADVERTENCIA: ≥95% llenado o ≥15 mm lluvia
          </span>
        </div>

        {alerts.length === 0 ? (
          <p className="py-6 text-center text-sm text-[#475569]">
            No se encontraron alertas para los filtros actuales.
          </p>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-xs font-semibold uppercase text-[#475569]">
                <tr>
                  <th className="px-3 py-2.5">Fecha</th>
                  <th className="px-3 py-2.5">Severidad</th>
                  <th className="px-3 py-2.5">Sistema</th>
                  <th className="px-3 py-2.5">Estación</th>
                  <th className="px-3 py-2.5">Motivo(s)</th>
                  <th className="px-3 py-2.5 text-right">% Llenado</th>
                  <th className="px-3 py-2.5 text-right">Prec. (mm)</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#E2E8F0]">
                {alerts.slice(0, 50).map((row) => (
                  <tr key={row.id} className="hover:bg-[#F8FAFC]">
                    <td className="px-3 py-2 font-mono text-xs text-[#475569]">
                      {row.fecha}
                    </td>
                    <td className="px-3 py-2">
                      <span
                        className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                          row.alert_severity === "CRITICA"
                            ? "border-rose-200 bg-rose-50 text-[#B91C1C]"
                            : "border-amber-200 bg-amber-50 text-[#B45309]"
                        }`}
                      >
                        {row.alert_severity}
                      </span>
                    </td>
                    <td className="px-3 py-2 font-medium text-[#0369A1]">
                      {row.sistema}
                    </td>
                    <td className="px-3 py-2 font-medium text-[#0F172A]">
                      {row.estacion}
                    </td>
                    <td className="px-3 py-2 text-xs text-[#475569]">
                      {row.alert_reasons.join(" · ")}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-[#0F172A]">
                      {row.porcentaje_llenado != null
                        ? `${row.porcentaje_llenado.toFixed(1)}%`
                        : "—"}
                    </td>
                    <td className="px-3 py-2 text-right tabular-nums text-[#0F172A]">
                      {row.precipitacion_mm != null
                        ? row.precipitacion_mm.toFixed(1)
                        : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
    </div>
  );
}
