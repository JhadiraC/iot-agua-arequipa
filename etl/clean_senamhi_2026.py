"""Limpia y consolida los 9 archivos Excel oficiales de SENAMHI en data/raw/senamhi/.

Reglas oficiales implementadas (cero datos inventados):
1. Lectura de cada .xlsx desde hoja 'REPORTE' con skiprows=5 (encabezados en fila 6).
2. Parseo estricto de FECHA con formato '%d/%m/%Y' -> 'YYYY-MM-DD'.
3. Limpieza de tokens oficiales SENAMHI:
   - 'S/D' -> NaN en todas las columnas numericas.
   - 'T' (trazas < 0.1 mm) -> TRACE_PRECIP_MM = 0.05 unicamente en precipitacion.
4. Deteccion automatica de formato:
   - Diarios (CO, ECO, MAP — sin columna HORA):
     TEMPERATURA MÁXIMA (°C), TEMPERATURA MÍNIMA (°C), PRECIPITACIÓN (MM/DÍA), HUMEDAD RELATIVA (%)
   - Horarios (EMA, EAMA — con columna HORA):
     agrupacion diaria por fecha con max(temp), min(temp), sum(precip, min_count=1), mean(humedad).
5. Resolucion por prioridad (combine_first en orden de lista) segun etl/senamhi_mapping.json.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_SENAMHI_DIR = PROJECT_ROOT / "data" / "raw" / "senamhi"
MAPPING_PATH = Path(__file__).resolve().parent / "senamhi_mapping.json"
OUTPUT_CSV = PROJECT_ROOT / "data" / "processed" / "senamhi_2026.csv"

# Convencion hidrologica oficial: traza ('T' < 0.1 mm) = 0.05 mm
TRACE_PRECIP_MM = 0.05

METRIC_COLS = [
    "senamhi_precip_mm",
    "senamhi_tmax_c",
    "senamhi_tmin_c",
    "senamhi_rh_pct",
]
OUTPUT_COLUMNS = ["fecha", "station_id", *METRIC_COLS]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="ETL oficial SENAMHI (hoja REPORTE) -> data/processed/senamhi_2026.csv."
    )
    parser.add_argument("--raw-dir", type=Path, default=RAW_SENAMHI_DIR)
    parser.add_argument("--mapping", type=Path, default=MAPPING_PATH)
    parser.add_argument("--output", type=Path, default=OUTPUT_CSV)
    return parser.parse_args()


def _clean_series(series: pd.Series, allow_trace: bool = False) -> pd.Series:
    """Convierte 'S/D' a NaN y opcionalmente 'T' a TRACE_PRECIP_MM=0.05."""
    def _parse(val: Any) -> float:
        if val is None or (isinstance(val, float) and np.isnan(val)):
            return np.nan
        if isinstance(val, (int, float, np.number)):
            return float(val)
        txt = str(val).strip().upper()
        if txt in ("", "S/D", "SD", "S.D.", "-", "--", "NAN", "NONE"):
            return np.nan
        if allow_trace and txt == "T":
            return TRACE_PRECIP_MM
        txt = txt.replace(",", ".")
        try:
            return float(txt)
        except ValueError:
            return np.nan

    return series.map(_parse).astype("float64")


def load_senamhi_excel(path: Path) -> pd.DataFrame:
    """Lee un Excel SENAMHI (diario u horario) y devuelve DataFrame indexado por fecha YYYY-MM-DD."""
    df = pd.read_excel(path, sheet_name="REPORTE", skiprows=5)
    df.columns = [str(c).strip() for c in df.columns]

    if "FECHA" not in df.columns:
        raise ValueError(f"{path.name}: no se encontro columna 'FECHA' en hoja REPORTE (skiprows=5).")

    parsed_dates = pd.to_datetime(
        df["FECHA"].astype(str).str.strip(),
        format="%d/%m/%Y",
        errors="coerce",
    )
    df = df.loc[parsed_dates.notna()].copy()
    df["fecha"] = parsed_dates.loc[parsed_dates.notna()].dt.strftime("%Y-%m-%d")

    is_hourly = "HORA" in df.columns
    if is_hourly:
        temp = _clean_series(df["TEMPERATURA (°C)"], allow_trace=False)
        precip = _clean_series(df["PRECIPITACIÓN (MM/H)"], allow_trace=True)
        rh = _clean_series(df["HUMEDAD (%)"], allow_trace=False)

        work = pd.DataFrame(
            {
                "fecha": df["fecha"].values,
                "temp": temp.values,
                "precip": precip.values,
                "rh": rh.values,
            }
        )
        grouped = work.groupby("fecha", sort=True)
        daily = pd.DataFrame(
            {
                "senamhi_precip_mm": grouped["precip"].sum(min_count=1),
                "senamhi_tmax_c": grouped["temp"].max(),
                "senamhi_tmin_c": grouped["temp"].min(),
                "senamhi_rh_pct": grouped["rh"].mean(),
            }
        )
        mode_tag = "HORARIO (EMA/EAMA)"
    else:
        daily = pd.DataFrame(
            {
                "fecha": df["fecha"].values,
                "senamhi_precip_mm": _clean_series(df["PRECIPITACIÓN (MM/DÍA)"], allow_trace=True).values,
                "senamhi_tmax_c": _clean_series(df["TEMPERATURA MÁXIMA (°C)"], allow_trace=False).values,
                "senamhi_tmin_c": _clean_series(df["TEMPERATURA MÍNIMA (°C)"], allow_trace=False).values,
                "senamhi_rh_pct": _clean_series(df["HUMEDAD RELATIVA (%)"], allow_trace=False).values,
            }
        )
        daily = daily.drop_duplicates(subset=["fecha"], keep="last").set_index("fecha").sort_index()
        mode_tag = "DIARIO (CO/ECO/MAP)"

    daily = daily.round(2)
    valid_precip = int(daily["senamhi_precip_mm"].notna().sum())
    valid_tmax = int(daily["senamhi_tmax_c"].notna().sum())
    print(
        f"  [SENAMHI] {path.name:34s} | {mode_tag:20s} | "
        f"{len(daily):3d} dias (precip={valid_precip:3d}, tmax={valid_tmax:3d})"
    )
    return daily


def main() -> None:
    args = parse_args()
    mapping_doc = json.loads(args.mapping.read_text(encoding="utf-8"))
    station_priority: dict[str, list[str]] = mapping_doc.get("station_priority", {})

    args.raw_dir.mkdir(parents=True, exist_ok=True)
    xlsx_files = sorted(args.raw_dir.glob("*.xlsx"))
    if not xlsx_files:
        empty_df = pd.DataFrame(columns=OUTPUT_COLUMNS)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        empty_df.to_csv(args.output, index=False, encoding="utf-8")
        print(
            f"[SENAMHI] AVISO: No se encontraron archivos .xlsx en {args.raw_dir}. "
            f"Se genero {args.output} vacio con encabezados validos."
        )
        return

    print(f"[SENAMHI] Leyendo {len(xlsx_files)} archivos oficiales desde {args.raw_dir}...")
    cache: dict[str, pd.DataFrame] = {}
    for fpath in xlsx_files:
        cache[fpath.name] = load_senamhi_excel(fpath)

    frames: list[pd.DataFrame] = []
    for station_id, file_order in station_priority.items():
        combined: pd.DataFrame | None = None
        used_files: list[str] = []
        for fname in file_order:
            src_df = cache.get(fname)
            if src_df is None:
                continue
            used_files.append(fname)
            if combined is None:
                combined = src_df.copy()
            else:
                combined = combined.combine_first(src_df)

        if combined is None or combined.empty:
            continue

        # Mantener solo dias que tengan al menos una metrica no nula
        combined = combined.dropna(how="all", subset=METRIC_COLS).copy()
        combined = combined.reset_index()
        combined["station_id"] = station_id
        frames.append(combined[OUTPUT_COLUMNS])
        print(
            f"  [MAPEO] {station_id:22s} <- {' > '.join(used_files)} "
            f"({len(combined)} dias utiles)"
        )

    out_df = (
        pd.concat(frames, ignore_index=True)
        .sort_values(["fecha", "station_id"])
        .reset_index(drop=True)
        if frames
        else pd.DataFrame(columns=OUTPUT_COLUMNS)
    )

    args.output.parent.mkdir(parents=True, exist_ok=True)
    out_df.to_csv(args.output, index=False, encoding="utf-8")
    print(f"[SENAMHI] Exportado: {args.output} ({len(out_df):,} filas)")


if __name__ == "__main__":
    main()
