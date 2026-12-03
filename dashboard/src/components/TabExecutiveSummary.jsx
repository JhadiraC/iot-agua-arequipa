import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { Activity, AlertTriangle, Database, Droplets } from "lucide-react";
import { RECHARTS_LIGHT_TOOLTIP, THRESHOLDS } from "../constants/config";

function getFillColors(pct) {
  if (pct === null || pct === undefined) {
    return {
      bar: "#0369A1",
      badge: "bg-slate-100 text-slate-700 border-slate-200",
      label: "Sin volumen",
    };
  }
  if (pct < THRESHOLDS.criticalLowPct) {
    return {
      bar: "#DC2626",
      badge: "bg-rose-50 text-[#B91C1C] border-rose-200",
      label: "Crítico (<25%)",
    };
  }
  if (pct >= THRESHOLDS.overflowHighPct) {
    return {
      bar: "#D97706",
      badge: "bg-amber-50 text-[#B45309] border-amber-200",
      label: "Rebose (≥95%)",
    };
  }
  return {
    bar: "#0369A1",
    badge: "bg-emerald-50 text-[#15803D] border-emerald-200",
    label: "Normal",
  };
}

export function TabExecutiveSummary({ summary, stations, onSelectStationForCharts }) {
  const represas = stations.filter((s) => s.tipo_estacion === "represa");
  const bocatomas = stations.filter((s) => s.tipo_estacion === "bocatoma");

  const kpis = [
    {
      title: "Volumen Útil Acumulado",
      value: `${(summary?.volumen_util_actual_hm3 ?? 0).toFixed(1)} Hm³`,
      subtitle: `${(summary?.porcentaje_llenado_global ?? 0).toFixed(1)}% de ${(
        summary?.vol_util_max_total_hm3 ?? 0
      ).toFixed(1)} Hm³ máx.`,
      icon: Droplets,
      tone: "bg-sky-50 text-[#0369A1] border-sky-200",
    },
    {
      title: "Estaciones Activas",
      value: `${summary?.total_estaciones ?? stations.length}`,
      subtitle: `${summary?.represas_count ?? represas.length} represas · ${
        summary?.bocatomas_count ?? bocatomas.length
      } bocatomas`,
      icon: Activity,
      tone: "bg-emerald-50 text-[#15803D] border-emerald-200",
    },
    {
      title: "Alertas Críticas (<25%)",
      value: `${(summary?.alertas_criticas ?? 0).toLocaleString("es-PE")}`,
      subtitle: `${(summary?.total_alertas ?? 0).toLocaleString("es-PE")} alertas totales (${(
        summary?.porcentaje_alertas ?? 0
      ).toFixed(1)}%)`,
      icon: AlertTriangle,
      tone: "bg-rose-50 text-[#B91C1C] border-rose-200",
    },
    {
      title: "Total Lecturas 2026",
      value: `${(summary?.total_lecturas ?? 0).toLocaleString("es-PE")}`,
      subtitle: "Sistemas Chili y Colca (SIMHEI)",
      icon: Database,
      tone: "bg-indigo-50 text-indigo-700 border-indigo-200",
    },
  ];

  const comparisonData = represas.map((r) => ({
    name: r.estacion.replace("Represa ", ""),
    sistema: r.sistema,
    porcentaje: r.last_reading?.porcentaje_llenado ?? 0,
    volumen: r.last_reading?.volumen_util_hm3 ?? 0,
    maximo: r.vol_util_max_hm3 ?? 0,
  }));

  return (
    <div className="space-y-6">
      {/* KPIs Globales */}
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {kpis.map((card) => {
          const Icon = card.icon;
          return (
            <div
              key={card.title}
              className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm"
            >
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wide text-[#475569]">
                    {card.title}
                  </p>
                  <p className="mt-2 text-2xl font-bold text-[#0F172A] tabular-nums">
                    {card.value}
                  </p>
                  <p className="mt-1 text-xs text-[#475569]">{card.subtitle}</p>
                </div>
                <div className={`rounded-lg border p-2.5 ${card.tone}`}>
                  <Icon className="h-5 w-5" />
                </div>
              </div>
            </div>
          );
        })}
      </section>

      {/* Resumen por Sistema (Chili vs Colca) */}
      {summary?.por_sistema?.length > 0 && (
        <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {summary.por_sistema.map((sys) => (
            <div
              key={sys.sistema}
              className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm"
            >
              <div className="flex items-center justify-between">
                <h3 className="text-base font-bold text-[#0F172A]">
                  Sistema {sys.sistema}
                </h3>
                <span className="rounded-full border border-sky-200 bg-sky-50 px-2.5 py-0.5 text-xs font-semibold text-[#0369A1]">
                  {sys.total_estaciones} estaciones · {sys.total_lecturas} lecturas
                </span>
              </div>
              <div className="mt-4 grid grid-cols-3 gap-3 text-center">
                <div className="rounded-lg border border-slate-100 bg-[#F8FAFC] p-2.5">
                  <p className="text-[11px] font-medium text-[#475569]">Volumen Actual</p>
                  <p className="mt-0.5 text-sm font-bold text-[#0F172A] tabular-nums">
                    {sys.volumen_util_actual_hm3.toFixed(1)} Hm³
                  </p>
                </div>
                <div className="rounded-lg border border-slate-100 bg-[#F8FAFC] p-2.5">
                  <p className="text-[11px] font-medium text-[#475569]">Llenado Actual</p>
                  <p className="mt-0.5 text-sm font-bold text-[#0369A1] tabular-nums">
                    {sys.porcentaje_llenado_actual.toFixed(1)}%
                  </p>
                </div>
                <div className="rounded-lg border border-slate-100 bg-[#F8FAFC] p-2.5">
                  <p className="text-[11px] font-medium text-[#475569]">Alertas Críticas</p>
                  <p className="mt-0.5 text-sm font-bold text-[#B91C1C] tabular-nums">
                    {sys.alertas_criticas}
                  </p>
                </div>
              </div>
            </div>
          ))}
        </section>
      )}

      {/* Tarjetas Semáforo por Represa */}
      <section className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-bold text-[#0F172A]">
              Estado Semáforo de Represas ({represas.length})
            </h2>
            <p className="text-xs text-[#475569]">
              Última lectura registrada por represa. Haz clic en una tarjeta para explorar su serie temporal.
            </p>
          </div>
          <div className="flex flex-wrap gap-2 text-xs">
            <span className="rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 font-medium text-[#15803D]">
              Normal (25%–95%)
            </span>
            <span className="rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 font-medium text-[#B45309]">
              Rebose (≥95%)
            </span>
            <span className="rounded-full border border-rose-200 bg-rose-50 px-2.5 py-0.5 font-medium text-[#B91C1C]">
              Crítico (&lt;25%)
            </span>
          </div>
        </div>

        {represas.length === 0 ? (
          <p className="py-8 text-center text-sm text-[#475569]">
            Sin represas registradas todavía. Ejecuta el simulador ESP32 para cargar lecturas 2026.
          </p>
        ) : (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
            {represas.map((st) => {
              const pct = st.last_reading?.porcentaje_llenado ?? 0;
              const style = getFillColors(pct);
              const clampedWidth = Math.max(2, Math.min(100, pct));

              return (
                <button
                  key={st.document_id}
                  type="button"
                  onClick={() => onSelectStationForCharts(st)}
                  className="rounded-xl border border-[#E2E8F0] bg-[#F8FAFC] p-4 text-left transition hover:border-[#0369A1] hover:bg-white hover:shadow-sm"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <p className="text-xs font-semibold text-[#0369A1]">{st.sistema}</p>
                      <h3 className="text-sm font-bold text-[#0F172A]">{st.estacion}</h3>
                    </div>
                    <span
                      className={`shrink-0 rounded-full border px-2 py-0.5 text-[11px] font-semibold ${style.badge}`}
                    >
                      {style.label}
                    </span>
                  </div>

                  <div className="mt-3">
                    <div className="mb-1 flex items-baseline justify-between text-xs">
                      <span className="font-semibold text-[#0F172A] tabular-nums">
                        {pct.toFixed(1)}%
                      </span>
                      <span className="text-[#475569] tabular-nums">
                        {(st.last_reading?.volumen_util_hm3 ?? 0).toFixed(2)} /{" "}
                        {(st.vol_util_max_hm3 ?? 0).toFixed(2)} Hm³
                      </span>
                    </div>
                    <div className="h-2.5 w-full overflow-hidden rounded-full bg-slate-200">
                      <div
                        className="h-full rounded-full transition-all"
                        style={{ width: `${clampedWidth}%`, backgroundColor: style.bar }}
                      />
                    </div>
                  </div>

                  <div className="mt-3 flex items-center justify-between text-[11px] text-[#475569]">
                    <span>Fecha: {st.last_reading?.fecha}</span>
                    <span>
                      Desc: {(st.last_reading?.caudal_descarga_m3s ?? 0).toFixed(2)} m³/s
                    </span>
                  </div>
                </button>
              );
            })}
          </div>
        )}
      </section>

      {/* Gráfico comparativo entre Represas */}
      <section className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
        <h2 className="mb-1 text-base font-bold text-[#0F172A]">
          Comparativa de % de Llenado por Represa (Última Lectura)
        </h2>
        <p className="mb-4 text-xs text-[#475569]">
          Líneas de referencia en umbral crítico (25%) y nivel máximo de rebose (95%).
        </p>

        {comparisonData.length === 0 ? (
          <div className="flex h-64 items-center justify-center text-sm text-[#475569]">
            Sin datos de represas para graficar.
          </div>
        ) : (
          <div className="h-72 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={comparisonData} margin={{ top: 10, right: 20, left: 0, bottom: 20 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                <XAxis
                  dataKey="name"
                  tick={{ fill: "#475569", fontSize: 11 }}
                  angle={-15}
                  textAnchor="end"
                  height={50}
                />
                <YAxis
                  domain={[0, 110]}
                  tick={{ fill: "#475569", fontSize: 11 }}
                  unit="%"
                />
                <Tooltip
                  contentStyle={RECHARTS_LIGHT_TOOLTIP}
                  formatter={(value, _name, props) => [
                    `${Number(value).toFixed(2)}% (${props.payload.volumen.toFixed(2)} / ${props.payload.maximo.toFixed(2)} Hm³)`,
                    "Llenado",
                  ]}
                />
                <ReferenceLine
                  y={THRESHOLDS.criticalLowPct}
                  stroke="#B91C1C"
                  strokeDasharray="4 4"
                  label={{ value: "Crítico 25%", fill: "#B91C1C", fontSize: 11, position: "insideTopRight" }}
                />
                <ReferenceLine
                  y={THRESHOLDS.overflowHighPct}
                  stroke="#B45309"
                  strokeDasharray="4 4"
                  label={{ value: "Rebose 95%", fill: "#B45309", fontSize: 11, position: "insideTopRight" }}
                />
                <Bar dataKey="porcentaje" radius={[6, 6, 0, 0]} isAnimationActive={false}>
                  {comparisonData.map((entry) => (
                    <Cell key={entry.name} fill={getFillColors(entry.porcentaje).bar} />
                  ))}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}
      </section>

      {/* Bocatomas del Sistema Colca */}
      {bocatomas.length > 0 && (
        <section className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
          <h2 className="mb-3 text-base font-bold text-[#0F172A]">
            Bocatomas Monitoreadas — Sistema Colca ({bocatomas.length})
          </h2>
          <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
            {bocatomas.map((st) => (
              <button
                key={st.document_id}
                type="button"
                onClick={() => onSelectStationForCharts(st)}
                className="rounded-lg border border-[#E2E8F0] bg-[#F8FAFC] p-4 text-left transition hover:border-[#0369A1] hover:bg-white"
              >
                <div className="flex items-center justify-between">
                  <span className="text-sm font-bold text-[#0F172A]">{st.estacion}</span>
                  <span className="rounded-full border border-sky-200 bg-sky-50 px-2 py-0.5 text-[11px] font-semibold text-[#0369A1]">
                    Bocatoma
                  </span>
                </div>
                <div className="mt-2 grid grid-cols-2 gap-2 text-xs text-[#475569]">
                  <div>
                    Ingreso:{" "}
                    <strong className="text-[#0F172A]">
                      {st.last_reading?.caudal_ingreso_m3s != null
                        ? `${st.last_reading.caudal_ingreso_m3s.toFixed(2)} m³/s`
                        : "—"}
                    </strong>
                  </div>
                  <div>
                    Descarga:{" "}
                    <strong className="text-[#0F172A]">
                      {st.last_reading?.caudal_descarga_m3s != null
                        ? `${st.last_reading.caudal_descarga_m3s.toFixed(2)} m³/s`
                        : "—"}
                    </strong>
                  </div>
                </div>
                <p className="mt-1.5 text-[11px] text-[#475569]">
                  Última fecha: {st.last_reading?.fecha}
                </p>
              </button>
            ))}
          </div>
        </section>
      )}
    </div>
  );
}
