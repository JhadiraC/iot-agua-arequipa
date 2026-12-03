"""Analitica deterministica: Critical-Storage Days, Autonomia Hidrica y Anomalias."""

from __future__ import annotations

import csv
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from app.config import (
    CRITICAL_LOW_FILL_PCT,
    HIGH_OVERFLOW_FILL_PCT,
    HIGH_PRECIPITATION_MM,
    get_anomalies_csv_path,
)
from app.schemas import (
    AnomaliesResponse,
    AnomalyRecord,
    AutonomySimulationRequest,
    AutonomySimulationResponse,
    CriticalDaysResponse,
    CriticalDayStationRanking,
    DailyProjectionPoint,
    StationStatus,
    TelemetryRecord,
)

# 1 m3/s continuo durante 24 horas = 86,400 m3/dia = 0.0864 Hm3/dia
M3S_TO_HM3_PER_DAY = 0.0864


def _classify_vulnerability(score: float) -> str:
    if score >= 65.0:
        return "Crítica"
    if score >= 45.0:
        return "Alta"
    if score >= 25.0:
        return "Moderada"
    return "Baja"


def _classify_autonomy_risk(days_to_critical: float | None, days_to_zero: float | None) -> str:
    if days_to_zero is None:
        return "Sostenible (sin descenso neto)"
    if days_to_critical is not None and days_to_critical <= 0:
        return "Crítico (ya por debajo del umbral)"
    if days_to_critical is not None and days_to_critical < 30:
        return "Crítico (<30 días al umbral)"
    if days_to_critical is not None and days_to_critical < 90:
        return "Alerta (30-90 días al umbral)"
    return "Estable (>90 días al umbral)"


def compute_critical_days_ranking(
    represa_records: list[TelemetryRecord],
    stations: list[StationStatus],
) -> CriticalDaysResponse:
    """Calcula dias criticos (<25%), riesgo rebose (>=95%), lluvia intensa (>=15 mm) y ranking."""
    latest_by_station = {
        s.station_id: s for s in stations if s.tipo_estacion == "represa"
    }

    grouped: dict[str, list[TelemetryRecord]] = defaultdict(list)
    for rec in represa_records:
        if rec.tipo_estacion == "represa":
            grouped[rec.station_id].append(rec)

    raw_entries: list[dict[str, Any]] = []
    total_crit = 0
    total_overflow = 0
    total_rain = 0

    for st_id, items in grouped.items():
        sample = items[0]
        total_days = len(items)
        vols = [r.volumen_util_hm3 for r in items if r.volumen_util_hm3 is not None]
        pcts = [r.porcentaje_llenado for r in items if r.porcentaje_llenado is not None]

        crit_days = sum(
            1
            for r in items
            if r.porcentaje_llenado is not None
            and r.porcentaje_llenado < CRITICAL_LOW_FILL_PCT
        )
        overflow_days = sum(
            1
            for r in items
            if r.porcentaje_llenado is not None
            and r.porcentaje_llenado >= HIGH_OVERFLOW_FILL_PCT
        )
        rain_days = sum(
            1
            for r in items
            if r.precipitacion_mm is not None
            and r.precipitacion_mm >= HIGH_PRECIPITATION_MM
        )

        total_crit += crit_days
        total_overflow += overflow_days
        total_rain += rain_days

        crit_pct = round((crit_days / total_days) * 100.0, 2) if total_days else 0.0
        min_pct = round(min(pcts), 2) if pcts else None
        max_pct = round(max(pcts), 2) if pcts else None

        latest_st = latest_by_station.get(st_id)
        cur_pct = (
            latest_st.last_reading.porcentaje_llenado
            if latest_st is not None
            else (items[0].porcentaje_llenado if items else None)
        )

        min_depletion = max(0.0, 100.0 - (min_pct if min_pct is not None else 50.0))
        cur_depletion = max(0.0, 100.0 - (cur_pct if cur_pct is not None else 50.0))
        score = round(
            min(100.0, 0.50 * crit_pct + 0.30 * min_depletion + 0.20 * cur_depletion),
            2,
        )

        raw_entries.append(
            {
                "station_id": st_id,
                "estacion": sample.estacion,
                "sistema": sample.sistema,
                "vol_util_max_hm3": sample.vol_util_max_hm3,
                "dias_monitoreados": total_days,
                "dias_criticos": crit_days,
                "porcentaje_dias_criticos": crit_pct,
                "dias_riesgo_rebose": overflow_days,
                "dias_precipitacion_intensa": rain_days,
                "volumen_min_hm3": round(min(vols), 3) if vols else None,
                "volumen_max_hm3": round(max(vols), 3) if vols else None,
                "porcentaje_min": min_pct,
                "porcentaje_max": max_pct,
                "porcentaje_actual": cur_pct,
                "puntaje_vulnerabilidad": score,
                "nivel_vulnerabilidad": _classify_vulnerability(score),
            }
        )

    raw_entries.sort(
        key=lambda e: (
            -e["puntaje_vulnerabilidad"],
            -e["dias_criticos"],
            e["station_id"],
        )
    )

    ranking = [
        CriticalDayStationRanking(rank=idx, **entry)
        for idx, entry in enumerate(raw_entries, start=1)
    ]

    return CriticalDaysResponse(
        total_represas=len(ranking),
        total_dias_criticos=total_crit,
        total_dias_riesgo_rebose=total_overflow,
        total_dias_precipitacion_intensa=total_rain,
        ranking=ranking,
    )


def run_autonomy_simulation(
    request: AutonomySimulationRequest,
    station: StationStatus,
    station_records: list[TelemetryRecord],
) -> AutonomySimulationResponse:
    """Modelo deterministico de balance hidrico con curva dia a dia (max 180 dias)."""
    cur_vol = float(station.last_reading.volumen_util_hm3 or 0.0)
    max_vol = float(station.vol_util_max_hm3 or 0.0)
    cur_pct = (
        float(station.last_reading.porcentaje_llenado)
        if station.last_reading.porcentaje_llenado is not None
        else (round((cur_vol / max_vol) * 100.0, 2) if max_vol > 0 else 0.0)
    )

    hist_outflows = [
        r.caudal_descarga_m3s
        for r in station_records
        if r.caudal_descarga_m3s is not None and r.caudal_descarga_m3s > 0
    ]
    hist_inflows = [
        r.caudal_ingreso_m3s
        for r in station_records
        if r.caudal_ingreso_m3s is not None
    ]

    if hist_outflows:
        base_out = round(statistics.mean(hist_outflows), 4)
    elif station.last_reading.caudal_descarga_m3s and station.last_reading.caudal_descarga_m3s > 0:
        base_out = float(station.last_reading.caudal_descarga_m3s)
    else:
        base_out = 0.5  # Minimo operativo conservador si la descarga historica fue 0

    proj_out = round(base_out * (1.0 + request.demand_increase_pct / 100.0), 4)
    eff_inflow = (
        0.0
        if request.dry_season_no_inflow
        else (round(statistics.mean(hist_inflows), 4) if hist_inflows else 0.0)
    )

    consumo_diario_hm3 = round(proj_out * M3S_TO_HM3_PER_DAY, 4)
    aporte_diario_hm3 = round(eff_inflow * M3S_TO_HM3_PER_DAY, 4)
    balance_neto_hm3_dia = round(consumo_diario_hm3 - aporte_diario_hm3, 4)

    critical_vol_hm3 = max_vol * (request.critical_threshold_pct / 100.0)

    if balance_neto_hm3_dia > 0:
        dias_agotamiento: float | None = round(cur_vol / balance_neto_hm3_dia, 1)
        if cur_vol <= critical_vol_hm3:
            dias_critico: float | None = 0.0
        else:
            dias_critico = round((cur_vol - critical_vol_hm3) / balance_neto_hm3_dia, 1)
    else:
        dias_agotamiento = None
        dias_critico = None

    # Construir curva diaria deterministica (0 .. horizon_days, maximo 180 dias)
    serie: list[DailyProjectionPoint] = []
    for dia in range(0, request.horizon_days + 1):
        vol_dia = max(0.0, min(max_vol, cur_vol - balance_neto_hm3_dia * dia))
        pct_dia = round((vol_dia / max_vol) * 100.0, 2) if max_vol > 0 else 0.0
        if vol_dia <= 0.0:
            estado = "AGOTADO"
        elif pct_dia < request.critical_threshold_pct:
            estado = "CRITICA"
        else:
            estado = "NORMAL"

        serie.append(
            DailyProjectionPoint(
                dia=dia,
                volumen_util_hm3=round(vol_dia, 3),
                porcentaje_llenado=pct_dia,
                estado=estado,
            )
        )
        if vol_dia <= 0.0:
            break

    nota = (
        "Modelo determinístico de balance hídrico basado en el último volumen útil real "
        "y la tasa promedio real de descarga de 2026 (Hm³/día = m³/s × 0.0864), "
        "inspirado en los escenarios de incremento de demanda de Alvarez Cabana et al. (Environments, 2026)."
    )

    return AutonomySimulationResponse(
        station_id=station.station_id,
        estacion=station.estacion,
        sistema=station.sistema,
        fecha_base=station.last_reading.fecha,
        volumen_actual_hm3=round(cur_vol, 3),
        vol_util_max_hm3=round(max_vol, 3),
        porcentaje_llenado_actual=round(cur_pct, 2),
        demand_increase_pct=request.demand_increase_pct,
        dry_season_no_inflow=request.dry_season_no_inflow,
        critical_threshold_pct=request.critical_threshold_pct,
        caudal_descarga_base_m3s=round(base_out, 4),
        caudal_descarga_proyectado_m3s=proj_out,
        caudal_ingreso_efectivo_m3s=eff_inflow,
        consumo_diario_hm3=consumo_diario_hm3,
        balance_neto_hm3_dia=balance_neto_hm3_dia,
        dias_hasta_umbral_critico=dias_critico,
        dias_hasta_agotamiento=dias_agotamiento,
        estado_riesgo=_classify_autonomy_risk(dias_critico, dias_agotamiento),
        nota_modelo=nota,
        serie_proyectada=serie,
    )


def _opt_float(value: str | None) -> float | None:
    if value is None or value.strip() == "":
        return None
    try:
        return float(value)
    except ValueError:
        return None


def _opt_int(value: str | None) -> int | None:
    if value is None or value.strip() == "":
        return None
    try:
        return int(value)
    except ValueError:
        return None


def load_etl_anomalies(csv_path: Path | None = None) -> list[AnomalyRecord]:
    """Carga las 23 anomalias reales detectadas por el ETL desde anomalies_2026.csv."""
    path = csv_path or get_anomalies_csv_path()
    if not path.exists():
        return []

    anomalies: list[AnomalyRecord] = []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            anomalies.append(
                AnomalyRecord(
                    source="etl",
                    archivo_origen=row.get("archivo_origen") or None,
                    fila_excel=_opt_int(row.get("fila_excel")),
                    fecha=row.get("fecha") or None,
                    sistema=row.get("sistema") or None,
                    station_id=row.get("station_id") or None,
                    estacion=row.get("estacion") or None,
                    tipo_estacion=row.get("tipo_estacion") or None,
                    vol_util_max_hm3=_opt_float(row.get("vol_util_max_hm3")),
                    nivel_embalse_msnm=_opt_float(row.get("nivel_embalse_msnm")),
                    volumen_util_hm3=_opt_float(row.get("volumen_util_hm3")),
                    motivo_anomalia=row.get("motivo_anomalia") or "Anomalía física ETL",
                )
            )
    return anomalies


def build_anomalies_response(
    live_anomalies: list[AnomalyRecord],
    csv_path: Path | None = None,
) -> AnomaliesResponse:
    """Combina anomalias en vivo (HTTP 422) con las 23 anomalias reales de anomalies_2026.csv."""
    etl_anomalies = load_etl_anomalies(csv_path)
    combined = [*live_anomalies, *etl_anomalies]
    return AnomaliesResponse(
        total_anomalies=len(combined),
        etl_anomalies_count=len(etl_anomalies),
        live_anomalies_count=len(live_anomalies),
        anomalies=combined,
    )
