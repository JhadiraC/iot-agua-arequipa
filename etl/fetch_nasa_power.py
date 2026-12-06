"""Descarga datos diarios reales de NASA POWER API para las 11 estaciones AUTODEMA 2026.

Endpoint oficial:
    https://power.larc.nasa.gov/api/temporal/daily/point

Comunidad: AG (Agroclimatology)
Parametros: PRECTOTCORR, T2M, T2M_MAX, T2M_MIN, RH2M, ALLSKY_SFC_SW_DWN
Salida: data/processed/nasa_power_2026.csv
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

import pandas as pd

PROJECT_ROOT = Path(__file__).resolve().parent.parent
COORDS_PATH = Path(__file__).resolve().parent / "station_coordinates.json"
OUTPUT_CSV = PROJECT_ROOT / "data" / "processed" / "nasa_power_2026.csv"

NASA_POWER_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
NASA_PARAMS = [
    "PRECTOTCORR",
    "T2M",
    "T2M_MAX",
    "T2M_MIN",
    "RH2M",
    "ALLSKY_SFC_SW_DWN",
]
SENTINEL_MISSING = -999.0

OUTPUT_COLUMNS = [
    "fecha",
    "station_id",
    "nasa_precip_mm",
    "nasa_temp_c",
    "nasa_tmax_c",
    "nasa_tmin_c",
    "nasa_rh_pct",
    "nasa_rad_mj_m2",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Consulta NASA POWER API diaria para las estaciones AUTODEMA (Chili y Colca)."
    )
    parser.add_argument(
        "--start",
        default="20260101",
        help="Fecha inicial YYYYMMDD (default: 20260101).",
    )
    parser.add_argument(
        "--end",
        default="20261203",
        help="Fecha final YYYYMMDD (default: 20261203).",
    )
    parser.add_argument(
        "--coords",
        type=Path,
        default=COORDS_PATH,
        help="Ruta a station_coordinates.json.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=OUTPUT_CSV,
        help="Ruta del CSV de salida (default: data/processed/nasa_power_2026.csv).",
    )
    parser.add_argument(
        "--pause",
        type=float,
        default=0.5,
        help="Pausa en segundos entre estaciones para respetar rate limits (default: 0.5).",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="Reintentos ante timeouts o errores transitorios (default: 3).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=30.0,
        help="Timeout HTTP en segundos por peticion (default: 30.0).",
    )
    return parser.parse_args()


def _clean_nasa_value(val: Any) -> Any:
    if val is None:
        return pd.NA
    try:
        num = float(val)
    except (TypeError, ValueError):
        return pd.NA
    if num <= SENTINEL_MISSING + 1e-6:
        return pd.NA
    return round(num, 3)


def fetch_station_nasa(
    station: dict[str, Any],
    start: str,
    end: str,
    retries: int = 3,
    timeout: float = 30.0,
) -> list[dict[str, Any]]:
    query = urllib_parse.urlencode(
        {
            "parameters": ",".join(NASA_PARAMS),
            "community": "AG",
            "longitude": station["lon"],
            "latitude": station["lat"],
            "start": start,
            "end": end,
            "format": "JSON",
        }
    )
    url = f"{NASA_POWER_URL}?{query}"
    req = urllib_request.Request(
        url,
        headers={"User-Agent": "iot-agua-arequipa/2.2 (UTP Servicios Cloud)"},
    )

    last_exc: Exception | None = None
    payload: dict[str, Any] | None = None
    for attempt in range(1, retries + 1):
        try:
            with urllib_request.urlopen(req, timeout=timeout) as resp:
                payload = json.loads(resp.read().decode("utf-8"))
            break
        except (urllib_error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(1.5 * attempt)

    if payload is None:
        raise RuntimeError(
            f"Fallo al consultar NASA POWER para {station['station_id']}: {last_exc}"
        )

    param_block = payload.get("properties", {}).get("parameter", {})
    all_dates = sorted(
        {
            d
            for p_name in NASA_PARAMS
            for d in param_block.get(p_name, {}).keys()
            if len(d) == 8 and d.isdigit()
        }
    )

    rows: list[dict[str, Any]] = []
    for yyyymmdd in all_dates:
        fecha_iso = f"{yyyymmdd[:4]}-{yyyymmdd[4:6]}-{yyyymmdd[6:8]}"
        rows.append(
            {
                "fecha": fecha_iso,
                "station_id": station["station_id"],
                "nasa_precip_mm": _clean_nasa_value(param_block.get("PRECTOTCORR", {}).get(yyyymmdd)),
                "nasa_temp_c": _clean_nasa_value(param_block.get("T2M", {}).get(yyyymmdd)),
                "nasa_tmax_c": _clean_nasa_value(param_block.get("T2M_MAX", {}).get(yyyymmdd)),
                "nasa_tmin_c": _clean_nasa_value(param_block.get("T2M_MIN", {}).get(yyyymmdd)),
                "nasa_rh_pct": _clean_nasa_value(param_block.get("RH2M", {}).get(yyyymmdd)),
                "nasa_rad_mj_m2": _clean_nasa_value(param_block.get("ALLSKY_SFC_SW_DWN", {}).get(yyyymmdd)),
            }
        )
    return rows


def main() -> None:
    args = parse_args()
    coords_data = json.loads(args.coords.read_text(encoding="utf-8"))
    stations = coords_data["stations"]

    all_rows: list[dict[str, Any]] = []
    failed_stations: list[str] = []

    print(f"[NASA POWER] Consultando {len(stations)} estaciones ({args.start} -> {args.end})...")
    for idx, st in enumerate(stations, start=1):
        try:
            st_rows = fetch_station_nasa(
                station=st,
                start=args.start,
                end=args.end,
                retries=args.retries,
                timeout=args.timeout,
            )
            all_rows.extend(st_rows)
            valid_precip = sum(1 for r in st_rows if pd.notna(r["nasa_precip_mm"]))
            ver_tag = "VERIFICADA" if st.get("verified") else "PENDIENTE VERIF."
            print(
                f"  [{idx:02d}/{len(stations):02d}] {st['station_id']:22s} "
                f"({st['lat']:.4f}, {st['lon']:.4f}) [{ver_tag}] -> "
                f"{len(st_rows)} dias ({valid_precip} con PRECTOTCORR valido)"
            )
        except Exception as exc:  # noqa: BLE001
            failed_stations.append(st["station_id"])
            print(f"  [ERROR] {st['station_id']}: {exc}")
        if idx < len(stations) and args.pause > 0:
            time.sleep(args.pause)

    df = pd.DataFrame(all_rows, columns=OUTPUT_COLUMNS)
    if not df.empty:
        df = df.sort_values(["fecha", "station_id"]).reset_index(drop=True)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(args.output, index=False, encoding="utf-8")
    print(f"[NASA POWER] Exportado: {args.output} ({len(df)} filas)")
    if failed_stations:
        print(f"[NASA POWER] AVISO: Estaciones con error: {', '.join(failed_stations)}")


if __name__ == "__main__":
    main()
