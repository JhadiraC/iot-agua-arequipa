import { useState } from "react";
import { ShieldCheck } from "lucide-react";

export function TabDataQuality({ anomaliesData }) {
  const [sourceFilter, setSourceFilter] = useState("all");
  const items = anomaliesData?.anomalies || [];

  const filtered = items.filter((item) => {
    if (sourceFilter === "all") return true;
    return item.source === sourceFilter;
  });

  return (
    <div className="space-y-6">
      <section className="grid grid-cols-1 gap-4 sm:grid-cols-3">
        <div className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
          <p className="text-xs font-semibold uppercase text-[#475569]">
            Total Anomalías Auditadas
          </p>
          <p className="mt-2 text-3xl font-bold text-[#0F172A] tabular-nums">
            {anomaliesData?.total_anomalies ?? 0}
          </p>
          <p className="mt-1 text-xs text-[#475569]">
            Separadas sin sobrescribir ni inventar valores
          </p>
        </div>
        <div className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
          <p className="text-xs font-semibold uppercase text-[#475569]">
            Detectadas en ETL (Excel AUTODEMA)
          </p>
          <p className="mt-2 text-3xl font-bold text-[#B45309] tabular-nums">
            {anomaliesData?.etl_anomalies_count ?? 0}
          </p>
          <p className="mt-1 text-xs text-[#475569]">
            Fuente: data/processed/anomalies_2026.csv
          </p>
        </div>
        <div className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
          <p className="text-xs font-semibold uppercase text-[#475569]">
            Rechazadas en Vivo (HTTP 422)
          </p>
          <p className="mt-2 text-3xl font-bold text-[#B91C1C] tabular-nums">
            {anomaliesData?.live_anomalies_count ?? 0}
          </p>
          <p className="mt-1 text-xs text-[#475569]">
            Bloqueadas en tiempo real por Pydantic v2
          </p>
        </div>
      </section>

      <section className="rounded-xl border border-[#E2E8F0] bg-white p-5 shadow-sm">
        <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-5 w-5 text-[#0369A1]" />
            <div>
              <h2 className="text-base font-bold text-[#0F172A]">
                Registro Auditable de Errores de Digitación y Anomalías Físicas
              </h2>
              <p className="text-xs text-[#475569]">
                Evidencia de control de calidad frente a los archivos crudos del portal SIMHEI – AUTODEMA
              </p>
            </div>
          </div>

          <div className="flex gap-1.5">
            {[
              { id: "all", label: `Todas (${items.length})` },
              { id: "etl", label: `ETL (${anomaliesData?.etl_anomalies_count ?? 0})` },
              { id: "live_api", label: `API 422 (${anomaliesData?.live_anomalies_count ?? 0})` },
            ].map((btn) => (
              <button
                key={btn.id}
                type="button"
                onClick={() => setSourceFilter(btn.id)}
                className={`rounded-lg border px-3 py-1.5 text-xs font-semibold transition ${
                  sourceFilter === btn.id
                    ? "border-[#0369A1] bg-[#0369A1] text-white"
                    : "border-[#CBD5E1] bg-white text-[#475569] hover:border-[#0369A1]"
                }`}
              >
                {btn.label}
              </button>
            ))}
          </div>
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-[#E2E8F0] bg-[#F8FAFC] text-xs font-semibold uppercase text-[#475569]">
              <tr>
                <th className="px-3 py-2.5">Origen</th>
                <th className="px-3 py-2.5">Archivo / Fecha</th>
                <th className="px-3 py-2.5">Estación</th>
                <th className="px-3 py-2.5 text-right">Nivel (m.s.n.m.)</th>
                <th className="px-3 py-2.5 text-right">Volumen (Hm³)</th>
                <th className="px-3 py-2.5">Motivo de Anomalía</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[#E2E8F0]">
              {filtered.map((row, idx) => (
                <tr key={`${row.source}-${row.station_id}-${row.fecha}-${idx}`} className="hover:bg-[#F8FAFC]">
                  <td className="px-3 py-2">
                    <span
                      className={`inline-flex rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                        row.source === "live_api"
                          ? "border-rose-200 bg-rose-50 text-[#B91C1C]"
                          : "border-amber-200 bg-amber-50 text-[#B45309]"
                      }`}
                    >
                      {row.source === "live_api" ? "API 422" : "ETL 2026"}
                    </span>
                  </td>
                  <td className="px-3 py-2 font-mono text-xs text-[#475569]">
                    <div>{row.fecha || "—"}</div>
                    <div className="text-[11px] text-slate-400">
                      {row.archivo_origen
                        ? `${row.archivo_origen} (F${row.fila_excel})`
                        : row.detected_at?.slice(0, 19).replace("T", " ")}
                    </div>
                  </td>
                  <td className="px-3 py-2">
                    <div className="font-semibold text-[#0F172A]">
                      {row.estacion || row.station_id || "—"}
                    </div>
                    <div className="text-xs text-[#0369A1]">{row.sistema || "—"}</div>
                  </td>
                  <td className="px-3 py-2 text-right font-mono text-xs text-[#0F172A]">
                    {row.nivel_embalse_msnm != null ? row.nivel_embalse_msnm : "—"}
                  </td>
                  <td className="px-3 py-2 text-right font-mono text-xs text-[#0F172A]">
                    {row.volumen_util_hm3 != null ? row.volumen_util_hm3 : "—"}
                  </td>
                  <td className="px-3 py-2 text-xs text-[#B91C1C]">
                    {row.motivo_anomalia}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
