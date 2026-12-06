"""Patron Repository dual: SQLite local y GCP Cloud Firestore (esquema AUTODEMA 2026)."""

from __future__ import annotations

import json
import sqlite3
import time
import uuid
from abc import ABC, abstractmethod
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.alerts import evaluate_alerts
from app.config import get_firestore_project_id, get_local_db_path, get_storage_mode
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


class FirestoreRepository(TelemetryRepository):
    """Repositorio Cloud Firestore optimizado para capa gratuita (TTL cache + stations)."""

    TELEMETRY_COLLECTION = "telemetry"
    STATIONS_COLLECTION = "stations"
    ANOMALIES_COLLECTION = "anomalies"
    CACHE_TTL_SECONDS = 60.0

    def __init__(self, project_id: str | None = None) -> None:
        from google.cloud import firestore  # lazy import para portabilidad en modo local

        self._firestore = firestore
        self.client = (
            firestore.Client(project=project_id) if project_id else firestore.Client()
        )
        self._summary_cache: tuple[float, SummaryResponse] | None = None
        self._stations_cache: dict[
            tuple[str | None, str | None], tuple[float, list[StationStatus]]
        ] = {}

    def _invalidate_caches(self) -> None:
        self._summary_cache = None
        self._stations_cache.clear()

    def save_telemetry(self, payload: TelemetryIn) -> TelemetryRecord:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
        is_alert, severity, codes, reasons = evaluate_alerts(
            porcentaje_llenado=payload.porcentaje_llenado,
            precipitacion_mm=payload.precipitacion_mm,
            nasa_precip_mm=payload.nasa_precip_mm,
            senamhi_precip_mm=payload.senamhi_precip_mm,
        )

        doc_id = build_telemetry_doc_id(payload.station_id, payload.fecha)
        doc_ref = self.client.collection(self.TELEMETRY_COLLECTION).document(doc_id)
        record = TelemetryRecord(
            id=doc_id,
            ingested_at=now_iso,
            is_alert=is_alert,
            alert_severity=severity,
            alert_codes=codes,
            alert_reasons=reasons,
            **payload.model_dump(),
        )
        doc_ref.set(record.model_dump(exclude={"id"}))

        station_doc_id = build_station_doc_id(payload.station_id)
        station_ref = self.client.collection(self.STATIONS_COLLECTION).document(
            station_doc_id
        )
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
        self._invalidate_caches()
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
        from google.api_core.exceptions import FailedPrecondition
        from google.cloud.firestore_v1.base_query import FieldFilter

        base_query = self.client.collection(self.TELEMETRY_COLLECTION)
        if sistema:
            base_query = base_query.where(filter=FieldFilter("sistema", "==", sistema))
        if station_id:
            base_query = base_query.where(
                filter=FieldFilter("station_id", "==", station_id)
            )
        if tipo_estacion:
            base_query = base_query.where(
                filter=FieldFilter("tipo_estacion", "==", tipo_estacion)
            )
        if only_alerts:
            base_query = base_query.where(filter=FieldFilter("is_alert", "==", True))
        if fecha_inicio:
            base_query = base_query.where(
                filter=FieldFilter("fecha", ">=", fecha_inicio)
            )
        if fecha_fin:
            base_query = base_query.where(filter=FieldFilter("fecha", "<=", fecha_fin))

        indexed_query = base_query.order_by(
            "fecha", direction=self._firestore.Query.DESCENDING
        ).limit(limit)

        results: list[TelemetryRecord] = []
        try:
            for snap in indexed_query.stream():
                data = snap.to_dict() or {}
                results.append(TelemetryRecord(id=snap.id, **data))
            return results
        except FailedPrecondition:
            fallback_query = self.client.collection(self.TELEMETRY_COLLECTION)
            if station_id:
                fallback_query = fallback_query.where(
                    filter=FieldFilter("station_id", "==", station_id)
                )
            elif sistema:
                fallback_query = fallback_query.where(
                    filter=FieldFilter("sistema", "==", sistema)
                )
            elif tipo_estacion:
                fallback_query = fallback_query.where(
                    filter=FieldFilter("tipo_estacion", "==", tipo_estacion)
                )
            elif only_alerts:
                fallback_query = fallback_query.where(
                    filter=FieldFilter("is_alert", "==", True)
                )

            for snap in fallback_query.stream():
                data = snap.to_dict() or {}
                rec = TelemetryRecord(id=snap.id, **data)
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
                results.append(rec)

            results.sort(key=lambda r: (r.fecha, r.ingested_at), reverse=True)
            return results[:limit]

    def list_stations(
        self,
        sistema: str | None = None,
        tipo_estacion: str | None = None,
    ) -> list[StationStatus]:
        cache_key = (sistema, tipo_estacion)
        now = time.monotonic()
        cached = self._stations_cache.get(cache_key)
        if cached and (now - cached[0]) < self.CACHE_TTL_SECONDS:
            return cached[1]

        from google.cloud.firestore_v1.base_query import FieldFilter

        query = self.client.collection(self.STATIONS_COLLECTION)
        if sistema:
            query = query.where(filter=FieldFilter("sistema", "==", sistema))

        stations: list[StationStatus] = []
        for snap in query.stream():
            data = snap.to_dict() or {}
            if tipo_estacion and data.get("tipo_estacion") != tipo_estacion:
                continue
            stations.append(
                StationStatus(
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
            )
        stations.sort(key=lambda s: (s.sistema, s.station_id))
        self._stations_cache[cache_key] = (now, stations)
        return stations

    def get_summary(self) -> SummaryResponse:
        now = time.monotonic()
        if (
            self._summary_cache
            and (now - self._summary_cache[0]) < self.CACHE_TTL_SECONDS
        ):
            return self._summary_cache[1]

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
        projection = self.client.collection(self.TELEMETRY_COLLECTION).select(
            [
                "sistema",
                "is_alert",
                "alert_severity",
                "porcentaje_llenado",
                "caudal_descarga_m3s",
                "precipitacion_mm",
            ]
        )
        for snap in projection.stream():
            data = snap.to_dict() or {}
            sys_name = data.get("sistema")
            if not sys_name:
                continue
            b = agg[sys_name]
            b["count"] += 1
            if data.get("is_alert"):
                b["alerts"] += 1
            if data.get("alert_severity") == "CRITICA":
                b["crit"] += 1
            if data.get("porcentaje_llenado") is not None:
                b["sum_fill"] += float(data["porcentaje_llenado"])
                b["cnt_fill"] += 1
            if data.get("caudal_descarga_m3s") is not None:
                b["sum_out"] += float(data["caudal_descarga_m3s"])
                b["cnt_out"] += 1
            if data.get("precipitacion_mm") is not None:
                b["sum_prec"] += float(data["precipitacion_mm"])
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
        self._summary_cache = (now, summary)
        return summary

    def save_live_anomaly(self, anomaly: AnomalyRecord) -> AnomalyRecord:
        now_iso = anomaly.detected_at or datetime.now(timezone.utc).strftime(
            "%Y-%m-%dT%H:%M:%S.%fZ"
        )
        saved = anomaly.model_copy(update={"source": "live_api", "detected_at": now_iso})
        self.client.collection(self.ANOMALIES_COLLECTION).document().set(
            saved.model_dump()
        )
        return saved

    def list_live_anomalies(self, limit: int = 200) -> list[AnomalyRecord]:
        query = (
            self.client.collection(self.ANOMALIES_COLLECTION)
            .order_by("detected_at", direction=self._firestore.Query.DESCENDING)
            .limit(limit)
        )
        results: list[AnomalyRecord] = []
        for snap in query.stream():
            data = snap.to_dict() or {}
            results.append(AnomalyRecord(**data))
        return results


def create_repository() -> TelemetryRepository:
    """Instancia el repositorio segun STORAGE_MODE."""
    mode = get_storage_mode()
    if mode == "firestore":
        return FirestoreRepository(project_id=get_firestore_project_id())
    return SQLiteLocalRepository(db_path=get_local_db_path())
