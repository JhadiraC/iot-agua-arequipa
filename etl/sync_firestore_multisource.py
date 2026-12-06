"""Limpieza y sincronizacion completa (1 sola vez) de Cloud Firestore con el dataset multi-fuente.

Usa WriteBatch en lotes de 400 documentos para cuidar la cuota gratuita Spark (20,000 escrituras/dia):
1. Elimina todos los documentos actuales de `telemetry` (borrando duplicados con IDs aleatorios).
2. Sube los 3,681 registros limpios de `data/processed/multisource_2026_all_stations.csv`
   usando ID deterministico `{station_id}_{fecha}` y recalculando alertas con `app.alerts`.
3. Actualiza los 11 documentos de `stations` estrictamente con la fecha hidrologica maxima (2026-12-03).
4. Verifica conteo exacto en Firestore (3,681) y maximo de dias por estacion (<= 337).
"""

from __future__ import annotations

import csv
import math
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from google.cloud import firestore

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BACKEND_DIR = PROJECT_ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

from app.alerts import evaluate_alerts
from app.repository import build_station_doc_id, build_telemetry_doc_id

MULTISOURCE_CSV = PROJECT_ROOT / "data" / "processed" / "multisource_2026_all_stations.csv"
BATCH_SIZE = 400


def _opt_float(val: Any) -> float | None:
    if val is None:
        return None
    txt = str(val).strip()
    if txt == "" or txt.lower() in ("nan", "na", "null", "none", "<na>"):
        return None
    try:
        num = float(txt)
    except ValueError:
        return None
    return None if (math.isnan(num) or math.isinf(num)) else num


def _init_firestore_client() -> firestore.Client:
    load_dotenv(BACKEND_DIR / ".env")
    creds = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
    if creds:
        creds_path = Path(creds)
        if not creds_path.is_absolute():
            creds_path = (BACKEND_DIR / creds_path).resolve()
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(creds_path)
    elif (BACKEND_DIR / "firebase-key.json").exists():
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str((BACKEND_DIR / "firebase-key.json").resolve())

    project_id = os.environ.get("FIRESTORE_PROJECT_ID", "").strip() or None
    return firestore.Client(project=project_id) if project_id else firestore.Client()


def delete_collection_in_batches(client: firestore.Client, collection_name: str) -> int:
    col_ref = client.collection(collection_name)
    doc_refs = [snap.reference for snap in col_ref.select([]).stream()]
    total = len(doc_refs)
    print(f"[SYNC] Eliminando {total:,} documentos previos de '{collection_name}' en lotes de {BATCH_SIZE}...")
    for start in range(0, total, BATCH_SIZE):
        batch = client.batch()
        for ref in doc_refs[start : start + BATCH_SIZE]:
            batch.delete(ref)
        batch.commit()
    print(f"[SYNC] Eliminacion completada: {total:,} documentos borrados.")
    return total


def main() -> None:
    if not MULTISOURCE_CSV.exists():
        raise FileNotFoundError(f"No se encontro {MULTISOURCE_CSV}")

    client = _init_firestore_client()
    print(f"[SYNC] Conectado a Cloud Firestore (proyecto: {client.project})")

    # 1. Borrar documentos duplicados / antiguos de telemetry
    delete_collection_in_batches(client, "telemetry")

    # 2. Leer los 3,681 registros limpios multi-fuente
    now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    records: list[tuple[str, dict[str, Any]]] = []
    latest_by_station: dict[str, dict[str, Any]] = {}
    discrepancy_count = 0
    alert_count = 0

    with MULTISOURCE_CSV.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            fecha = row["fecha"].strip()
            sistema = row["sistema"].strip()
            station_id = row["station_id"].strip()
            estacion = row["estacion"].strip()
            tipo_estacion = row["tipo_estacion"].strip()

            vol_max = _opt_float(row.get("vol_util_max_hm3"))
            nivel = _opt_float(row.get("nivel_embalse_msnm"))
            vol_util = _opt_float(row.get("volumen_util_hm3"))
            pct = _opt_float(row.get("porcentaje_llenado"))
            q_in = _opt_float(row.get("caudal_ingreso_m3s"))
            q_out = _opt_float(row.get("caudal_descarga_m3s"))
            precip = _opt_float(row.get("precipitacion_mm"))
            evap = _opt_float(row.get("evaporacion_mm"))

            nasa_p = _opt_float(row.get("nasa_precip_mm"))
            nasa_t = _opt_float(row.get("nasa_temp_c"))
            nasa_tmax = _opt_float(row.get("nasa_tmax_c"))
            nasa_tmin = _opt_float(row.get("nasa_tmin_c"))
            nasa_rh = _opt_float(row.get("nasa_rh_pct"))
            nasa_rad = _opt_float(row.get("nasa_rad_mj_m2"))
            sen_p = _opt_float(row.get("senamhi_precip_mm"))
            sen_tmax = _opt_float(row.get("senamhi_tmax_c"))
            sen_tmin = _opt_float(row.get("senamhi_tmin_c"))

            is_alert, severity, codes, reasons = evaluate_alerts(
                porcentaje_llenado=pct,
                precipitacion_mm=precip,
                nasa_precip_mm=nasa_p,
                senamhi_precip_mm=sen_p,
            )
            if is_alert:
                alert_count += 1
            if "DISCREPANCIA_PLUVIOMETRO" in codes:
                discrepancy_count += 1

            doc_id = build_telemetry_doc_id(station_id, fecha)
            doc_data: dict[str, Any] = {
                "fecha": fecha,
                "sistema": sistema,
                "station_id": station_id,
                "estacion": estacion,
                "tipo_estacion": tipo_estacion,
                "ingested_at": now_iso,
                "vol_util_max_hm3": vol_max,
                "nivel_embalse_msnm": nivel,
                "volumen_util_hm3": vol_util,
                "porcentaje_llenado": pct,
                "caudal_ingreso_m3s": q_in,
                "caudal_descarga_m3s": q_out,
                "precipitacion_mm": precip,
                "evaporacion_mm": evap,
                "nasa_precip_mm": nasa_p,
                "nasa_temp_c": nasa_t,
                "nasa_tmax_c": nasa_tmax,
                "nasa_tmin_c": nasa_tmin,
                "nasa_rh_pct": nasa_rh,
                "nasa_rad_mj_m2": nasa_rad,
                "senamhi_precip_mm": sen_p,
                "senamhi_tmax_c": sen_tmax,
                "senamhi_tmin_c": sen_tmin,
                "is_alert": is_alert,
                "alert_severity": severity,
                "alert_codes": codes,
                "alert_reasons": reasons,
            }
            records.append((doc_id, doc_data))

            # Mantener la lectura de fecha hidrologica maxima para la coleccion stations
            prev = latest_by_station.get(station_id)
            if prev is None or fecha >= prev["fecha"]:
                latest_by_station[station_id] = doc_data

    # 3. Subir los 3,681 registros en lotes de 400 con ID deterministico
    tel_col = client.collection("telemetry")
    print(f"[SYNC] Subiendo {len(records):,} documentos a 'telemetry' en lotes de {BATCH_SIZE}...")
    for start in range(0, len(records), BATCH_SIZE):
        batch = client.batch()
        for doc_id, data in records[start : start + BATCH_SIZE]:
            batch.set(tel_col.document(doc_id), data)
        batch.commit()
    print(
        f"[SYNC] Carga completada: {len(records):,} documentos "
        f"(alertas={alert_count}, DISCREPANCIA_PLUVIOMETRO={discrepancy_count})."
    )

    # 4. Actualizar coleccion stations con fecha maxima (2026-12-03)
    st_col = client.collection("stations")
    st_batch = client.batch()
    for station_id, latest in latest_by_station.items():
        st_doc_id = build_station_doc_id(station_id)
        st_payload: dict[str, Any] = {
            "sistema": latest["sistema"],
            "station_id": station_id,
            "estacion": latest["estacion"],
            "tipo_estacion": latest["tipo_estacion"],
            "vol_util_max_hm3": latest["vol_util_max_hm3"],
            "last_reading": {
                "fecha": latest["fecha"],
                "ingested_at": latest["ingested_at"],
                "nivel_embalse_msnm": latest["nivel_embalse_msnm"],
                "volumen_util_hm3": latest["volumen_util_hm3"],
                "porcentaje_llenado": latest["porcentaje_llenado"],
                "caudal_ingreso_m3s": latest["caudal_ingreso_m3s"],
                "caudal_descarga_m3s": latest["caudal_descarga_m3s"],
                "precipitacion_mm": latest["precipitacion_mm"],
                "evaporacion_mm": latest["evaporacion_mm"],
                "nasa_precip_mm": latest["nasa_precip_mm"],
                "nasa_temp_c": latest["nasa_temp_c"],
                "nasa_tmax_c": latest["nasa_tmax_c"],
                "nasa_tmin_c": latest["nasa_tmin_c"],
                "nasa_rh_pct": latest["nasa_rh_pct"],
                "nasa_rad_mj_m2": latest["nasa_rad_mj_m2"],
                "senamhi_precip_mm": latest["senamhi_precip_mm"],
                "senamhi_tmax_c": latest["senamhi_tmax_c"],
                "senamhi_tmin_c": latest["senamhi_tmin_c"],
            },
            "is_alert": latest["is_alert"],
            "alert_severity": latest["alert_severity"],
            "alert_codes": latest["alert_codes"],
            "alert_reasons": latest["alert_reasons"],
            "updated_at": now_iso,
        }
        st_batch.set(st_col.document(st_doc_id), st_payload)
    st_batch.commit()
    print(f"[SYNC] Actualizados {len(latest_by_station)} documentos en 'stations'.")

    # 5. Verificacion directa en Firestore
    per_station_counts: Counter[str] = Counter()
    max_fechas: set[str] = set()
    for snap in tel_col.select(["station_id"]).stream():
        sid = (snap.to_dict() or {}).get("station_id", "UNKNOWN")
        per_station_counts[sid] += 1
    for snap in st_col.select(["last_reading"]).stream():
        lr = (snap.to_dict() or {}).get("last_reading") or {}
        if lr.get("fecha"):
            max_fechas.add(lr["fecha"])

    total_verified = sum(per_station_counts.values())
    max_days = max(per_station_counts.values()) if per_station_counts else 0
    print(
        f"[VERIFICACION] Firestore telemetry={total_verified:,} docs | "
        f"max_dias_por_estacion={max_days} (<= 337) | "
        f"fechas_stations={sorted(max_fechas)}"
    )
    assert total_verified == 3681, f"Se esperaban 3681 docs, hay {total_verified}"
    assert max_days <= 337, f"Max dias por estacion excede 337: {max_days}"


if __name__ == "__main__":
    main()
