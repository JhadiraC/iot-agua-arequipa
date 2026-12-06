"""Esquemas Pydantic v2 alineados al CSV en espanol autodema_2026_all_stations.csv."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.config import MAX_ELEVATION_MSNM, MAX_SURCHARGE_RATIO, MIN_ELEVATION_MSNM

SistemaName = Literal["Chili", "Colca"]
TipoEstacion = Literal["represa", "bocatoma"]
SeveridadAlerta = Literal["NORMAL", "ADVERTENCIA", "CRITICA"]


class TelemetryIn(BaseModel):
    """Lectura diaria de telemetria hidraulica (esquema autodema_2026_all_stations.csv)."""

    model_config = ConfigDict(str_strip_whitespace=True)

    fecha: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    sistema: SistemaName
    station_id: str = Field(..., min_length=1, max_length=64)
    estacion: str = Field(..., min_length=1, max_length=128)
    tipo_estacion: TipoEstacion

    vol_util_max_hm3: float | None = Field(default=None, gt=0.0)
    nivel_embalse_msnm: float | None = Field(default=None)
    volumen_util_hm3: float | None = Field(default=None, ge=0.0)
    porcentaje_llenado: float | None = Field(default=None, ge=0.0)

    caudal_ingreso_m3s: float | None = Field(default=None, ge=0.0)
    caudal_descarga_m3s: float | None = Field(default=None, ge=0.0)
    precipitacion_mm: float | None = Field(default=None, ge=0.0)
    evaporacion_mm: float | None = Field(default=None, ge=0.0)

    # Enriquecimiento meteorologico multi-fuente (opcional, 100% retrocompatible)
    nasa_precip_mm: float | None = Field(default=None, ge=0.0)
    nasa_temp_c: float | None = Field(default=None, ge=-40.0, le=60.0)
    nasa_tmax_c: float | None = Field(default=None, ge=-40.0, le=60.0)
    nasa_tmin_c: float | None = Field(default=None, ge=-40.0, le=60.0)
    nasa_rh_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    nasa_rad_mj_m2: float | None = Field(default=None, ge=0.0)
    senamhi_precip_mm: float | None = Field(default=None, ge=0.0)
    senamhi_tmax_c: float | None = Field(default=None, ge=-40.0, le=60.0)
    senamhi_tmin_c: float | None = Field(default=None, ge=-40.0, le=60.0)

    @model_validator(mode="after")
    def validate_physical_bounds(self) -> TelemetryIn:
        metrics = (
            self.nivel_embalse_msnm,
            self.volumen_util_hm3,
            self.caudal_ingreso_m3s,
            self.caudal_descarga_m3s,
            self.precipitacion_mm,
            self.evaporacion_mm,
        )
        if all(m is None for m in metrics):
            raise ValueError("Al menos una medicion numerica debe estar presente.")

        if self.nivel_embalse_msnm is not None and not (
            MIN_ELEVATION_MSNM <= self.nivel_embalse_msnm <= MAX_ELEVATION_MSNM
        ):
            raise ValueError(
                f"nivel_embalse_msnm={self.nivel_embalse_msnm} fuera de rango fisico "
                f"[{MIN_ELEVATION_MSNM:.0f}, {MAX_ELEVATION_MSNM:.0f}] m.s.n.m."
            )

        if self.volumen_util_hm3 is not None and self.vol_util_max_hm3 is not None:
            if self.volumen_util_hm3 > self.vol_util_max_hm3 * MAX_SURCHARGE_RATIO:
                pct = (self.volumen_util_hm3 / self.vol_util_max_hm3) * 100.0
                raise ValueError(
                    f"volumen_util_hm3={self.volumen_util_hm3} excede "
                    f"{MAX_SURCHARGE_RATIO * 100:.0f}% de vol_util_max_hm3="
                    f"{self.vol_util_max_hm3} ({pct:.1f}%)"
                )
            if self.porcentaje_llenado is None:
                self.porcentaje_llenado = round(
                    (self.volumen_util_hm3 / self.vol_util_max_hm3) * 100.0, 2
                )

        if self.porcentaje_llenado is not None and self.porcentaje_llenado > (
            MAX_SURCHARGE_RATIO * 100.0
        ):
            raise ValueError(
                f"porcentaje_llenado={self.porcentaje_llenado}% excede limite fisico "
                f"({MAX_SURCHARGE_RATIO * 100:.0f}%)"
            )

        return self


class TelemetryRecord(TelemetryIn):
    """Documento de telemetria persistido con timestamp UTC y alertas evaluadas."""

    id: str
    ingested_at: str
    is_alert: bool
    alert_severity: SeveridadAlerta
    alert_codes: list[str]
    alert_reasons: list[str]


class LastReading(BaseModel):
    """Ultima lectura compacta almacenada en la coleccion stations."""

    fecha: str
    ingested_at: str
    nivel_embalse_msnm: float | None = None
    volumen_util_hm3: float | None = None
    porcentaje_llenado: float | None = None
    caudal_ingreso_m3s: float | None = None
    caudal_descarga_m3s: float | None = None
    precipitacion_mm: float | None = None
    evaporacion_mm: float | None = None
    nasa_precip_mm: float | None = None
    nasa_temp_c: float | None = None
    nasa_tmax_c: float | None = None
    nasa_tmin_c: float | None = None
    nasa_rh_pct: float | None = None
    nasa_rad_mj_m2: float | None = None
    senamhi_precip_mm: float | None = None
    senamhi_tmax_c: float | None = None
    senamhi_tmin_c: float | None = None


class StationStatus(BaseModel):
    """Estado actual de una estacion AUTODEMA (ID = station_id)."""

    document_id: str
    sistema: str
    station_id: str
    estacion: str
    tipo_estacion: str
    vol_util_max_hm3: float | None = None
    last_reading: LastReading
    is_alert: bool
    alert_severity: SeveridadAlerta
    alert_codes: list[str]
    alert_reasons: list[str]
    updated_at: str


class SystemSummary(BaseModel):
    """Resumen agregado para un sistema hidraulico (Chili o Colca)."""

    sistema: str
    total_lecturas: int
    total_estaciones: int
    total_alertas: int
    alertas_criticas: int
    porcentaje_alertas: float
    volumen_util_actual_hm3: float
    vol_util_max_total_hm3: float
    porcentaje_llenado_actual: float
    promedio_porcentaje_llenado: float | None = None
    promedio_caudal_descarga_m3s: float | None = None
    promedio_precipitacion_mm: float | None = None


class SummaryResponse(BaseModel):
    """Resumen global y por sistema hidraulico."""

    total_lecturas: int
    total_estaciones: int
    represas_count: int
    bocatomas_count: int
    total_alertas: int
    alertas_criticas: int
    porcentaje_alertas: float
    volumen_util_actual_hm3: float
    vol_util_max_total_hm3: float
    porcentaje_llenado_global: float
    por_sistema: list[SystemSummary]


class HealthResponse(BaseModel):
    """Estado de salud del backend."""

    status: str
    storage_mode: str


class EndpointMetric(BaseModel):
    """Metricas acumuladas por endpoint HTTP."""

    endpoint: str
    requests: int
    errors: int
    avg_latency_ms: float


class CloudMetricsResponse(BaseModel):
    """Observabilidad en memoria expuesta en GET /api/v1/cloud-metrics."""

    storage_mode: str
    uptime_seconds: float
    total_requests: int
    successful_requests: int
    client_errors_4xx: int
    server_errors_5xx: int
    availability_percentage: float
    avg_latency_ms: float
    p50_latency_ms: float
    p95_latency_ms: float
    max_latency_ms: float
    by_endpoint: list[EndpointMetric]


class CriticalDayStationRanking(BaseModel):
    """Ranking de dias de almacenamiento critico y vulnerabilidad por represa."""

    rank: int
    station_id: str
    estacion: str
    sistema: str
    vol_util_max_hm3: float | None = None
    dias_monitoreados: int
    dias_criticos: int
    porcentaje_dias_criticos: float
    dias_riesgo_rebose: int
    dias_precipitacion_intensa: int
    volumen_min_hm3: float | None = None
    volumen_max_hm3: float | None = None
    porcentaje_min: float | None = None
    porcentaje_max: float | None = None
    porcentaje_actual: float | None = None
    puntaje_vulnerabilidad: float
    nivel_vulnerabilidad: str


class CriticalDaysResponse(BaseModel):
    """Respuesta de GET /api/v1/analytics/critical-days."""

    total_represas: int
    total_dias_criticos: int
    total_dias_riesgo_rebose: int
    total_dias_precipitacion_intensa: int
    ranking: list[CriticalDayStationRanking]


class AutonomySimulationRequest(BaseModel):
    """Parametros de simulacion deterministica de autonomia hidrica (Alvarez Cabana et al., 2026)."""

    station_id: str = Field(..., min_length=1, max_length=64)
    demand_increase_pct: float = Field(
        default=0.0,
        ge=0.0,
        le=300.0,
        description="Incremento porcentual de demanda (ej. 0, 25, 50, 100).",
    )
    dry_season_no_inflow: bool = Field(
        default=True,
        description="Si es True simula estiaje sin aportes nuevos (caudal_ingreso=0).",
    )
    critical_threshold_pct: float = Field(
        default=25.0,
        ge=1.0,
        le=95.0,
        description="Umbral critico de almacenamiento (%).",
    )
    horizon_days: int = Field(
        default=180,
        ge=7,
        le=180,
        description="Horizonte maximo de proyeccion diaria (max. 180 dias).",
    )


class DailyProjectionPoint(BaseModel):
    """Punto diario en la curva de descenso del embalse."""

    dia: int
    volumen_util_hm3: float
    porcentaje_llenado: float
    estado: Literal["NORMAL", "CRITICA", "AGOTADO"]


class AutonomySimulationResponse(BaseModel):
    """Resultado deterministico de autonomia hidrica y curva dia a dia."""

    station_id: str
    estacion: str
    sistema: str
    fecha_base: str
    volumen_actual_hm3: float
    vol_util_max_hm3: float
    porcentaje_llenado_actual: float
    demand_increase_pct: float
    dry_season_no_inflow: bool
    critical_threshold_pct: float
    caudal_descarga_base_m3s: float
    caudal_descarga_proyectado_m3s: float
    caudal_ingreso_efectivo_m3s: float
    consumo_diario_hm3: float
    balance_neto_hm3_dia: float
    dias_hasta_umbral_critico: float | None
    dias_hasta_agotamiento: float | None
    estado_riesgo: str
    nota_modelo: str
    serie_proyectada: list[DailyProjectionPoint]


class AnomalyRecord(BaseModel):
    """Anomalia fisica o de digitacion detectada en ETL o ingesta en vivo."""

    source: Literal["etl", "live_api"]
    archivo_origen: str | None = None
    fila_excel: int | None = None
    detected_at: str | None = None
    fecha: str | None = None
    sistema: str | None = None
    station_id: str | None = None
    estacion: str | None = None
    tipo_estacion: str | None = None
    vol_util_max_hm3: float | None = None
    nivel_embalse_msnm: float | None = None
    volumen_util_hm3: float | None = None
    motivo_anomalia: str
    raw_payload: dict[str, Any] | None = None


class AnomaliesResponse(BaseModel):
    """Auditoría combinada de anomalías ETL + API en vivo."""

    total_anomalies: int
    etl_anomalies_count: int
    live_anomalies_count: int
    anomalies: list[AnomalyRecord]
