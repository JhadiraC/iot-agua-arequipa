"""Simulador de nodos ESP32 para telemetria hidraulica SIMHEI - AUTODEMA 2026.

Lee data/processed/autodema_2026_all_stations.csv (esquema en espanol) y envia
lecturas reales via HTTP POST /api/v1/telemetry con header X-API-KEY.
Soporta --only-represas, --limit, --mode (sequential|concurrent) e --inject-anomaly
para demostrar en vivo el rechazo fisico HTTP 422 y su auditoria en /api/v1/anomalies.
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import os
import statistics
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib import error as urllib_error
from urllib import parse as urllib_parse
from urllib import request as urllib_request

PROJECT_ROOT = Path(__file__).resolve().parent.parent
MULTISOURCE_CSV_PATH = PROJECT_ROOT / "data" / "processed" / "multisource_2026_all_stations.csv"
AUTODEMA_CSV_PATH = PROJECT_ROOT / "data" / "processed" / "autodema_2026_all_stations.csv"
DEFAULT_CSV_PATH = MULTISOURCE_CSV_PATH if MULTISOURCE_CSV_PATH.exists() else AUTODEMA_CSV_PATH
DEFAULT_OUTPUT_PATH = Path(__file__).resolve().parent / "latency_results.csv"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Simulador ESP32 AUTODEMA 2026 (Chili y Colca) -> FastAPI /api/v1/telemetry."
    )
    parser.add_argument(
        "--url",
        "--api-url",
        dest="url",
        default=os.environ.get("API_URL", "http://127.0.0.1:8080/api/v1/telemetry"),
        help="URL base de la API o endpoint completo POST /api/v1/telemetry.",
    )
    parser.add_argument(
        "--api-key",
        default=os.environ.get("IOT_API_KEY", ""),
        help="API Key para el header X-API-KEY (o variable de entorno IOT_API_KEY).",
    )
    parser.add_argument(
        "--csv",
        "--csv-path",
        dest="csv",
        type=Path,
        default=None,
        help="Ruta al CSV de entrada (default automatico: multisource_2026_all_stations.csv si existe, si no autodema_2026_all_stations.csv).",
    )
    parser.add_argument(
        "--only-represas",
        action="store_true",
        help="Enviar unicamente filas donde tipo_estacion == 'represa' (8 represas).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="Cantidad maxima de lecturas a enviar (0 = todas; util para pruebas rapidas sin saturar Firestore).",
    )
    parser.add_argument(
        "--mode",
        choices=("sequential", "concurrent"),
        default="sequential",
        help="Modo de envio: 'sequential' o 'concurrent' (default: sequential).",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=5,
        help="Hilos concurrentes (nodos ESP32) en modo concurrent (default: 5).",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=0.05,
        help="Intervalo en segundos entre envios (default: 0.05).",
    )
    parser.add_argument(
        "--inject-anomaly",
        action="store_true",
        help="Inyectar al final una lectura corrupta real (nivel=441.42 m.s.n.m.) para validar rechazo HTTP 422.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=15.0,
        help="Timeout HTTP por peticion en segundos (default: 15.0).",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_OUTPUT_PATH,
        help="CSV de salida de latencias (default: simulator/latency_results.csv).",
    )
    return parser.parse_args()


def _opt_float(val: Any) -> float | None:
    if val is None:
        return None
    text = str(val).strip()
    if text == "" or text.lower() in ("nan", "na", "null", "none", "<na>"):
        return None
    try:
        num = float(text)
    except ValueError:
        return None
    if math.isnan(num) or math.isinf(num):
        return None
    return num


def resolve_input_csv(csv_path: Path | None) -> Path:
    if csv_path is not None:
        return csv_path
    return MULTISOURCE_CSV_PATH if MULTISOURCE_CSV_PATH.exists() else AUTODEMA_CSV_PATH


def load_telemetry_rows(
    csv_path: Path | None,
    only_represas: bool = False,
    limit: int = 0,
) -> list[dict[str, Any]]:
    """Carga el CSV multi-fuente (o AUTODEMA) y lo transforma al esquema TelemetryIn."""
    resolved = resolve_input_csv(csv_path)
    if not resolved.exists():
        raise FileNotFoundError(f"No se encontro el CSV: {resolved}")

    payloads: list[dict[str, Any]] = []
    with resolved.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            if only_represas and row.get("tipo_estacion", "").strip() != "represa":
                continue
            payload: dict[str, Any] = {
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
                "nasa_precip_mm": _opt_float(row.get("nasa_precip_mm")),
                "nasa_temp_c": _opt_float(row.get("nasa_temp_c")),
                "nasa_tmax_c": _opt_float(row.get("nasa_tmax_c")),
                "nasa_tmin_c": _opt_float(row.get("nasa_tmin_c")),
                "nasa_rh_pct": _opt_float(row.get("nasa_rh_pct")),
                "nasa_rad_mj_m2": _opt_float(row.get("nasa_rad_mj_m2")),
                "senamhi_precip_mm": _opt_float(row.get("senamhi_precip_mm")),
                "senamhi_tmax_c": _opt_float(row.get("senamhi_tmax_c")),
                "senamhi_tmin_c": _opt_float(row.get("senamhi_tmin_c")),
            }
            payloads.append(payload)
            if limit > 0 and len(payloads) >= limit:
                break
    return payloads


def build_injected_anomaly_payload() -> dict[str, Any]:
    """Replica el error real de digitacion de AUTODEMA (441.42 vs 4417.42 m.s.n.m.)."""
    return {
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


def send_reading(
    url: str,
    api_key: str,
    payload: dict[str, Any],
    timeout: float,
) -> dict[str, Any]:
    """Envia un payload JSON por HTTP POST y mide la latencia en ms."""
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib_request.Request(
        url=url,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-API-KEY": api_key,
        },
    )

    parsed_url = urllib_parse.urlparse(url)
    is_loopback = parsed_url.hostname in {"127.0.0.1", "localhost", "::1"}
    opener = (
        urllib_request.build_opener(urllib_request.ProxyHandler({}))
        if is_loopback
        else urllib_request.build_opener()
    )

    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    start = time.perf_counter()
    status_code = 0
    alert_severity = "NORMAL"
    error_detail = ""

    try:
        with opener.open(req, timeout=timeout) as resp:
            status_code = resp.status
            raw_resp = resp.read().decode("utf-8", errors="replace")
            try:
                parsed = json.loads(raw_resp)
                alert_severity = str(parsed.get("alert_severity", "NORMAL"))
            except json.JSONDecodeError:
                pass
    except urllib_error.HTTPError as exc:
        status_code = exc.code
        error_detail = exc.read().decode("utf-8", errors="replace")[:160]
    except Exception as exc:  # noqa: BLE001
        status_code = 0
        error_detail = str(exc)[:160]

    latency_ms = round((time.perf_counter() - start) * 1000.0, 2)
    return {
        "timestamp": timestamp,
        "station_id": payload["station_id"],
        "sistema": payload["sistema"],
        "status_code": status_code,
        "latency_ms": latency_ms,
        "alert_severity": alert_severity,
        "error": error_detail,
    }


def export_latency_csv(results: list[dict[str, Any]], output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(
            fh, fieldnames=["timestamp", "station_id", "status_code", "latency_ms"]
        )
        writer.writeheader()
        for row in results:
            writer.writerow(
                {
                    "timestamp": row["timestamp"],
                    "station_id": row["station_id"],
                    "status_code": row["status_code"],
                    "latency_ms": row["latency_ms"],
                }
            )


def main() -> int:
    args = parse_args()
    # Normalizar si el usuario pasa solo la URL base (ej. https://...onrender.com)
    clean_url = args.url.rstrip("/")
    if not clean_url.endswith("/api/v1/telemetry"):
        clean_url = f"{clean_url}/api/v1/telemetry"
    args.url = clean_url
    if not args.api_key:
        print(
            "Error: Debes proporcionar --api-key o definir la variable de entorno IOT_API_KEY.",
            file=sys.stderr,
        )
        return 1

    payloads = load_telemetry_rows(
        args.csv,
        only_represas=args.only_represas,
        limit=args.limit,
    )
    print(
        f"Iniciando simulacion ESP32 ({args.mode}) de {len(payloads)} lecturas hacia {args.url}..."
    )

    results: list[dict[str, Any]] = []
    if args.mode == "concurrent":
        def _task(item: dict[str, Any]) -> dict[str, Any]:
            res = send_reading(args.url, args.api_key, item, args.timeout)
            if args.interval > 0:
                time.sleep(args.interval)
            return res

        with ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futures = [pool.submit(_task, p) for p in payloads]
            for idx, fut in enumerate(as_completed(futures), start=1):
                res = fut.result()
                results.append(res)
                tag = f" [{res['alert_severity']}]" if res["alert_severity"] != "NORMAL" else ""
                print(
                    f"[{idx:04d}/{len(payloads):04d}] {res['sistema']} / {res['station_id']} -> "
                    f"HTTP {res['status_code']} ({res['latency_ms']:.2f} ms){tag}"
                )
    else:
        for idx, p in enumerate(payloads, start=1):
            res = send_reading(args.url, args.api_key, p, args.timeout)
            results.append(res)
            tag = f" [{res['alert_severity']}]" if res["alert_severity"] != "NORMAL" else ""
            print(
                f"[{idx:04d}/{len(payloads):04d}] {res['sistema']} / {res['station_id']} -> "
                f"HTTP {res['status_code']} ({res['latency_ms']:.2f} ms){tag}"
            )
            if args.interval > 0 and idx < len(payloads):
                time.sleep(args.interval)

    anomaly_res: dict[str, Any] | None = None
    if args.inject_anomaly:
        print("\nInyectando anomalia fisica (nivel_embalse_msnm=441.42 en CHILI-DIQUE-ESPANOLES)...")
        anomaly_res = send_reading(
            args.url, args.api_key, build_injected_anomaly_payload(), args.timeout
        )
        results.append(anomaly_res)
        print(
            f"[ANOMALIA] {anomaly_res['station_id']} -> HTTP {anomaly_res['status_code']} "
            f"({anomaly_res['latency_ms']:.2f} ms) | Esperado: HTTP 422"
        )

    export_latency_csv(results, args.output)

    if results:
        latencies = [r["latency_ms"] for r in results]
        sorted_lat = sorted(latencies)
        p95_idx = max(0, min(len(sorted_lat) - 1, int(len(sorted_lat) * 0.95) - 1))
        ok_201 = sum(1 for r in results if r["status_code"] == 201)
        rej_422 = sum(1 for r in results if r["status_code"] == 422)
        crit = sum(1 for r in results if r["alert_severity"] == "CRITICA")
        warn = sum(1 for r in results if r["alert_severity"] == "ADVERTENCIA")

        print("\n=== Resumen de Simulacion ESP32 AUTODEMA 2026 ===")
        print(f"Total peticiones  : {len(results)}")
        print(f"Ingestadas (201)  : {ok_201}")
        print(f"Anomalias (422)   : {rej_422}")
        print(f"Alertas CRITICA   : {crit}")
        print(f"Alertas ADVERT.   : {warn}")
        print(f"Latencia promedio : {statistics.mean(latencies):.2f} ms")
        print(f"Latencia p50      : {statistics.median(latencies):.2f} ms")
        print(f"Latencia p95      : {sorted_lat[p95_idx]:.2f} ms")
        print(f"CSV exportado     : {args.output}")

    expected_ok = all(r["status_code"] == 201 for r in results[: len(payloads)])
    anomaly_ok = (anomaly_res is None) or (anomaly_res["status_code"] == 422)
    return 0 if (expected_ok and anomaly_ok) else 2


if __name__ == "__main__":
    raise SystemExit(main())
