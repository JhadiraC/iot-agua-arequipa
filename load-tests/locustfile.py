"""Suite de pruebas de carga con Locust para SIMHEI - AUTODEMA 2026.

Carga las 3,681 lecturas reales de data/processed/autodema_2026_all_stations.csv
(esquema en espanol, IDs con guion como CHILI-EL-PANE) y simula nodos ESP32
concurrentes con mezcla de:
  - 70% POST /api/v1/telemetry (lecturas validas -> HTTP 201)
  - 10% POST /api/v1/telemetry [anomaly-422] (error fisico -> valida rechazo HTTP 422)
  - 10% GET  /api/v1/stations  (consulta ligera de estado actual -> HTTP 200)
  - 10% GET  /health           (verificacion de disponibilidad -> HTTP 200)

Presupuesto de cuota gratuita de Cloud Firestore (20,000 escrituras/dia):
  Cada POST valido realiza 2 escrituras (telemetry + upsert stations);
  cada anomalia 422 realiza 1 escritura (anomalies).
  Con wait_time = 2-4 s (~0.33 req/s por usuario) en ventanas de 45 s:
    - Escenario 1 (  5 usuarios, 45s):   ~75 reqs ->   ~115 escrituras Firestore
    - Escenario 2 ( 50 usuarios, 45s):  ~750 reqs -> ~1,125 escrituras Firestore
    - Escenario 3 (200 usuarios, 45s): ~3000 reqs -> ~4,500 escrituras Firestore
  Total 3 escenarios: ~5,740 escrituras (< 29% de la cuota diaria gratuita).
"""

from __future__ import annotations

import csv
import os
import random
from pathlib import Path
from typing import Any

from locust import HttpUser, between, events, task

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DATASET_CSV_PATH = PROJECT_ROOT / "data" / "processed" / "autodema_2026_all_stations.csv"

MIN_WAIT_S = float(os.environ.get("LOCUST_MIN_WAIT", "2.0"))
MAX_WAIT_S = float(os.environ.get("LOCUST_MAX_WAIT", "4.0"))


def _opt_float(val: str | None) -> float | None:
    if val is None or val.strip() == "":
        return None
    return float(val)


def load_autodema_dataset(csv_path: Path) -> list[dict[str, Any]]:
    """Carga todas las lecturas limpias de autodema_2026_all_stations.csv."""
    if not csv_path.exists():
        raise FileNotFoundError(
            f"No se encontro {csv_path}. Ejecuta primero: python etl/clean_autodema_2026.py"
        )

    records: list[dict[str, Any]] = []
    with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            records.append(
                {
                    "fecha": row["fecha"].strip(),
                    "sistema": row["sistema"].strip(),
                    "station_id": row["station_id"].strip(),
                    "estacion": row["estacion"].strip(),
                    "tipo_estacion": row["tipo_estacion"].strip(),
                    "vol_util_max_hm3": _opt_float(row.get("vol_util_max_hm3")),
                    "nivel_embalse_msnm": _opt_float(row.get("nivel_embalse_msnm")),
                    "volumen_util_hm3": _opt_float(row.get("volumen_util_hm3")),
                    "porcentaje_llenado": _opt_float(row.get("porcentaje_llenado")),
                    "caudal_ingreso_m3s": _opt_float(row.get("caudal_ingreso_m3s")),
                    "caudal_descarga_m3s": _opt_float(row.get("caudal_descarga_m3s")),
                    "precipitacion_mm": _opt_float(row.get("precipitacion_mm")),
                    "evaporacion_mm": _opt_float(row.get("evaporacion_mm")),
                }
            )
    return records


DATASET_RECORDS: list[dict[str, Any]] = load_autodema_dataset(DATASET_CSV_PATH)
API_KEY: str = os.environ.get("IOT_API_KEY", "").strip()

ANOMALY_PAYLOAD: dict[str, Any] = {
    "fecha": "2026-11-05",
    "sistema": "Chili",
    "station_id": "CHILI-DIQUE-ESPANOLES",
    "estacion": "Represa Dique los Españoles",
    "tipo_estacion": "represa",
    "vol_util_max_hm3": 9.09,
    "nivel_embalse_msnm": 441.42,
    "volumen_util_hm3": 1.45,
    "porcentaje_llenado": 15.95,
    "caudal_ingreso_m3s": None,
    "caudal_descarga_m3s": 0.1,
    "precipitacion_mm": 0.0,
    "evaporacion_mm": None,
}


@events.test_start.add_listener
def _on_test_start(environment: Any, **kwargs: Any) -> None:  # noqa: ARG001
    if not API_KEY:
        print(
            "[ADVERTENCIA] IOT_API_KEY no definida en entorno. "
            "Los POST /api/v1/telemetry responderan HTTP 401."
        )
    else:
        print(
            f"[Locust] Cargadas {len(DATASET_RECORDS)} lecturas reales AUTODEMA 2026 "
            f"(wait_time={MIN_WAIT_S}s-{MAX_WAIT_S}s)."
        )


class AutodemaESP32User(HttpUser):
    """Simula un nodo ESP32 de AUTODEMA 2026 + consultas ligeras y validacion de resiliencia."""

    wait_time = between(MIN_WAIT_S, MAX_WAIT_S)

    @task(7)
    def post_valid_telemetry(self) -> None:
        payload = random.choice(DATASET_RECORDS)
        headers = {
            "Content-Type": "application/json",
            "X-API-KEY": API_KEY,
        }
        with self.client.post(
            "/api/v1/telemetry",
            json=payload,
            headers=headers,
            name="POST /api/v1/telemetry",
            catch_response=True,
        ) as response:
            if response.status_code == 201:
                response.success()
            else:
                response.failure(f"HTTP {response.status_code}: {response.text[:120]}")

    @task(1)
    def post_anomaly_expect_422(self) -> None:
        headers = {
            "Content-Type": "application/json",
            "X-API-KEY": API_KEY,
        }
        with self.client.post(
            "/api/v1/telemetry",
            json=ANOMALY_PAYLOAD,
            headers=headers,
            name="POST /api/v1/telemetry [anomaly-422]",
            catch_response=True,
        ) as response:
            if response.status_code == 422:
                response.success()
            else:
                response.failure(f"Se esperaba 422, llego HTTP {response.status_code}")

    @task(1)
    def get_stations(self) -> None:
        self.client.get("/api/v1/stations", name="GET /api/v1/stations")

    @task(1)
    def get_health(self) -> None:
        self.client.get("/health", name="GET /health")
