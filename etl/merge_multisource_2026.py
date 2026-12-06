"""Combina la base maestra AUTODEMA 2026 con NASA POWER y SENAMHI mediante LEFT JOIN.

Preserva exactamente las 3,681 filas limpias de data/processed/autodema_2026_all_stations.csv
y genera:
- data/processed/multisource_2026_all_stations.csv
- data/processed/multisource_report.json
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"

AUTODEMA_CSV = PROCESSED_DIR / "autodema_2026_all_stations.csv"
NASA_CSV = PROCESSED_DIR / "nasa_power_2026.csv"
SENAMHI_CSV = PROCESSED_DIR / "senamhi_2026.csv"
OUTPUT_CSV = PROCESSED_DIR / "multisource_2026_all_stations.csv"
REPORT_JSON = PROCESSED_DIR / "multisource_report.json"

NASA_COLS = [
    "nasa_precip_mm",
    "nasa_temp_c",
    "nasa_tmax_c",
    "nasa_tmin_c",
    "nasa_rh_pct",
    "nasa_rad_mj_m2",
]
SENAMHI_COLS = [
    "senamhi_precip_mm",
    "senamhi_tmax_c",
    "senamhi_tmin_c",
]


def _coverage_pct(df: pd.DataFrame, cols: list[str]) -> float:
    if df.empty or not cols:
        return 0.0
    present = df[cols].notna().any(axis=1).sum()
    return round((int(present) / len(df)) * 100.0, 2)


def main() -> None:
    if not AUTODEMA_CSV.exists():
        raise FileNotFoundError(f"No existe la tabla maestra AUTODEMA: {AUTODEMA_CSV}")

    master = pd.read_csv(AUTODEMA_CSV, encoding="utf-8-sig")
    master_rows = len(master)

    # LEFT JOIN contra NASA POWER
    if NASA_CSV.exists():
        nasa_df = pd.read_csv(NASA_CSV, encoding="utf-8-sig")
        if not nasa_df.empty:
            nasa_df = nasa_df.drop_duplicates(subset=["fecha", "station_id"], keep="last")
            merged = master.merge(
                nasa_df[["fecha", "station_id", *NASA_COLS]],
                on=["fecha", "station_id"],
                how="left",
            )
        else:
            merged = master.copy()
            for col in NASA_COLS:
                merged[col] = pd.NA
    else:
        merged = master.copy()
        for col in NASA_COLS:
            merged[col] = pd.NA

    # LEFT JOIN contra SENAMHI
    if SENAMHI_CSV.exists():
        senamhi_df = pd.read_csv(SENAMHI_CSV, encoding="utf-8-sig")
        if not senamhi_df.empty:
            senamhi_df = senamhi_df.drop_duplicates(subset=["fecha", "station_id"], keep="last")
            merged = merged.merge(
                senamhi_df[["fecha", "station_id", *SENAMHI_COLS]],
                on=["fecha", "station_id"],
                how="left",
            )
        else:
            for col in SENAMHI_COLS:
                merged[col] = pd.NA
    else:
        for col in SENAMHI_COLS:
            merged[col] = pd.NA

    assert len(merged) == master_rows, (
        f"Integridad violada: master={master_rows}, merged={len(merged)}"
    )

    merged.to_csv(OUTPUT_CSV, index=False, encoding="utf-8")

    # Cobertura detallada por fuente y por estacion
    nasa_rows_with_data = int(merged[NASA_COLS].notna().any(axis=1).sum())
    senamhi_rows_with_data = int(merged[SENAMHI_COLS].notna().any(axis=1).sum())

    per_station = []
    for st_id, grp in merged.groupby("station_id", sort=True):
        per_station.append(
            {
                "station_id": st_id,
                "sistema": str(grp["sistema"].iloc[0]),
                "filas_autodema": int(len(grp)),
                "cobertura_nasa_pct": _coverage_pct(grp, NASA_COLS),
                "cobertura_senamhi_pct": _coverage_pct(grp, SENAMHI_COLS),
            }
        )

    per_system = {}
    for sys_name, grp in merged.groupby("sistema", sort=True):
        per_system[str(sys_name)] = {
            "filas_autodema": int(len(grp)),
            "cobertura_nasa_pct": _coverage_pct(grp, NASA_COLS),
            "cobertura_senamhi_pct": _coverage_pct(grp, SENAMHI_COLS),
        }

    # Auditoria rapida de alerta DISCREPANCIA_PLUVIOMETRO (AUTODEMA == 0.0 vs NASA/SENAMHI >= 15.0)
    disc_mask = (merged["precipitacion_mm"] == 0.0) & (
        (merged["nasa_precip_mm"] >= 15.0) | (merged["senamhi_precip_mm"] >= 15.0)
    )
    discrepancy_rows = merged.loc[
        disc_mask,
        ["fecha", "sistema", "station_id", "precipitacion_mm", "nasa_precip_mm", "senamhi_precip_mm"],
    ]

    report = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "master_source": "SIMHEI - AUTODEMA 2026",
        "filas_totales_maestra": master_rows,
        "cobertura_por_fuente": {
            "autodema": {
                "filas_con_datos": master_rows,
                "porcentaje_cobertura": 100.0,
            },
            "nasa_power": {
                "filas_con_datos": nasa_rows_with_data,
                "porcentaje_cobertura": _coverage_pct(merged, NASA_COLS),
                "columnas": NASA_COLS,
            },
            "senamhi": {
                "filas_con_datos": senamhi_rows_with_data,
                "porcentaje_cobertura": _coverage_pct(merged, SENAMHI_COLS),
                "columnas": SENAMHI_COLS,
                "estado": (
                    "Con datos reales cargados"
                    if senamhi_rows_with_data > 0
                    else "Sin archivos en data/raw/senamhi/ (pipeline listo para ingesta real)"
                ),
            },
        },
        "cobertura_por_sistema": per_system,
        "cobertura_por_estacion": per_station,
        "discrepancias_pluviometro": {
            "total": int(len(discrepancy_rows)),
            "por_nasa": int(((merged["precipitacion_mm"] == 0.0) & (merged["nasa_precip_mm"] >= 15.0)).sum()),
            "por_senamhi": int(((merged["precipitacion_mm"] == 0.0) & (merged["senamhi_precip_mm"] >= 15.0)).sum()),
            "ejemplos": [
                {
                    "fecha": str(r["fecha"]),
                    "station_id": str(r["station_id"]),
                    "autodema_mm": float(r["precipitacion_mm"]),
                    "nasa_mm": None if pd.isna(r["nasa_precip_mm"]) else float(r["nasa_precip_mm"]),
                    "senamhi_mm": None if pd.isna(r["senamhi_precip_mm"]) else float(r["senamhi_precip_mm"]),
                }
                for _, r in discrepancy_rows.head(10).iterrows()
            ],
        },
        "outputs": {
            "multisource_csv": str(OUTPUT_CSV.relative_to(PROJECT_ROOT)).replace("\\", "/"),
            "report_json": str(REPORT_JSON.relative_to(PROJECT_ROOT)).replace("\\", "/"),
        },
    }

    REPORT_JSON.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"[MERGE] Exportado: {OUTPUT_CSV} ({len(merged)} filas preservadas)")
    print(
        f"[MERGE] Cobertura -> AUTODEMA: 100.0% | "
        f"NASA POWER: {report['cobertura_por_fuente']['nasa_power']['porcentaje_cobertura']}% | "
        f"SENAMHI: {report['cobertura_por_fuente']['senamhi']['porcentaje_cobertura']}%"
    )


if __name__ == "__main__":
    main()
