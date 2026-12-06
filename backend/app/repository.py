"""Patron Repository dual: SQLite local y GCP Cloud Firestore (esquema AUTODEMA 2026)."""

from __future__ import annotations

import csv
import json
import math
import sqlite3
import threading
import time
import uuid
from abc import ABC, abstractmethod
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.alerts import evaluate_alerts
from app.config import (
    get_firestore_cache_ttl_seconds,
    get_firestore_project_id,
    get_local_db_path,
    get_multisource_csv_path,
    get_storage_mode,
)
from app.schemas import (
    AnomalyRecord,
    LastReading,
    StationStatus,
    SummaryResponse,
    SystemSummary,
    TelemetryIn,
    TelemetryRecord,
)


def build_station_doc_id(station_id: str) -> str:
    """ID deterministico para la coleccion stations (ID = station_id)."""
    return station_id.replace("/", "-")


def build_telemetry_doc_id(station_id: str, fecha: str) -> str:
    """ID deterministico por llave natural (station_id + fecha) para upsert idempotente."""
    return f"{build_station_doc_id(station_id)}_{fecha}"


class TelemetryRepository(ABC):
    """Interfaz abstracta para persistencia de telemetria AUTODEMA 2026."""

    @abstractmethod
    def save_telemetry(self, payload: TelemetryIn) -> TelemetryRecord:
        """Persiste lectura en telemetry y actualiza estado actual en stations."""

    @abstractmethod
    def list_telemetry(
        self,
        sistema: str | None = None,
        station_id: str | None = None,
        tipo_estacion: str | None = None,
        only_alerts: bool = False,
        fecha_inicio: str | None = None,
        fecha_fin: str | None = None,
        limit: int = 100,
    ) -> list[TelemetryRecord]:
        """Consulta lecturas ordenadas por fecha descendente."""

    @abstractmethod
    def list_stations(
        self,
        sistema: str | None = None,
        tipo_estacion: str | None = None,
    ) -> list[StationStatus]:
        """Lista estaciones con su ultima lectura y estado de alerta."""

    @abstractmethod
    def get_summary(self) -> SummaryResponse:
        """Calcula metricas globales y por sistema (Chili y Colca)."""

    @abstractmethod
    def save_live_anomaly(self, anomaly: AnomalyRecord) -> AnomalyRecord:
        """Registra una anomalia rechazada en vivo (HTTP 422)."""

    @abstractmethod
    def list_live_anomalies(self, limit: int = 200) -> list[AnomalyRecord]:
        """Lista anomalias rechazadas en vivo."""

    def get_effective_storage_mode(self) -> str:
        """Reporta el modo de almacenamiento efectivo para /health y observabilidad."""
        return get_storage_mode()


class SQLiteLocalRepository(TelemetryRepository):
    """Repositorio local SQLite para desarrollo y pruebas sin consumo de cuota GCP."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS telemetry (
                    id TEXT PRIMARY KEY,
                    fecha TEXT NOT NULL,
                    sistema TEXT NOT NULL,
                    station_id TEXT NOT NULL,
                    estacion TEXT NOT NULL,
                    tipo_estacion TEXT NOT NULL,
                    ingested_at TEXT NOT NULL,
                    vol_util_max_hm3 REAL,
                    nivel_embalse_msnm REAL,
                    volumen_util_hm3 REAL,
                    porcentaje_llenado REAL,
                    caudal_ingreso_m3s REAL,
                    caudal_descarga_m3s REAL,
                    precipitacion_mm REAL,
                    evaporacion_mm REAL,
                    nasa_precip_mm REAL,
                    nasa_temp_c REAL,
                    nasa_tmax_c REAL,
                    nasa_tmin_c REAL,
                    nasa_rh_pct REAL,
                    nasa_rad_mj_m2 REAL,
                    senamhi_precip_mm REAL,
                    senamhi_tmax_c REAL,
                    senamhi_tmin_c REAL,
                    is_alert INTEGER NOT NULL,
                    alert_severity TEXT NOT NULL,
                    alert_codes TEXT NOT NULL,
                    alert_reasons TEXT NOT NULL
                )
                """
            )
            # Migracion segura no destructiva para bases SQLite preexistentes
            existing_cols = {
                row["name"]
                for row in conn.execute("PRAGMA table_info(telemetry)").fetchall()
            }
            for col_name in (
                "nasa_precip_mm",
                "nasa_temp_c",
                "nasa_tmax_c",
                "nasa_tmin_c",
                "nasa_rh_pct",
                "nasa_rad_mj_m2",
                "senamhi_precip_mm",
                "senamhi_tmax_c",
                "senamhi_tmin_c",
            ):
                if col_name not in existing_cols:
                    conn.execute(f"ALTER TABLE telemetry ADD COLUMN {col_name} REAL")
            conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_telemetry_filters
                ON telemetry (sistema, station_id, tipo_estacion, is_alert, fecha DESC)
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS stations (
                    document_id TEXT PRIMARY KEY,
                    sistema TEXT NOT NULL,
                    station_id TEXT NOT NULL,
                    estacion TEXT NOT NULL,
                    tipo_estacion TEXT NOT NULL,
                    vol_util_max_hm3 REAL,
                    last_reading TEXT NOT NULL,
                    is_alert INTEGER NOT NULL,
                    alert_severity TEXT NOT NULL,
                    alert_codes TEXT NOT NULL,
                    alert_reasons TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS anomalies (
                    id TEXT PRIMARY KEY,
                    detected_at TEXT NOT NULL,
                    fecha TEXT,
                    sistema TEXT,
                    station_id TEXT,
                    estacion TEXT,
                    tipo_estacion TEXT,
                    vol_util_max_hm3 REAL,
                    nivel_embalse_msnm REAL,
                    volumen_util_hm3 REAL,
                    motivo_anomalia TEXT NOT NULL,
                    raw_payload TEXT
                )
                """
            )
            conn.commit()

    def save_telemetry(self, payload: TelemetryIn) -> TelemetryRecord:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        record_id = build_telemetry_doc_id(payload.station_id, payload.fecha)
        is_alert, severity, codes, reasons = evaluate_alerts(
            porcentaje_llenado=payload.porcentaje_llenado,
            precipitacion_mm=payload.precipitacion_mm,
            nasa_precip_mm=payload.nasa_precip_mm,
            senamhi_precip_mm=payload.senamhi_precip_mm,
        )

        record = TelemetryRecord(
            id=record_id,
            ingested_at=now_iso,
            is_alert=is_alert,
            alert_severity=severity,
            alert_codes=codes,
            alert_reasons=reasons,
            **payload.model_dump(),
        )

        doc_id = build_station_doc_id(payload.station_id)
        last_reading = LastReading(
            fecha=payload.fecha,
            ingested_at=now_iso,
            nivel_embalse_msnm=payload.nivel_embalse_msnm,
            volumen_util_hm3=payload.volumen_util_hm3,
            porcentaje_llenado=payload.porcentaje_llenado,
            caudal_ingreso_m3s=payload.caudal_ingreso_m3s,
            caudal_descarga_m3s=payload.caudal_descarga_m3s,
            precipitacion_mm=payload.precipitacion_mm,
            evaporacion_mm=payload.evaporacion_mm,
            nasa_precip_mm=payload.nasa_precip_mm,
            nasa_temp_c=payload.nasa_temp_c,
            nasa_tmax_c=payload.nasa_tmax_c,
            nasa_tmin_c=payload.nasa_tmin_c,
            nasa_rh_pct=payload.nasa_rh_pct,
            nasa_rad_mj_m2=payload.nasa_rad_mj_m2,
            senamhi_precip_mm=payload.senamhi_precip_mm,
            senamhi_tmax_c=payload.senamhi_tmax_c,
            senamhi_tmin_c=payload.senamhi_tmin_c,
        )

        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO telemetry (
                    id, fecha, sistema, station_id, estacion, tipo_estacion,
                    ingested_at, vol_util_max_hm3, nivel_embalse_msnm,
                    volumen_util_hm3, porcentaje_llenado, caudal_ingreso_m3s,
                    caudal_descarga_m3s, precipitacion_mm, evaporacion_mm,
                    nasa_precip_mm, nasa_temp_c, nasa_tmax_c, nasa_tmin_c,
                    nasa_rh_pct, nasa_rad_mj_m2, senamhi_precip_mm,
                    senamhi_tmax_c, senamhi_tmin_c,
                    is_alert, alert_severity, alert_codes, alert_reasons
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    sistema = excluded.sistema,
                    estacion = excluded.estacion,
                    tipo_estacion = excluded.tipo_estacion,
                    ingested_at = excluded.ingested_at,
                    vol_util_max_hm3 = excluded.vol_util_max_hm3,
                    nivel_embalse_msnm = excluded.nivel_embalse_msnm,
                    volumen_util_hm3 = excluded.volumen_util_hm3,
                    porcentaje_llenado = excluded.porcentaje_llenado,
                    caudal_ingreso_m3s = excluded.caudal_ingreso_m3s,
                    caudal_descarga_m3s = excluded.caudal_descarga_m3s,
                    precipitacion_mm = excluded.precipitacion_mm,
                    evaporacion_mm = excluded.evaporacion_mm,
                    nasa_precip_mm = excluded.nasa_precip_mm,
                    nasa_temp_c = excluded.nasa_temp_c,
                    nasa_tmax_c = excluded.nasa_tmax_c,
                    nasa_tmin_c = excluded.nasa_tmin_c,
                    nasa_rh_pct = excluded.nasa_rh_pct,
                    nasa_rad_mj_m2 = excluded.nasa_rad_mj_m2,
                    senamhi_precip_mm = excluded.senamhi_precip_mm,
                    senamhi_tmax_c = excluded.senamhi_tmax_c,
                    senamhi_tmin_c = excluded.senamhi_tmin_c,
                    is_alert = excluded.is_alert,
                    alert_severity = excluded.alert_severity,
                    alert_codes = excluded.alert_codes,
                    alert_reasons = excluded.alert_reasons
                """,
                (
                    record.id,
                    record.fecha,
                    record.sistema,
                    record.station_id,
                    record.estacion,
                    record.tipo_estacion,
                    record.ingested_at,
                    record.vol_util_max_hm3,
                    record.nivel_embalse_msnm,
                    record.volumen_util_hm3,
                    record.porcentaje_llenado,
                    record.caudal_ingreso_m3s,
                    record.caudal_descarga_m3s,
                    record.precipitacion_mm,
                    record.evaporacion_mm,
                    record.nasa_precip_mm,
                    record.nasa_temp_c,
                    record.nasa_tmax_c,
                    record.nasa_tmin_c,
                    record.nasa_rh_pct,
                    record.nasa_rad_mj_m2,
                    record.senamhi_precip_mm,
                    record.senamhi_tmax_c,
                    record.senamhi_tmin_c,
                    int(record.is_alert),
                    record.alert_severity,
                    json.dumps(record.alert_codes, ensure_ascii=False),
                    json.dumps(record.alert_reasons, ensure_ascii=False),
                ),
            )
            # Solo actualizar stations.last_reading si la fecha hidrologica es >= a la existente
            existing_st = conn.execute(
                "SELECT last_reading FROM stations WHERE document_id = ?",
                (doc_id,),
            ).fetchone()
            existing_fecha = (
                json.loads(existing_st["last_reading"]).get("fecha")
                if existing_st and existing_st["last_reading"]
                else None
            )
            if existing_fecha is None or record.fecha >= existing_fecha:
                conn.execute(
                    """
                    INSERT INTO stations (
                        document_id, sistema, station_id, estacion, tipo_estacion,
                        vol_util_max_hm3, last_reading, is_alert, alert_severity,
                        alert_codes, alert_reasons, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(document_id) DO UPDATE SET
                        estacion = excluded.estacion,
                        vol_util_max_hm3 = COALESCE(excluded.vol_util_max_hm3, stations.vol_util_max_hm3),
                        last_reading = excluded.last_reading,
                        is_alert = excluded.is_alert,
                        alert_severity = excluded.alert_severity,
                        alert_codes = excluded.alert_codes,
                        alert_reasons = excluded.alert_reasons,
                        updated_at = excluded.updated_at
                    """,
                    (
                        doc_id,
                        record.sistema,
                        record.station_id,
                        record.estacion,
                        record.tipo_estacion,
                        record.vol_util_max_hm3,
                        last_reading.model_dump_json(),
                        int(record.is_alert),
                        record.alert_severity,
                        json.dumps(record.alert_codes, ensure_ascii=False),
                        json.dumps(record.alert_reasons, ensure_ascii=False),
                        now_iso,
                    ),
                )
            conn.commit()

        return record

    def list_telemetry(
        self,
        sistema: str | None = None,
        station_id: str | None = None,
        tipo_estacion: str | None = None,
        only_alerts: bool = False,
        fecha_inicio: str | None = None,
        fecha_fin: str | None = None,
        limit: int = 100,
    ) -> list[TelemetryRecord]:
        clauses: list[str] = []
        params: list[Any] = []

        if sistema:
            clauses.append("sistema = ?")
            params.append(sistema)
        if station_id:
            clauses.append("station_id = ?")
            params.append(station_id)
        if tipo_estacion:
            clauses.append("tipo_estacion = ?")
            params.append(tipo_estacion)
        if only_alerts:
            clauses.append("is_alert = 1")
        if fecha_inicio:
            clauses.append("fecha >= ?")
            params.append(fecha_inicio)
        if fecha_fin:
            clauses.append("fecha <= ?")
            params.append(fecha_fin)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = (
            f"SELECT * FROM telemetry {where_sql} "
            "ORDER BY fecha DESC, ingested_at DESC, rowid DESC LIMIT ?"
        )
        params.append(limit)

        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()

        return [
            TelemetryRecord(
                id=row["id"],
                fecha=row["fecha"],
                sistema=row["sistema"],
                station_id=row["station_id"],
                estacion=row["estacion"],
                tipo_estacion=row["tipo_estacion"],
                ingested_at=row["ingested_at"],
                vol_util_max_hm3=row["vol_util_max_hm3"],
                nivel_embalse_msnm=row["nivel_embalse_msnm"],
                volumen_util_hm3=row["volumen_util_hm3"],
                porcentaje_llenado=row["porcentaje_llenado"],
                caudal_ingreso_m3s=row["caudal_ingreso_m3s"],
                caudal_descarga_m3s=row["caudal_descarga_m3s"],
                precipitacion_mm=row["precipitacion_mm"],
                evaporacion_mm=row["evaporacion_mm"],
                nasa_precip_mm=row["nasa_precip_mm"],
                nasa_temp_c=row["nasa_temp_c"],
                nasa_tmax_c=row["nasa_tmax_c"],
                nasa_tmin_c=row["nasa_tmin_c"],
                nasa_rh_pct=row["nasa_rh_pct"],
                nasa_rad_mj_m2=row["nasa_rad_mj_m2"],
                senamhi_precip_mm=row["senamhi_precip_mm"],
                senamhi_tmax_c=row["senamhi_tmax_c"],
                senamhi_tmin_c=row["senamhi_tmin_c"],
                is_alert=bool(row["is_alert"]),
                alert_severity=row["alert_severity"],
                alert_codes=json.loads(row["alert_codes"]),
                alert_reasons=json.loads(row["alert_reasons"]),
            )
            for row in rows
        ]

    def list_stations(
        self,
        sistema: str | None = None,
        tipo_estacion: str | None = None,
    ) -> list[StationStatus]:
        clauses: list[str] = []
        params: list[Any] = []
        if sistema:
            clauses.append("sistema = ?")
            params.append(sistema)
        if tipo_estacion:
            clauses.append("tipo_estacion = ?")
            params.append(tipo_estacion)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        query = f"SELECT * FROM stations {where_sql} ORDER BY sistema ASC, station_id ASC"

        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()

        return [
            StationStatus(
                document_id=row["document_id"],
                sistema=row["sistema"],
                station_id=row["station_id"],
                estacion=row["estacion"],
                tipo_estacion=row["tipo_estacion"],
                vol_util_max_hm3=row["vol_util_max_hm3"],
                last_reading=LastReading.model_validate_json(row["last_reading"]),
                is_alert=bool(row["is_alert"]),
                alert_severity=row["alert_severity"],
                alert_codes=json.loads(row["alert_codes"]),
                alert_reasons=json.loads(row["alert_reasons"]),
                updated_at=row["updated_at"],
            )
            for row in rows
        ]

    def get_summary(self) -> SummaryResponse:
        stations = self.list_stations()
        represas_count = sum(1 for s in stations if s.tipo_estacion == "represa")
        bocatomas_count = sum(1 for s in stations if s.tipo_estacion == "bocatoma")

        vol_by_sys: dict[str, dict[str, float]] = defaultdict(
            lambda: {"cur_vol": 0.0, "max_vol": 0.0, "stations": 0.0}
        )
        for st in stations:
            bucket = vol_by_sys[st.sistema]
            bucket["stations"] += 1
            if st.tipo_estacion == "represa":
                bucket["cur_vol"] += float(st.last_reading.volumen_util_hm3 or 0.0)
                bucket["max_vol"] += float(st.vol_util_max_hm3 or 0.0)

        with self._connect() as conn:
            rows = conn.execute(
                """
                SELECT
                    sistema,
                    COUNT(*) AS total_lecturas,
                    SUM(is_alert) AS total_alertas,
                    SUM(CASE WHEN alert_severity = 'CRITICA' THEN 1 ELSE 0 END) AS alertas_criticas,
                    AVG(porcentaje_llenado) AS avg_fill,
                    AVG(caudal_descarga_m3s) AS avg_outflow,
                    AVG(precipitacion_mm) AS avg_precip
                FROM telemetry
                GROUP BY sistema
                ORDER BY sistema ASC
                """
            ).fetchall()

        por_sistema: list[SystemSummary] = []
        total_lecturas = 0
        total_alertas = 0
        alertas_criticas = 0
        total_cur_vol = 0.0
        total_max_vol = 0.0

        for row in rows:
            sys_name = row["sistema"]
            cnt = int(row["total_lecturas"])
            alerts = int(row["total_alertas"] or 0)
            crit = int(row["alertas_criticas"] or 0)
            total_lecturas += cnt
            total_alertas += alerts
            alertas_criticas += crit

            sb = vol_by_sys[sys_name]
            cur_vol = round(sb["cur_vol"], 3)
            max_vol = round(sb["max_vol"], 3)
            total_cur_vol += cur_vol
            total_max_vol += max_vol
            cur_fill = round((cur_vol / max_vol) * 100.0, 2) if max_vol > 0 else 0.0

            por_sistema.append(
                SystemSummary(
                    sistema=sys_name,
                    total_lecturas=cnt,
                    total_estaciones=int(sb["stations"]),
                    total_alertas=alerts,
                    alertas_criticas=crit,
                    porcentaje_alertas=round((alerts / cnt) * 100.0, 2) if cnt else 0.0,
                    volumen_util_actual_hm3=cur_vol,
                    vol_util_max_total_hm3=max_vol,
                    porcentaje_llenado_actual=cur_fill,
                    promedio_porcentaje_llenado=round(float(row["avg_fill"]), 2)
                    if row["avg_fill"] is not None
                    else None,
                    promedio_caudal_descarga_m3s=round(float(row["avg_outflow"]), 2)
                    if row["avg_outflow"] is not None
                    else None,
                    promedio_precipitacion_mm=round(float(row["avg_precip"]), 2)
                    if row["avg_precip"] is not None
                    else None,
                )
            )

        alert_pct = (
            round((total_alertas / total_lecturas) * 100.0, 2)
            if total_lecturas
            else 0.0
        )
        global_fill = (
            round((total_cur_vol / total_max_vol) * 100.0, 2)
            if total_max_vol > 0
            else 0.0
        )
        return SummaryResponse(
            total_lecturas=total_lecturas,
            total_estaciones=len(stations),
            represas_count=represas_count,
            bocatomas_count=bocatomas_count,
            total_alertas=total_alertas,
            alertas_criticas=alertas_criticas,
            porcentaje_alertas=alert_pct,
            volumen_util_actual_hm3=round(total_cur_vol, 3),
            vol_util_max_total_hm3=round(total_max_vol, 3),
            porcentaje_llenado_global=global_fill,
            por_sistema=por_sistema,
        )

    def save_live_anomaly(self, anomaly: AnomalyRecord) -> AnomalyRecord:
        now_iso = anomaly.detected_at or datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )
        saved = anomaly.model_copy(update={"source": "live_api", "detected_at": now_iso})
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO anomalies (
                    id, detected_at, fecha, sistema, station_id, estacion,
                    tipo_estacion, vol_util_max_hm3, nivel_embalse_msnm,
                    volumen_util_hm3, motivo_anomalia, raw_payload
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    str(uuid.uuid4()),
                    saved.detected_at,
                    saved.fecha,
                    saved.sistema,
                    saved.station_id,
                    saved.estacion,
                    saved.tipo_estacion,
                    saved.vol_util_max_hm3,
                    saved.nivel_embalse_msnm,
                    saved.volumen_util_hm3,
                    saved.motivo_anomalia,
                    json.dumps(saved.raw_payload, ensure_ascii=False)
                    if saved.raw_payload is not None
                    else None,
                ),
            )
            conn.commit()
        return saved

    def list_live_anomalies(self, limit: int = 200) -> list[AnomalyRecord]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT * FROM anomalies ORDER BY detected_at DESC, rowid DESC LIMIT ?",
                (limit,),
            ).fetchall()

        return [
            AnomalyRecord(
                source="live_api",
                detected_at=row["detected_at"],
                fecha=row["fecha"],
                sistema=row["sistema"],
                station_id=row["station_id"],
                estacion=row["estacion"],
                tipo_estacion=row["tipo_estacion"],
                vol_util_max_hm3=row["vol_util_max_hm3"],
                nivel_embalse_msnm=row["nivel_embalse_msnm"],
                volumen_util_hm3=row["volumen_util_hm3"],
                motivo_anomalia=row["motivo_anomalia"],
                raw_payload=json.loads(row["raw_payload"])
                if row["raw_payload"]
                else None,
            )
            for row in rows
        ]


def _opt_float_csv(val: Any) -> float | None:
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


def _is_quota_error(exc: Exception) -> bool:
    name = exc.__class__.__name__
    msg = str(exc)
    return name == "ResourceExhausted" or "429" in msg or "Quota exceeded" in msg


class FirestoreRepository(TelemetryRepository):
    """Repositorio Cloud Firestore con cache TTL en memoria y circuit breaker ante 429."""

    TELEMETRY_COLLECTION = "telemetry"
    STATIONS_COLLECTION = "stations"
    ANOMALIES_COLLECTION = "anomalies"

    def __init__(
        self,
        project_id: str | None = None,
        client: Any = None,
        cache_ttl_seconds: float | None = None,
    ) -> None:
        if client is not None:
            self.client = client
        else:
            from google.cloud import firestore  # lazy import para portabilidad en modo local

            self.client = (
                firestore.Client(project=project_id) if project_id else firestore.Client()
            )
        self._cache_ttl = (
            cache_ttl_seconds
            if cache_ttl_seconds is not None
            else get_firestore_cache_ttl_seconds()
        )
        self._lock = threading.RLock()
        self._telemetry_by_id: dict[str, TelemetryRecord] = {}
        self._telemetry_loaded_at: float | None = None
        self._stations_by_id: dict[str, StationStatus] = {}
        self._stations_loaded_at: float | None = None
        self._summary_cache: tuple[float, SummaryResponse] | None = None
        self._live_anomalies_cache: list[AnomalyRecord] | None = None
        self._anomalies_loaded_at: float | None = None
        self._fallback_until: float = 0.0

    def _is_fallback_active(self) -> bool:
        return time.monotonic() < self._fallback_until

    def get_effective_storage_mode(self) -> str:
        with self._lock:
            if self._is_fallback_active():
                return "firestore (fallback-cache-429)"
            return "firestore"

    def _load_csv_fallback_dataset(self) -> None:
        """Carga las 3,681 filas limpias multi-fuente en memoria sin consultar Firestore."""
        csv_path = get_multisource_csv_path()
        if not csv_path.exists():
            return

        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        telemetry_map: dict[str, TelemetryRecord] = {}
        latest_by_station: dict[str, TelemetryRecord] = {}

        with csv_path.open("r", encoding="utf-8-sig", newline="") as fh:
            for row in csv.DictReader(fh):
                fecha = row["fecha"].strip()
                station_id = row["station_id"].strip()
                pct = _opt_float_csv(row.get("porcentaje_llenado"))
                precip = _opt_float_csv(row.get("precipitacion_mm"))
                nasa_p = _opt_float_csv(row.get("nasa_precip_mm"))
                sen_p = _opt_float_csv(row.get("senamhi_precip_mm"))

                is_alert, severity, codes, reasons = evaluate_alerts(
                    porcentaje_llenado=pct,
                    precipitacion_mm=precip,
                    nasa_precip_mm=nasa_p,
                    senamhi_precip_mm=sen_p,
                )
                doc_id = build_telemetry_doc_id(station_id, fecha)
                rec = TelemetryRecord(
                    id=doc_id,
                    fecha=fecha,
                    sistema=row["sistema"].strip(),
                    station_id=station_id,
                    estacion=row["estacion"].strip(),
                    tipo_estacion=row["tipo_estacion"].strip(),
                    ingested_at=now_iso,
                    vol_util_max_hm3=_opt_float_csv(row.get("vol_util_max_hm3")),
                    nivel_embalse_msnm=_opt_float_csv(row.get("nivel_embalse_msnm")),
                    volumen_util_hm3=_opt_float_csv(row.get("volumen_util_hm3")),
                    porcentaje_llenado=pct,
                    caudal_ingreso_m3s=_opt_float_csv(row.get("caudal_ingreso_m3s")),
                    caudal_descarga_m3s=_opt_float_csv(row.get("caudal_descarga_m3s")),
                    precipitacion_mm=precip,
                    evaporacion_mm=_opt_float_csv(row.get("evaporacion_mm")),
                    nasa_precip_mm=nasa_p,
                    nasa_temp_c=_opt_float_csv(row.get("nasa_temp_c")),
                    nasa_tmax_c=_opt_float_csv(row.get("nasa_tmax_c")),
                    nasa_tmin_c=_opt_float_csv(row.get("nasa_tmin_c")),
                    nasa_rh_pct=_opt_float_csv(row.get("nasa_rh_pct")),
                    nasa_rad_mj_m2=_opt_float_csv(row.get("nasa_rad_mj_m2")),
                    senamhi_precip_mm=sen_p,
                    senamhi_tmax_c=_opt_float_csv(row.get("senamhi_tmax_c")),
                    senamhi_tmin_c=_opt_float_csv(row.get("senamhi_tmin_c")),
                    is_alert=is_alert,
                    alert_severity=severity,
                    alert_codes=codes,
                    alert_reasons=reasons,
                )
                telemetry_map[doc_id] = rec
                prev = latest_by_station.get(station_id)
                if prev is None or fecha >= prev.fecha:
                    latest_by_station[station_id] = rec

        stations_map: dict[str, StationStatus] = {}
        for station_id, latest in latest_by_station.items():
            st_doc_id = build_station_doc_id(station_id)
            stations_map[st_doc_id] = StationStatus(
                document_id=st_doc_id,
                sistema=latest.sistema,
                station_id=latest.station_id,
                estacion=latest.estacion,
                tipo_estacion=latest.tipo_estacion,
                vol_util_max_hm3=latest.vol_util_max_hm3,
                last_reading=LastReading(
                    fecha=latest.fecha,
                    ingested_at=latest.ingested_at,
                    nivel_embalse_msnm=latest.nivel_embalse_msnm,
                    volumen_util_hm3=latest.volumen_util_hm3,
                    porcentaje_llenado=latest.porcentaje_llenado,
                    caudal_ingreso_m3s=latest.caudal_ingreso_m3s,
                    caudal_descarga_m3s=latest.caudal_descarga_m3s,
                    precipitacion_mm=latest.precipitacion_mm,
                    evaporacion_mm=latest.evaporacion_mm,
                    nasa_precip_mm=latest.nasa_precip_mm,
                    nasa_temp_c=latest.nasa_temp_c,
                    nasa_tmax_c=latest.nasa_tmax_c,
                    nasa_tmin_c=latest.nasa_tmin_c,
                    nasa_rh_pct=latest.nasa_rh_pct,
                    nasa_rad_mj_m2=latest.nasa_rad_mj_m2,
                    senamhi_precip_mm=latest.senamhi_precip_mm,
                    senamhi_tmax_c=latest.senamhi_tmax_c,
                    senamhi_tmin_c=latest.senamhi_tmin_c,
                ),
                is_alert=latest.is_alert,
                alert_severity=latest.alert_severity,
                alert_codes=latest.alert_codes,
                alert_reasons=latest.alert_reasons,
                updated_at=latest.ingested_at,
            )

        now = time.monotonic()
        self._telemetry_by_id = telemetry_map
        self._telemetry_loaded_at = now
        self._stations_by_id = stations_map
        self._stations_loaded_at = now
        if self._live_anomalies_cache is None:
            self._live_anomalies_cache = []
            self._anomalies_loaded_at = now
        self._summary_cache = None

    def _activate_fallback_429(self) -> None:
        now = time.monotonic()
        self._fallback_until = now + self._cache_ttl
        if not self._telemetry_by_id:
            self._load_csv_fallback_dataset()

    def _ensure_telemetry_loaded(self) -> None:
        now = time.monotonic()
        if (
            self._telemetry_loaded_at is not None
            and (now - self._telemetry_loaded_at) < self._cache_ttl
        ):
            return
        if self._is_fallback_active():
            if not self._telemetry_by_id:
                self._load_csv_fallback_dataset()
            return
        try:
            loaded: dict[str, TelemetryRecord] = {}
            for snap in self.client.collection(self.TELEMETRY_COLLECTION).stream():
                data = snap.to_dict() or {}
                loaded[snap.id] = TelemetryRecord(id=snap.id, **data)
            self._telemetry_by_id = loaded
            self._telemetry_loaded_at = time.monotonic()
            self._summary_cache = None
        except Exception as exc:  # noqa: BLE001
            if _is_quota_error(exc):
                self._activate_fallback_429()
            else:
                raise

    def _ensure_stations_loaded(self) -> None:
        now = time.monotonic()
        if (
            self._stations_loaded_at is not None
            and (now - self._stations_loaded_at) < self._cache_ttl
        ):
            return
        if self._is_fallback_active():
            if not self._stations_by_id:
                self._load_csv_fallback_dataset()
            return
        try:
            loaded: dict[str, StationStatus] = {}
            for snap in self.client.collection(self.STATIONS_COLLECTION).stream():
                data = snap.to_dict() or {}
                loaded[snap.id] = StationStatus(
                    document_id=snap.id,
                    sistema=data["sistema"],
                    station_id=data["station_id"],
                    estacion=data["estacion"],
                    tipo_estacion=data["tipo_estacion"],
                    vol_util_max_hm3=data.get("vol_util_max_hm3"),
                    last_reading=LastReading(**data["last_reading"]),
                    is_alert=bool(data.get("is_alert", False)),
                    alert_severity=data.get("alert_severity", "NORMAL"),
                    alert_codes=list(data.get("alert_codes", [])),
                    alert_reasons=list(data.get("alert_reasons", [])),
                    updated_at=data["updated_at"],
                )
            self._stations_by_id = loaded
            self._stations_loaded_at = time.monotonic()
        except Exception as exc:  # noqa: BLE001
            if _is_quota_error(exc):
                self._activate_fallback_429()
            else:
                raise

    def _hot_update_caches(self, record: TelemetryRecord) -> None:
        """Actualiza la cache en caliente tras un POST sin re-escanear Firestore."""
        doc_id = record.id
        if self._telemetry_loaded_at is not None:
            self._telemetry_by_id[doc_id] = record

        st_doc_id = build_station_doc_id(record.station_id)
        if self._stations_loaded_at is not None:
            existing = self._stations_by_id.get(st_doc_id)
            if existing is None or record.fecha >= existing.last_reading.fecha:
                self._stations_by_id[st_doc_id] = StationStatus(
                    document_id=st_doc_id,
                    sistema=record.sistema,
                    station_id=record.station_id,
                    estacion=record.estacion,
                    tipo_estacion=record.tipo_estacion,
                    vol_util_max_hm3=record.vol_util_max_hm3
                    if record.vol_util_max_hm3 is not None
                    else (existing.vol_util_max_hm3 if existing else None),
                    last_reading=LastReading(
                        fecha=record.fecha,
                        ingested_at=record.ingested_at,
                        nivel_embalse_msnm=record.nivel_embalse_msnm,
                        volumen_util_hm3=record.volumen_util_hm3,
                        porcentaje_llenado=record.porcentaje_llenado,
                        caudal_ingreso_m3s=record.caudal_ingreso_m3s,
                        caudal_descarga_m3s=record.caudal_descarga_m3s,
                        precipitacion_mm=record.precipitacion_mm,
                        evaporacion_mm=record.evaporacion_mm,
                        nasa_precip_mm=record.nasa_precip_mm,
                        nasa_temp_c=record.nasa_temp_c,
                        nasa_tmax_c=record.nasa_tmax_c,
                        nasa_tmin_c=record.nasa_tmin_c,
                        nasa_rh_pct=record.nasa_rh_pct,
                        nasa_rad_mj_m2=record.nasa_rad_mj_m2,
                        senamhi_precip_mm=record.senamhi_precip_mm,
                        senamhi_tmax_c=record.senamhi_tmax_c,
                        senamhi_tmin_c=record.senamhi_tmin_c,
                    ),
                    is_alert=record.is_alert,
                    alert_severity=record.alert_severity,
                    alert_codes=record.alert_codes,
                    alert_reasons=record.alert_reasons,
                    updated_at=record.ingested_at,
                )
        self._summary_cache = None

    def save_telemetry(self, payload: TelemetryIn) -> TelemetryRecord:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        is_alert, severity, codes, reasons = evaluate_alerts(
            porcentaje_llenado=payload.porcentaje_llenado,
            precipitacion_mm=payload.precipitacion_mm,
            nasa_precip_mm=payload.nasa_precip_mm,
            senamhi_precip_mm=payload.senamhi_precip_mm,
        )

        doc_id = build_telemetry_doc_id(payload.station_id, payload.fecha)
        record = TelemetryRecord(
            id=doc_id,
            ingested_at=now_iso,
            is_alert=is_alert,
            alert_severity=severity,
            alert_codes=codes,
            alert_reasons=reasons,
            **payload.model_dump(),
        )

        with self._lock:
            if not self._is_fallback_active():
                try:
                    doc_ref = self.client.collection(self.TELEMETRY_COLLECTION).document(doc_id)
                    doc_ref.set(record.model_dump(exclude={"id"}))

                    station_doc_id = build_station_doc_id(payload.station_id)
                    station_ref = self.client.collection(self.STATIONS_COLLECTION).document(
                        station_doc_id
                    )
                    cached_st = self._stations_by_id.get(station_doc_id)
                    if cached_st is not None:
                        existing_fecha = cached_st.last_reading.fecha
                    else:
                        existing_snap = station_ref.get()
                        existing_fecha = (
                            ((existing_snap.to_dict() or {}).get("last_reading") or {}).get("fecha")
                            if existing_snap.exists
                            else None
                        )
                    if existing_fecha is None or payload.fecha >= existing_fecha:
                        station_payload: dict[str, Any] = {
                            "sistema": payload.sistema,
                            "station_id": payload.station_id,
                            "estacion": payload.estacion,
                            "tipo_estacion": payload.tipo_estacion,
                            "last_reading": {
                                "fecha": payload.fecha,
                                "ingested_at": now_iso,
                                "nivel_embalse_msnm": payload.nivel_embalse_msnm,
                                "volumen_util_hm3": payload.volumen_util_hm3,
                                "porcentaje_llenado": payload.porcentaje_llenado,
                                "caudal_ingreso_m3s": payload.caudal_ingreso_m3s,
                                "caudal_descarga_m3s": payload.caudal_descarga_m3s,
                                "precipitacion_mm": payload.precipitacion_mm,
                                "evaporacion_mm": payload.evaporacion_mm,
                                "nasa_precip_mm": payload.nasa_precip_mm,
                                "nasa_temp_c": payload.nasa_temp_c,
                                "nasa_tmax_c": payload.nasa_tmax_c,
                                "nasa_tmin_c": payload.nasa_tmin_c,
                                "nasa_rh_pct": payload.nasa_rh_pct,
                                "nasa_rad_mj_m2": payload.nasa_rad_mj_m2,
                                "senamhi_precip_mm": payload.senamhi_precip_mm,
                                "senamhi_tmax_c": payload.senamhi_tmax_c,
                                "senamhi_tmin_c": payload.senamhi_tmin_c,
                            },
                            "is_alert": is_alert,
                            "alert_severity": severity,
                            "alert_codes": codes,
                            "alert_reasons": reasons,
                            "updated_at": now_iso,
                        }
                        if payload.vol_util_max_hm3 is not None:
                            station_payload["vol_util_max_hm3"] = payload.vol_util_max_hm3
                        station_ref.set(station_payload, merge=True)
                except Exception as exc:  # noqa: BLE001
                    if _is_quota_error(exc):
                        self._activate_fallback_429()
                    else:
                        raise

            self._hot_update_caches(record)
        return record

    def list_telemetry(
        self,
        sistema: str | None = None,
        station_id: str | None = None,
        tipo_estacion: str | None = None,
        only_alerts: bool = False,
        fecha_inicio: str | None = None,
        fecha_fin: str | None = None,
        limit: int = 100,
    ) -> list[TelemetryRecord]:
        with self._lock:
            self._ensure_telemetry_loaded()
            records = list(self._telemetry_by_id.values())

        filtered: list[TelemetryRecord] = []
        for rec in records:
            if sistema and rec.sistema != sistema:
                continue
            if station_id and rec.station_id != station_id:
                continue
            if tipo_estacion and rec.tipo_estacion != tipo_estacion:
                continue
            if only_alerts and not rec.is_alert:
                continue
            if fecha_inicio and rec.fecha < fecha_inicio:
                continue
            if fecha_fin and rec.fecha > fecha_fin:
                continue
            filtered.append(rec)

        filtered.sort(key=lambda r: (r.fecha, r.ingested_at), reverse=True)
        return filtered[:limit]

    def list_stations(
        self,
        sistema: str | None = None,
        tipo_estacion: str | None = None,
    ) -> list[StationStatus]:
        with self._lock:
            self._ensure_stations_loaded()
            stations = list(self._stations_by_id.values())

        result = [
            s
            for s in stations
            if (not sistema or s.sistema == sistema)
            and (not tipo_estacion or s.tipo_estacion == tipo_estacion)
        ]
        result.sort(key=lambda s: (s.sistema, s.station_id))
        return result

    def get_summary(self) -> SummaryResponse:
        with self._lock:
            now = time.monotonic()
            if (
                self._summary_cache
                and (now - self._summary_cache[0]) < self._cache_ttl
            ):
                return self._summary_cache[1]

            self._ensure_stations_loaded()
            self._ensure_telemetry_loaded()
            stations = sorted(
                self._stations_by_id.values(), key=lambda s: (s.sistema, s.station_id)
            )
            records = list(self._telemetry_by_id.values())

        represas_count = sum(1 for s in stations if s.tipo_estacion == "represa")
        bocatomas_count = sum(1 for s in stations if s.tipo_estacion == "bocatoma")

        vol_by_sys: dict[str, dict[str, float]] = defaultdict(
            lambda: {"cur_vol": 0.0, "max_vol": 0.0, "stations": 0.0}
        )
        for st in stations:
            bucket = vol_by_sys[st.sistema]
            bucket["stations"] += 1
            if st.tipo_estacion == "represa":
                bucket["cur_vol"] += float(st.last_reading.volumen_util_hm3 or 0.0)
                bucket["max_vol"] += float(st.vol_util_max_hm3 or 0.0)

        agg: dict[str, dict[str, float]] = defaultdict(
            lambda: {
                "count": 0.0,
                "alerts": 0.0,
                "crit": 0.0,
                "sum_fill": 0.0,
                "cnt_fill": 0.0,
                "sum_out": 0.0,
                "cnt_out": 0.0,
                "sum_prec": 0.0,
                "cnt_prec": 0.0,
            }
        )
        for rec in records:
            b = agg[rec.sistema]
            b["count"] += 1
            if rec.is_alert:
                b["alerts"] += 1
            if rec.alert_severity == "CRITICA":
                b["crit"] += 1
            if rec.porcentaje_llenado is not None:
                b["sum_fill"] += float(rec.porcentaje_llenado)
                b["cnt_fill"] += 1
            if rec.caudal_descarga_m3s is not None:
                b["sum_out"] += float(rec.caudal_descarga_m3s)
                b["cnt_out"] += 1
            if rec.precipitacion_mm is not None:
                b["sum_prec"] += float(rec.precipitacion_mm)
                b["cnt_prec"] += 1

        por_sistema: list[SystemSummary] = []
        total_lecturas = 0
        total_alertas = 0
        alertas_criticas = 0
        total_cur_vol = 0.0
        total_max_vol = 0.0

        for sys_name in sorted(agg.keys()):
            b = agg[sys_name]
            cnt = int(b["count"])
            alerts = int(b["alerts"])
            crit = int(b["crit"])
            total_lecturas += cnt
            total_alertas += alerts
            alertas_criticas += crit

            sb = vol_by_sys[sys_name]
            cur_vol = round(sb["cur_vol"], 3)
            max_vol = round(sb["max_vol"], 3)
            total_cur_vol += cur_vol
            total_max_vol += max_vol
            cur_fill = round((cur_vol / max_vol) * 100.0, 2) if max_vol > 0 else 0.0

            por_sistema.append(
                SystemSummary(
                    sistema=sys_name,
                    total_lecturas=cnt,
                    total_estaciones=int(sb["stations"]),
                    total_alertas=alerts,
                    alertas_criticas=crit,
                    porcentaje_alertas=round((alerts / cnt) * 100.0, 2) if cnt else 0.0,
                    volumen_util_actual_hm3=cur_vol,
                    vol_util_max_total_hm3=max_vol,
                    porcentaje_llenado_actual=cur_fill,
                    promedio_porcentaje_llenado=round(b["sum_fill"] / b["cnt_fill"], 2)
                    if b["cnt_fill"]
                    else None,
                    promedio_caudal_descarga_m3s=round(b["sum_out"] / b["cnt_out"], 2)
                    if b["cnt_out"]
                    else None,
                    promedio_precipitacion_mm=round(b["sum_prec"] / b["cnt_prec"], 2)
                    if b["cnt_prec"]
                    else None,
                )
            )

        alert_pct = (
            round((total_alertas / total_lecturas) * 100.0, 2)
            if total_lecturas
            else 0.0
        )
        global_fill = (
            round((total_cur_vol / total_max_vol) * 100.0, 2)
            if total_max_vol > 0
            else 0.0
        )
        summary = SummaryResponse(
            total_lecturas=total_lecturas,
            total_estaciones=len(stations),
            represas_count=represas_count,
            bocatomas_count=bocatomas_count,
            total_alertas=total_alertas,
            alertas_criticas=alertas_criticas,
            porcentaje_alertas=alert_pct,
            volumen_util_actual_hm3=round(total_cur_vol, 3),
            vol_util_max_total_hm3=round(total_max_vol, 3),
            porcentaje_llenado_global=global_fill,
            por_sistema=por_sistema,
        )
        with self._lock:
            self._summary_cache = (time.monotonic(), summary)
        return summary

    def save_live_anomaly(self, anomaly: AnomalyRecord) -> AnomalyRecord:
        now_iso = anomaly.detected_at or datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )
        saved = anomaly.model_copy(update={"source": "live_api", "detected_at": now_iso})
        with self._lock:
            if not self._is_fallback_active():
                try:
                    self.client.collection(self.ANOMALIES_COLLECTION).document().set(
                        saved.model_dump()
                    )
                except Exception as exc:  # noqa: BLE001
                    if _is_quota_error(exc):
                        self._activate_fallback_429()
                    else:
                        raise
            if self._live_anomalies_cache is not None:
                self._live_anomalies_cache.insert(0, saved)
        return saved

    def list_live_anomalies(self, limit: int = 200) -> list[AnomalyRecord]:
        with self._lock:
            now = time.monotonic()
            if (
                self._live_anomalies_cache is not None
                and self._anomalies_loaded_at is not None
                and (now - self._anomalies_loaded_at) < self._cache_ttl
            ):
                return self._live_anomalies_cache[:limit]
            if self._is_fallback_active():
                return (self._live_anomalies_cache or [])[:limit]
            try:
                results: list[AnomalyRecord] = []
                for snap in self.client.collection(self.ANOMALIES_COLLECTION).stream():
                    data = snap.to_dict() or {}
                    results.append(AnomalyRecord(**data))
                results.sort(key=lambda a: a.detected_at or "", reverse=True)
                self._live_anomalies_cache = results
                self._anomalies_loaded_at = time.monotonic()
                return results[:limit]
            except Exception as exc:  # noqa: BLE001
                if _is_quota_error(exc):
                    self._activate_fallback_429()
                    return (self._live_anomalies_cache or [])[:limit]
                raise


def create_repository() -> TelemetryRepository:
    """Instancia el repositorio segun STORAGE_MODE."""
    mode = get_storage_mode()
    if mode == "firestore":
        return FirestoreRepository(project_id=get_firestore_project_id())
    return SQLiteLocalRepository(db_path=get_local_db_path())
