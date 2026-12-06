"""Backend serverless FastAPI para telemetria hidraulica SIMHEI - AUTODEMA 2026."""

from __future__ import annotations

import csv
import io
import secrets
import time
from functools import lru_cache
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, StreamingResponse

from app.analytics import (
    build_anomalies_response,
    compute_critical_days_ranking,
    run_autonomy_simulation,
)
from app.config import get_allowed_origins, get_iot_api_key, get_storage_mode
from app.metrics import CloudMetricsTracker
from app.repository import TelemetryRepository, create_repository
from app.schemas import (
    AnomaliesResponse,
    AnomalyRecord,
    AutonomySimulationRequest,
    AutonomySimulationResponse,
    CloudMetricsResponse,
    CriticalDaysResponse,
    HealthResponse,
    SistemaName,
    StationStatus,
    SummaryResponse,
    TelemetryIn,
    TelemetryRecord,
    TipoEstacion,
)

CSV_EXPORT_COLUMNS = [
    "id",
    "fecha",
    "sistema",
    "station_id",
    "estacion",
    "tipo_estacion",
    "ingested_at",
    "vol_util_max_hm3",
    "nivel_embalse_msnm",
    "volumen_util_hm3",
    "porcentaje_llenado",
    "caudal_ingreso_m3s",
    "caudal_descarga_m3s",
    "precipitacion_mm",
    "evaporacion_mm",
    "nasa_precip_mm",
    "nasa_temp_c",
    "nasa_tmax_c",
    "nasa_tmin_c",
    "nasa_rh_pct",
    "nasa_rad_mj_m2",
    "senamhi_precip_mm",
    "senamhi_tmax_c",
    "senamhi_tmin_c",
    "is_alert",
    "alert_severity",
    "alert_codes",
    "alert_reasons",
]


@lru_cache(maxsize=1)
def get_repository() -> TelemetryRepository:
    """Dependencia singleton del repositorio (limpiable en tests)."""
    return create_repository()


metrics_tracker = CloudMetricsTracker()


def verify_api_key(
    x_api_key: str | None = Header(default=None, alias="X-API-KEY"),
) -> None:
    """Valida header X-API-KEY contra variable de entorno IOT_API_KEY."""
    expected_key = get_iot_api_key()
    if not expected_key or not x_api_key:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-KEY header.",
        )
    if not secrets.compare_digest(x_api_key, expected_key):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-API-KEY header.",
        )


def _safe_float(val: Any) -> float | None:
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def create_app() -> FastAPI:
    """Construye y configura la aplicacion FastAPI."""
    application = FastAPI(
        title="SIMHEI - AUTODEMA 2026 | API IoT Hidraulica Arequipa",
        description=(
            "Backend serverless para telemetria hidraulica de los sistemas Chili y Colca "
            "(Google Cloud Run + Cloud Firestore / SQLite local)."
        ),
        version="2.1.0",
    )

    allowed_origins = get_allowed_origins()
    application.add_middleware(
        CORSMiddleware,
        allow_origins=allowed_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    def _cors_headers(request: Request) -> dict[str, str]:
        origin = request.headers.get("origin", "")
        if not origin:
            return {}
        if "*" in allowed_origins or origin in allowed_origins:
            return {
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Allow-Credentials": "true",
                "Vary": "Origin",
            }
        return {}

    @application.middleware("http")
    async def track_cloud_metrics(request: Request, call_next: Any) -> Any:
        start = time.perf_counter()
        status_code = 500
        try:
            response = await call_next(request)
            status_code = response.status_code
            return response
        finally:
            latency_ms = (time.perf_counter() - start) * 1000.0
            metrics_tracker.record(
                method=request.method,
                path=request.url.path,
                status_code=status_code,
                latency_ms=latency_ms,
            )

    @application.exception_handler(RequestValidationError)
    async def handle_validation_error(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        # Registrar lecturas fisicamente corruptas (HTTP 422) en la coleccion anomalies
        if request.method == "POST" and request.url.path == "/api/v1/telemetry":
            raw_body = exc.body if isinstance(exc.body, dict) else {}
            motivos = [
                f"{'.'.join(str(p) for p in err.get('loc', []))}: {err.get('msg', 'invalid')}"
                for err in exc.errors()
            ]
            anomaly = AnomalyRecord(
                source="live_api",
                fecha=raw_body.get("fecha"),
                sistema=raw_body.get("sistema"),
                station_id=raw_body.get("station_id"),
                estacion=raw_body.get("estacion"),
                tipo_estacion=raw_body.get("tipo_estacion"),
                vol_util_max_hm3=_safe_float(raw_body.get("vol_util_max_hm3")),
                nivel_embalse_msnm=_safe_float(raw_body.get("nivel_embalse_msnm")),
                volumen_util_hm3=_safe_float(raw_body.get("volumen_util_hm3")),
                motivo_anomalia="; ".join(motivos),
                raw_payload=raw_body or None,
            )
            try:
                get_repository().save_live_anomaly(anomaly)
            except Exception:  # noqa: BLE001
                pass

        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={"detail": jsonable_encoder(exc.errors())},
            headers=_cors_headers(request),
        )

    @application.exception_handler(Exception)
    async def handle_unexpected_error(
        request: Request, exc: Exception
    ) -> JSONResponse:
        if exc.__class__.__name__ == "ResourceExhausted":
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={
                    "detail": (
                        "Cuota diaria gratuita de Cloud Firestore alcanzada (429). "
                        "Cambia STORAGE_MODE=local en backend/.env o espera al reinicio diario."
                    )
                },
                headers=_cors_headers(request),
            )
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": f"Error interno del servidor: {exc.__class__.__name__}"},
            headers=_cors_headers(request),
        )

    @application.get("/health", response_model=HealthResponse, tags=["Health"])
    def health_check(
        repo: TelemetryRepository = Depends(get_repository),
    ) -> HealthResponse:
        return HealthResponse(status="ok", storage_mode=repo.get_effective_storage_mode())

    @application.get(
        "/api/v1/cloud-metrics",
        response_model=CloudMetricsResponse,
        tags=["Observability"],
    )
    def get_cloud_metrics(
        repo: TelemetryRepository = Depends(get_repository),
    ) -> CloudMetricsResponse:
        return metrics_tracker.snapshot(storage_mode=repo.get_effective_storage_mode())

    @application.post(
        "/api/v1/telemetry",
        response_model=TelemetryRecord,
        status_code=status.HTTP_201_CREATED,
        dependencies=[Depends(verify_api_key)],
        tags=["Telemetry"],
    )
    def ingest_telemetry(
        payload: TelemetryIn,
        repo: TelemetryRepository = Depends(get_repository),
    ) -> TelemetryRecord:
        return repo.save_telemetry(payload)

    @application.get(
        "/api/v1/telemetry",
        response_model=list[TelemetryRecord],
        tags=["Telemetry"],
    )
    def list_telemetry(
        sistema: SistemaName | None = Query(default=None),
        station_id: str | None = Query(default=None),
        tipo_estacion: TipoEstacion | None = Query(default=None),
        only_alerts: bool = Query(default=False),
        fecha_inicio: str | None = Query(default=None),
        fecha_fin: str | None = Query(default=None),
        limit: int = Query(default=200, ge=1, le=5000),
        repo: TelemetryRepository = Depends(get_repository),
    ) -> list[TelemetryRecord]:
        return repo.list_telemetry(
            sistema=sistema,
            station_id=station_id,
            tipo_estacion=tipo_estacion,
            only_alerts=only_alerts,
            fecha_inicio=fecha_inicio,
            fecha_fin=fecha_fin,
            limit=limit,
        )

    @application.get(
        "/api/v1/stations",
        response_model=list[StationStatus],
        tags=["Stations"],
    )
    def list_stations(
        sistema: SistemaName | None = Query(default=None),
        tipo_estacion: TipoEstacion | None = Query(default=None),
        repo: TelemetryRepository = Depends(get_repository),
    ) -> list[StationStatus]:
        return repo.list_stations(sistema=sistema, tipo_estacion=tipo_estacion)

    @application.get(
        "/api/v1/summary",
        response_model=SummaryResponse,
        tags=["Summary"],
    )
    def get_summary(
        repo: TelemetryRepository = Depends(get_repository),
    ) -> SummaryResponse:
        return repo.get_summary()

    @application.get("/api/v1/export/csv", tags=["Export"])
    def export_telemetry_csv(
        sistema: SistemaName | None = Query(default=None),
        station_id: str | None = Query(default=None),
        tipo_estacion: TipoEstacion | None = Query(default=None),
        only_alerts: bool = Query(default=False),
        fecha_inicio: str | None = Query(default=None),
        fecha_fin: str | None = Query(default=None),
        limit: int = Query(default=5000, ge=1, le=10000),
        repo: TelemetryRepository = Depends(get_repository),
    ) -> StreamingResponse:
        records = repo.list_telemetry(
            sistema=sistema,
            station_id=station_id,
            tipo_estacion=tipo_estacion,
            only_alerts=only_alerts,
            fecha_inicio=fecha_inicio,
            fecha_fin=fecha_fin,
            limit=limit,
        )
        buffer = io.StringIO()
        writer = csv.DictWriter(buffer, fieldnames=CSV_EXPORT_COLUMNS)
        writer.writeheader()
        for rec in records:
            row = rec.model_dump()
            row["alert_codes"] = "; ".join(rec.alert_codes)
            row["alert_reasons"] = "; ".join(rec.alert_reasons)
            writer.writerow(row)
        buffer.seek(0)
        return StreamingResponse(
            iter([buffer.getvalue()]),
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="autodema_2026_telemetry.csv"'
            },
        )

    @application.get(
        "/api/v1/analytics/critical-days",
        response_model=CriticalDaysResponse,
        tags=["Analytics"],
    )
    def get_critical_days(
        sistema: SistemaName | None = Query(default=None),
        repo: TelemetryRepository = Depends(get_repository),
    ) -> CriticalDaysResponse:
        represa_records = repo.list_telemetry(
            sistema=sistema,
            tipo_estacion="represa",
            limit=5000,
        )
        stations = repo.list_stations(sistema=sistema, tipo_estacion="represa")
        return compute_critical_days_ranking(
            represa_records=represa_records,
            stations=stations,
        )

    @application.post(
        "/api/v1/analytics/simulate-autonomy",
        response_model=AutonomySimulationResponse,
        tags=["Analytics"],
    )
    def simulate_autonomy(
        payload: AutonomySimulationRequest,
        repo: TelemetryRepository = Depends(get_repository),
    ) -> AutonomySimulationResponse:
        stations = repo.list_stations(tipo_estacion="represa")
        station = next((s for s in stations if s.station_id == payload.station_id), None)
        if station is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Represa '{payload.station_id}' no encontrada.",
            )
        station_records = repo.list_telemetry(
            station_id=payload.station_id,
            tipo_estacion="represa",
            limit=5000,
        )
        return run_autonomy_simulation(
            request=payload,
            station=station,
            station_records=station_records,
        )

    @application.get(
        "/api/v1/anomalies",
        response_model=AnomaliesResponse,
        tags=["Quality"],
    )
    def list_anomalies(
        repo: TelemetryRepository = Depends(get_repository),
    ) -> AnomaliesResponse:
        live = repo.list_live_anomalies(limit=500)
        return build_anomalies_response(live_anomalies=live)

    return application


app = create_app()
