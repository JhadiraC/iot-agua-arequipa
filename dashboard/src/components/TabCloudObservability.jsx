import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { CheckCircle2, Clock, Gauge, Server } from "lucide-react";
import { RECHARTS_LIGHT_TOOLTIP } from "../constants/config";

export function TabCloudObservability({ health, cloudMetrics }) {
  const m = cloudMetrics || {};
  const isOnline = health?.status === "ok";

  const cards = [
    {
      title: "Estado del Backend",
      value: isOnline ? "Online" : "Sin conexión",
      subtitle: `Modo: ${health?.storage_mode || m.storage_mode || "—"}`,
      icon: Server,
      tone: isOnline
        ? "border-emerald-200 bg-emerald-50 text-[#15803D]"
        : "border-rose-200 bg-rose-50 text-[#B91C1C]",
    },
    {
      title: "Disponibilidad (SRE)",
      value: `${Number(m.availability_percentage ?? 100).toFixed(2)}%`,
      subtitle: `5xx: ${m.server_errors_5xx ?? 0} · 4xx: ${m.client_errors_4xx ?? 0}`,
      icon: CheckCircle2,
      tone: "border-sky-200 bg-sky-50 text-[#0369A1]",
    },
    {
      title: "Latencia Promedio / p95",
      value: `${Number(m.avg_latency_ms ?? 0).toFixed(1)} ms`,
      subtitle: `p50: ${Number(m.p50_latency_ms ?? 0).toFixed(1)} ms · p95: ${Number(
        m.p95_latency_ms ?? 0
      ).toFixed(1)} ms`,
      icon: Gauge,
      tone: "border-indigo-200 bg-indigo-50 text-indigo-700",
    },
    {
      title: "Peticiones Totales",
      value: `${Number(m.total_requests ?? 0).toLocaleString("es-PE")}`,
      subtitle: `Uptime: ${Number(m.uptime_seconds ?? 0).toFixed(0)} s`,
      icon: Clock,
      tone: "border-amber-200 bg-amber-50 text-[#B45309]",
    },
  ];

  const endpoints = m.by_endpoint || [];

  return (
    <div className="space-y-6">
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {cards.map((card) => {
          const Icon = card.icon;
          return (
            <div
              key={card.title}
              className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm"
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <p className="text-xs font-semibold uppercase text-[#475569]">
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

      <section className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
        <h2 className="mb-1 text-base font-bold text-[#0F172A]">
          Latencia Promedio por Endpoint (ms)
        </h2>
        <p className="mb-4 text-xs text-[#475569]">
          Métricas recolectadas en vivo por el middleware HTTP de FastAPI (`GET /api/v1/cloud-metrics`)
        </p>

        {endpoints.length === 0 ? (
          <p className="py-6 text-center text-sm text-[#475569]">
            Aún no hay métricas registradas por endpoint.
          </p>
        ) : (
          <>
            <div className="mb-5 h-60 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={endpoints} margin={{ top: 8, right: 20, left: 0, bottom: 24 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#E2E8F0" />
                  <XAxis
                    dataKey="endpoint"
                    tick={{ fill: "#475569", fontSize: 10 }}
                    angle={-15}
                    textAnchor="end"
                    height={55}
                  />
                  <YAxis tick={{ fill: "#475569", fontSize: 11 }} unit=" ms" />
                  <Tooltip contentStyle={RECHARTS_LIGHT_TOOLTIP} />
                  <Bar
                    dataKey="avg_latency_ms"
                    name="Latencia Promedio (ms)"
                    fill="#0369A1"
                    radius={[6, 6, 0, 0]}
                    isAnimationActive={false}
                  />
                </BarChart>
              </ResponsiveContainer>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-xs font-semibold uppercase text-[#475569]">
                  <tr>
                    <th className="px-3 py-2.5">Endpoint</th>
                    <th className="px-3 py-2.5 text-right">Peticiones</th>
                    <th className="px-3 py-2.5 text-right">Errores (4xx/5xx)</th>
                    <th className="px-3 py-2.5 text-right">Latencia Prom. (ms)</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#E2E8F0]">
                  {endpoints.map((ep) => (
                    <tr key={ep.endpoint} className="hover:bg-[#F8FAFC]">
                      <td className="px-3 py-2 font-mono text-xs font-semibold text-[#0F172A]">
                        {ep.endpoint}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums text-[#0F172A]">
                        {ep.requests}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums text-[#B91C1C]">
                        {ep.errors}
                      </td>
                      <td className="px-3 py-2 text-right tabular-nums text-[#0369A1]">
                        {ep.avg_latency_ms.toFixed(2)} ms
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </section>
    </div>
  );
}
