"""ETL dinamico de reportes diarios SIMHEI - AUTODEMA 2026 (Sistemas Chili y Colca).

Procesa todos los archivos .xlsx en data/raw/ (hoja 'Reporte') y genera en data/processed/:
  1. autodema_2026_all_stations.csv  (todas las lecturas limpias 2026, formato largo)
  2. autodema_2026_represas.csv      (solo las 8 represas: 7 Chili + Condoroma Colca)
  3. anomalies_2026.csv              (errores fisicos y de digitacion detectados sin sobrescribir)
  4. etl_report.json                 (resumen auditable: archivos, fechas, conteos, alertas y anomalias)
"""

from __future__ import annotations

import csv
import json
import re
import statistics
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import openpyxl

PROJECT_ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = PROJECT_ROOT / "data" / "raw"
PROCESSED_DIR = PROJECT_ROOT / "data" / "processed"

# Umbrales de alertas tempranas (consistentes con backend/app/alerts.py)
CRITICAL_LOW_FILL_PCT: float = 25.0
HIGH_OVERFLOW_FILL_PCT: float = 95.0
HIGH_PRECIPITATION_MM: float = 15.0

# Umbrales de auditoria fisica / digitacion
ELEVATION_MEDIAN_DEVIATION_M: float = 500.0
MAX_SURCHARGE_RATIO: float = 1.20  # >120% de capacidad max -> error de digitacion

OUTPUT_COLUMNS = [
    "fecha",
    "sistema",
    "station_id",
    "estacion",
    "tipo_estacion",
    "vol_util_max_hm3",
    "nivel_embalse_msnm",
    "volumen_util_hm3",
    "porcentaje_llenado",
    "caudal_ingreso_m3s",
    "caudal_descarga_m3s",
    "precipitacion_mm",
    "evaporacion_mm",
]

ANOMALY_COLUMNS = [
    "archivo_origen",
    "fila_excel",
    "fecha",
    "sistema",
    "station_id",
    "estacion",
    "tipo_estacion",
    "vol_util_max_hm3",
    "nivel_embalse_msnm",
    "volumen_util_hm3",
    "caudal_ingreso_m3s",
    "caudal_descarga_m3s",
    "precipitacion_mm",
    "evaporacion_mm",
    "motivo_anomalia",
]

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}")
VOL_MAX_RE = re.compile(r"Vol\.?\s*Util\s*Max\s*([0-9]+(?:[.,][0-9]+)?)\s*Hm3", re.IGNORECASE)


def normalize_text(value: Any) -> str:
    """Elimina saltos de linea, espacios duplicados y errores tipograficos como '?'."""
    if value is None:
        return ""
    text = str(value).replace("\r", " ").replace("\n", " ")
    text = text.replace("?", "")
    return re.sub(r"\s+", " ", text).strip()


def strip_accents(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def to_float(value: Any) -> float | None:
    """Convierte celda a float; devuelve None para vacios o guiones '-'."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text or text in {"-", "--", "N/A", "NA", "null", "None"}:
        return None
    return float(text.replace(",", "."))


def build_station_metadata(sistema: str, raw_header: str) -> tuple[str, str, str, float | None]:
    """Extrae (station_id, estacion_limpia, tipo_estacion, vol_util_max_hm3) desde fila 8."""
    cleaned = normalize_text(raw_header)
    vol_match = VOL_MAX_RE.search(cleaned)
    vol_max = float(vol_match.group(1).replace(",", ".")) if vol_match else None

    # Nombre limpio antes de 'Vol. Util Max'
    name_part = VOL_MAX_RE.split(cleaned)[0].strip(" -:")
    name_part = re.sub(r"^Rep\.\s*", "Represa ", name_part, flags=re.IGNORECASE)

    tipo = "bocatoma" if "bocatoma" in name_part.lower() else "represa"

    # Generar station_id limpio (ej: CHILI-EL-PANE, COLCA-CONDOROMA, COLCA-TUTI)
    slug_base = re.sub(
        r"^(represa|bocatoma)\s+", "", strip_accents(name_part), flags=re.IGNORECASE
    )
    slug = re.sub(r"[^A-Za-z0-9]+", "-", slug_base).strip("-").upper()
    slug = slug.replace("DIQUE-LOS-ESPANOLES", "DIQUE-ESPANOLES")
    station_id = f"{sistema.upper()}-{slug}"
    return station_id, name_part, tipo, vol_max


def detect_system(ws: Any, filename: str) -> str:
    """Detecta 'Chili' o 'Colca' desde fila indice 5 (Excel fila 6, col 0)."""
    header_sys = normalize_text(ws.cell(6, 1).value).lower()
    if "chili" in header_sys:
        return "Chili"
    if "colca" in header_sys:
        return "Colca"
    if filename.lower().startswith("chili"):
        return "Chili"
    if filename.lower().startswith("colca"):
        return "Colca"
    raise ValueError(f"No se pudo detectar el sistema (Chili/Colca) en {filename}")


def classify_subcolumn(sub_header: str, estacion: str) -> str | None:
    """Mapea cada subencabezado de fila 9 (Excel fila 10) a un campo canonico."""
    s = strip_accents(sub_header).lower()
    if "total sist" in s:
        return None  # Excluir obligatoriamente Total Sist. Volumen Util
    if "nivel" in s and "embalse" in s:
        return "nivel_embalse_msnm"
    if "volumen util" in s:
        return "volumen_util_hm3"
    if "perdidas evaporacion" in s:
        return None  # Volumen m3; usamos evaporacion_mm
    if "evaporacion" in s and "mm" in s:
        return "evaporacion_mm"
    if "prec" in s and "mm" in s:
        return "precipitacion_mm"
    if any(k in s for k in ("afluente", "ingreso", "recibido")):
        return "caudal_ingreso_m3s"
    if any(
        k in s
        for k in (
            "descarga",
            "efluente",
            "canal 2",
            "aguas abajo",
            "irrigacion",
        )
    ):
        return "caudal_descarga_m3s"
    return None


def evaluate_alerts(record: dict[str, Any]) -> list[tuple[str, str]]:
    """Evalua alertas tempranas: devuelve lista de (severidad, codigo)."""
    alerts: list[tuple[str, str]] = []
    pct = record.get("porcentaje_llenado")
    prec = record.get("precipitacion_mm")

    if pct is not None:
        if pct < CRITICAL_LOW_FILL_PCT:
            alerts.append(("CRITICA", "VOLUMEN_CRITICO_BAJO"))
        elif pct >= HIGH_OVERFLOW_FILL_PCT:
            alerts.append(("ADVERTENCIA", "NIVEL_MAXIMO_REBOSE"))

    if prec is not None and prec >= HIGH_PRECIPITATION_MM:
        alerts.append(("ADVERTENCIA", "PRECIPITACION_INTENSA"))

    return alerts


def parse_workbook(path: Path) -> tuple[str, list[dict[str, Any]]]:
    """Lee un archivo Excel AUTODEMA 2026 y devuelve (sistema, registros crudos por estacion)."""
    wb = openpyxl.load_workbook(path, data_only=True)
    ws = wb["Reporte"] if "Reporte" in wb.sheetnames else wb.active
    sistema = detect_system(ws, path.name)

    # Fila indice 8 (Excel fila 9): encabezados de estacion con ffill()
    # Fila indice 9 (Excel fila 10): subencabezados de variable
    station_columns: dict[str, dict[str, Any]] = {}
    current_station_header: str | None = None

    for col in range(2, ws.max_column + 1):
        raw_st = ws.cell(9, col).value
        if raw_st is not None and str(raw_st).strip():
            current_station_header = str(raw_st)
        if not current_station_header:
            continue

        sub_header = normalize_text(ws.cell(10, col).value)
        if not sub_header:
            continue

        # Excluir obligatoriamente Total Sist. (en Chili esta unido a Aguada Blanca)
        if "total sist" in strip_accents(sub_header).lower():
            continue

        st_id, st_name, st_type, vol_max = build_station_metadata(
            sistema, current_station_header
        )
        field = classify_subcolumn(sub_header, st_name)
        if field is None:
            continue

        entry = station_columns.setdefault(
            st_id,
            {
                "station_id": st_id,
                "estacion": st_name,
                "tipo_estacion": st_type,
                "vol_util_max_hm3": vol_max,
                "fields": defaultdict(list),
            },
        )
        entry["fields"][field].append(col)

    # Filas de datos: desde fila indice 10 (Excel fila 11)
    records: list[dict[str, Any]] = []
    for r in range(11, ws.max_row + 1):
        raw_date = ws.cell(r, 1).value
        if raw_date is None:
            continue
        date_str = str(raw_date).strip()
        if not DATE_RE.match(date_str):
            continue
        fecha = date_str[:10]

        for st_id, meta in station_columns.items():
            row_data: dict[str, Any] = {
                "archivo_origen": path.name,
                "fila_excel": r,
                "fecha": fecha,
                "sistema": sistema,
                "station_id": st_id,
                "estacion": meta["estacion"],
                "tipo_estacion": meta["tipo_estacion"],
                "vol_util_max_hm3": meta["vol_util_max_hm3"],
                "nivel_embalse_msnm": None,
                "volumen_util_hm3": None,
                "porcentaje_llenado": None,
                "caudal_ingreso_m3s": None,
                "caudal_descarga_m3s": None,
                "precipitacion_mm": None,
                "evaporacion_mm": None,
            }

            for field, cols in meta["fields"].items():
                vals = [to_float(ws.cell(r, c).value) for c in cols]
                present = [v for v in vals if v is not None]
                if not present:
                    row_data[field] = None
                elif field == "caudal_descarga_m3s" and len(cols) > 1:
                    # En Aguada Blanca suma Charcani + Compuerta + Aliviadero;
                    # en Bocatomas suma Canal 2/Irrigacion + Aguas Abajo
                    row_data[field] = round(sum(present), 4)
                else:
                    row_data[field] = present[0]

            if (
                row_data["volumen_util_hm3"] is not None
                and row_data["vol_util_max_hm3"] is not None
                and row_data["vol_util_max_hm3"] > 0
            ):
                row_data["porcentaje_llenado"] = round(
                    (row_data["volumen_util_hm3"] / row_data["vol_util_max_hm3"]) * 100.0,
                    2,
                )

            records.append(row_data)

    return sistema, records


def has_any_measurement(rec: dict[str, Any]) -> bool:
    return any(
        rec.get(k) is not None
        for k in (
            "nivel_embalse_msnm",
            "volumen_util_hm3",
            "caudal_ingreso_m3s",
            "caudal_descarga_m3s",
            "precipitacion_mm",
            "evaporacion_mm",
        )
    )


def run_etl() -> dict[str, Any]:
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    xlsx_files = sorted(RAW_DIR.glob("*.xlsx"))
    if not xlsx_files:
        raise FileNotFoundError(f"No se encontraron archivos .xlsx en {RAW_DIR}")

    all_raw: list[dict[str, Any]] = []
    files_by_system: dict[str, list[str]] = defaultdict(list)

    for path in xlsx_files:
        sistema, rows = parse_workbook(path)
        files_by_system[sistema].append(path.name)
        all_raw.extend(rows)

    # Calcular mediana de nivel_embalse_msnm por represa para detectar desviaciones > 500 m
    levels_by_station: dict[str, list[float]] = defaultdict(list)
    for rec in all_raw:
        if rec["tipo_estacion"] == "represa" and rec["nivel_embalse_msnm"] is not None:
            levels_by_station[rec["station_id"]].append(rec["nivel_embalse_msnm"])

    median_level_by_station: dict[str, float] = {
        st_id: statistics.median(vals)
        for st_id, vals in levels_by_station.items()
        if vals
    }

    clean_candidates: list[dict[str, Any]] = []
    anomalies: list[dict[str, Any]] = []
    dropped_empty = 0

    for rec in all_raw:
        if not has_any_measurement(rec):
            dropped_empty += 1
            continue

        motivos: list[str] = []

        # 1. Error de digitacion en nivel de embalse (desviacion > 500 m respecto a mediana)
        lvl = rec["nivel_embalse_msnm"]
        if rec["tipo_estacion"] == "represa" and lvl is not None:
            med = median_level_by_station.get(rec["station_id"])
            if med is not None and abs(lvl - med) > ELEVATION_MEDIAN_DEVIATION_M:
                motivos.append(
                    f"nivel_embalse_msnm={lvl} desvia >{ELEVATION_MEDIAN_DEVIATION_M:.0f} m "
                    f"de mediana {med:.2f} m.s.n.m."
                )

        # 2. Volumen negativo o imposible (> 120% de capacidad maxima)
        vol = rec["volumen_util_hm3"]
        vmax = rec["vol_util_max_hm3"]
        if vol is not None:
            if vol < 0:
                motivos.append(f"volumen_util_hm3={vol} negativo")
            elif vmax is not None and vol > vmax * MAX_SURCHARGE_RATIO:
                pct = (vol / vmax) * 100.0
                motivos.append(
                    f"volumen_util_hm3={vol} excede {MAX_SURCHARGE_RATIO*100:.0f}% "
                    f"de vol_util_max_hm3={vmax} ({pct:.1f}%)"
                )

        # 3. Caudales / precipitacion / evaporacion negativos
        for field in (
            "caudal_ingreso_m3s",
            "caudal_descarga_m3s",
            "precipitacion_mm",
            "evaporacion_mm",
        ):
            val = rec[field]
            if val is not None and val < 0:
                motivos.append(f"{field}={val} negativo")

        if motivos:
            anomalies.append({**rec, "motivo_anomalia": "; ".join(motivos)})
            continue

        clean_candidates.append(rec)

    # Eliminar duplicados por (fecha, station_id) y ordenar cronologicamente
    seen_keys: set[tuple[str, str]] = set()
    clean_rows: list[dict[str, Any]] = []
    duplicates_removed = 0
    for rec in sorted(
        clean_candidates, key=lambda r: (r["fecha"], r["sistema"], r["station_id"])
    ):
        key = (rec["fecha"], rec["station_id"])
        if key in seen_keys:
            duplicates_removed += 1
            continue
        seen_keys.add(key)
        clean_rows.append(rec)

    represas_rows = [r for r in clean_rows if r["tipo_estacion"] == "represa"]
    bocatomas_rows = [r for r in clean_rows if r["tipo_estacion"] == "bocatoma"]

    # Exportar CSVs
    all_csv_path = PROCESSED_DIR / "autodema_2026_all_stations.csv"
    represas_csv_path = PROCESSED_DIR / "autodema_2026_represas.csv"
    anomalies_csv_path = PROCESSED_DIR / "anomalies_2026.csv"

    for out_path, rows, cols in (
        (all_csv_path, clean_rows, OUTPUT_COLUMNS),
        (represas_csv_path, represas_rows, OUTPUT_COLUMNS),
        (anomalies_csv_path, anomalies, ANOMALY_COLUMNS),
    ):
        with out_path.open("w", encoding="utf-8", newline="") as fh:
            writer = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)

    # Conteos de alertas y estadisticas por estacion / sistema
    alert_code_counts: Counter[str] = Counter()
    alert_severity_counts: Counter[str] = Counter()
    rows_with_alert = 0
    by_system: dict[str, dict[str, int]] = defaultdict(
        lambda: {
            "archivos": 0,
            "filas_limpias": 0,
            "filas_represas": 0,
            "filas_bocatomas": 0,
            "filas_en_alerta": 0,
            "anomalias_detectadas": 0,
        }
    )
    for sys_name, flist in files_by_system.items():
        by_system[sys_name]["archivos"] = len(flist)
    for an in anomalies:
        by_system[an["sistema"]]["anomalias_detectadas"] += 1

    station_groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    station_alerts: Counter[str] = Counter()

    for rec in clean_rows:
        station_groups[rec["station_id"]].append(rec)
        sys_bucket = by_system[rec["sistema"]]
        sys_bucket["filas_limpias"] += 1
        if rec["tipo_estacion"] == "represa":
            sys_bucket["filas_represas"] += 1
        else:
            sys_bucket["filas_bocatomas"] += 1

        ev = evaluate_alerts(rec)
        if ev:
            rows_with_alert += 1
            sys_bucket["filas_en_alerta"] += 1
            station_alerts[rec["station_id"]] += 1
            for sev, code in ev:
                alert_severity_counts[sev] += 1
                alert_code_counts[code] += 1

    estaciones_detectadas: list[dict[str, Any]] = []
    for st_id in sorted(station_groups.keys()):
        items = station_groups[st_id]
        sample = items[0]
        pcts = [x["porcentaje_llenado"] for x in items if x["porcentaje_llenado"] is not None]
        estaciones_detectadas.append(
            {
                "station_id": st_id,
                "estacion": sample["estacion"],
                "sistema": sample["sistema"],
                "tipo_estacion": sample["tipo_estacion"],
                "vol_util_max_hm3": sample["vol_util_max_hm3"],
                "filas_limpias": len(items),
                "alertas": station_alerts[st_id],
                "min_porcentaje_llenado": round(min(pcts), 2) if pcts else None,
                "max_porcentaje_llenado": round(max(pcts), 2) if pcts else None,
            }
        )

    all_dates = sorted({r["fecha"] for r in clean_rows})
    report: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "source": "SIMHEI - AUTODEMA 2026 (Sistemas Chili y Colca, Arequipa)",
        "archivos_procesados_total": sum(len(v) for v in files_by_system.values()),
        "archivos_por_sistema": dict(files_by_system),
        "rango_fechas": {
            "fecha_inicio": all_dates[0] if all_dates else None,
            "fecha_fin": all_dates[-1] if all_dates else None,
            "dias_unicos": len(all_dates),
        },
        "totales": {
            "filas_crudas_estacion": len(all_raw),
            "filas_vacias_descartadas": dropped_empty,
            "duplicados_eliminados": duplicates_removed,
            "anomalias_fisicas_detectadas": len(anomalies),
            "filas_limpias_totales": len(clean_rows),
            "filas_represas": len(represas_rows),
            "filas_bocatomas": len(bocatomas_rows),
            "estaciones_totales": len(estaciones_detectadas),
            "represas_count": sum(1 for e in estaciones_detectadas if e["tipo_estacion"] == "represa"),
            "bocatomas_count": sum(1 for e in estaciones_detectadas if e["tipo_estacion"] == "bocatoma"),
            "filas_en_alerta": rows_with_alert,
            "porcentaje_alertas": round((rows_with_alert / len(clean_rows)) * 100.0, 2)
            if clean_rows
            else 0.0,
        },
        "por_sistema": dict(by_system),
        "estaciones_detectadas": estaciones_detectadas,
        "alertas_resumen": {
            "umbrales": {
                "VOLUMEN_CRITICO_BAJO": f"porcentaje_llenado < {CRITICAL_LOW_FILL_PCT}% (CRITICA)",
                "NIVEL_MAXIMO_REBOSE": f"porcentaje_llenado >= {HIGH_OVERFLOW_FILL_PCT}% (ADVERTENCIA)",
                "PRECIPITACION_INTENSA": f"precipitacion_mm >= {HIGH_PRECIPITATION_MM} mm (ADVERTENCIA)",
            },
            "por_severidad": dict(alert_severity_counts),
            "por_codigo": dict(alert_code_counts),
        },
        "anomalias_resumen": {
            "total": len(anomalies),
            "por_estacion": dict(Counter(a["station_id"] for a in anomalies)),
            "archivo_csv": "data/processed/anomalies_2026.csv",
        },
        "outputs": {
            "all_stations_csv": "data/processed/autodema_2026_all_stations.csv",
            "represas_csv": "data/processed/autodema_2026_represas.csv",
            "anomalies_csv": "data/processed/anomalies_2026.csv",
            "etl_report_json": "data/processed/etl_report.json",
        },
    }

    report_path = PROCESSED_DIR / "etl_report.json"
    with report_path.open("w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)

    return report


if __name__ == "__main__":
    res = run_etl()
    print(
        f"ETL AUTODEMA 2026 OK | Archivos: {res['archivos_procesados_total']} | "
        f"Limpias: {res['totales']['filas_limpias_totales']} "
        f"(Represas: {res['totales']['filas_represas']}, Bocatomas: {res['totales']['filas_bocatomas']}) | "
        f"Alertas: {res['totales']['filas_en_alerta']} | "
        f"Anomalias: {res['totales']['anomalias_fisicas_detectadas']}"
    )
