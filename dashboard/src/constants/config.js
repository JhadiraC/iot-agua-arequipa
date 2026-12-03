export const SISTEMAS = ["Todos", "Chili", "Colca"];

export const TIPOS_ESTACION = [
  { value: "Todas", label: "Todas (Represas y Bocatomas)" },
  { value: "represa", label: "Solo Represas (8)" },
  { value: "bocatoma", label: "Solo Bocatomas (3)" },
];

export const THRESHOLDS = {
  criticalLowPct: 25.0,
  overflowHighPct: 95.0,
  highPrecipMm: 15.0,
};

export const DEMAND_PRESETS = [0, 25, 50, 100];

export const POLL_INTERVALS = [
  { label: "Manual (recomendado)", ms: 0 },
  { label: "Cada 30 s", ms: 30000 },
  { label: "Cada 60 s", ms: 60000 },
];

export const RECHARTS_LIGHT_TOOLTIP = {
  backgroundColor: "#FFFFFF",
  borderColor: "#CBD5E1",
  borderRadius: "8px",
  color: "#0F172A",
  fontSize: "12px",
  boxShadow: "0 4px 12px rgba(15, 23, 42, 0.08)",
};
