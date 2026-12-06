"""Pruebas unitarias de alertas tempranas AUTODEMA 2026 y helpers de configuracion."""

from __future__ import annotations

import pytest

from app.alerts import evaluate_alerts
from app.config import (
    CRITICAL_LOW_FILL_PCT,
    HIGH_OVERFLOW_FILL_PCT,
    HIGH_PRECIPITATION_MM,
    get_storage_mode,
)
from app.repository import build_station_doc_id


def test_normal_reading_produces_no_alerts() -> None:
    is_alert, severity, codes, reasons = evaluate_alerts(
        porcentaje_llenado=65.0,
        precipitacion_mm=5.4,
    )
    assert is_alert is False
    assert severity == "NORMAL"
    assert codes == []
    assert reasons == []


def test_exact_boundary_values() -> None:
    # 25.0% y 14.99 mm no son alerta
    is_alert, severity, codes, _ = evaluate_alerts(
        porcentaje_llenado=CRITICAL_LOW_FILL_PCT,
        precipitacion_mm=14.99,
    )
    assert is_alert is False
    assert severity == "NORMAL"
    assert codes == []

    # 95.0% exacto si activa NIVEL_MAXIMO_REBOSE (>= 95%)
    is_alert_hi, sev_hi, codes_hi, _ = evaluate_alerts(
        porcentaje_llenado=HIGH_OVERFLOW_FILL_PCT,
    )
    assert is_alert_hi is True
    assert sev_hi == "ADVERTENCIA"
    assert codes_hi == ["NIVEL_MAXIMO_REBOSE"]


def test_critical_low_volume_alert() -> None:
    is_alert, severity, codes, reasons = evaluate_alerts(porcentaje_llenado=18.5)
    assert is_alert is True
    assert severity == "CRITICA"
    assert codes == ["VOLUMEN_CRITICO_BAJO"]
    assert "Volumen crítico bajo" in reasons[0]


def test_high_precipitation_alert() -> None:
    is_alert, severity, codes, _ = evaluate_alerts(
        porcentaje_llenado=55.0,
        precipitacion_mm=HIGH_PRECIPITATION_MM,
    )
    assert is_alert is True
    assert severity == "ADVERTENCIA"
    assert codes == ["PRECIPITACION_INTENSA"]


def test_critical_overrides_warning_severity() -> None:
    is_alert, severity, codes, _ = evaluate_alerts(
        porcentaje_llenado=12.0,
        precipitacion_mm=22.0,
    )
    assert is_alert is True
    assert severity == "CRITICA"
    assert set(codes) == {"VOLUMEN_CRITICO_BAJO", "PRECIPITACION_INTENSA"}


def test_build_station_doc_id_sanitizes_slashes() -> None:
    assert build_station_doc_id("CHILI-EL-PANE") == "CHILI-EL-PANE"
    assert build_station_doc_id("CHILI/EL-PANE") == "CHILI-EL-PANE"


def test_invalid_storage_mode_raises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("STORAGE_MODE", "oracle")
    with pytest.raises(ValueError, match="Unsupported STORAGE_MODE"):
        get_storage_mode()


def test_multisource_pluviometer_discrepancy_alert() -> None:
    # AUTODEMA=0.0 mm pero NASA >= 15 mm -> activa DISCREPANCIA_PLUVIOMETRO
    is_alert, severity, codes, reasons = evaluate_alerts(
        porcentaje_llenado=55.0,
        precipitacion_mm=0.0,
        nasa_precip_mm=18.5,
    )
    assert is_alert is True
    assert severity == "ADVERTENCIA"
    assert codes == ["DISCREPANCIA_PLUVIOMETRO"]
    assert "NASA POWER=18.5 mm" in reasons[0]

    # AUTODEMA=0.0 mm y SENAMHI >= 15 mm -> tambien activa DISCREPANCIA_PLUVIOMETRO
    is_alert_s, sev_s, codes_s, reasons_s = evaluate_alerts(
        porcentaje_llenado=55.0,
        precipitacion_mm=0.0,
        senamhi_precip_mm=16.0,
    )
    assert is_alert_s is True
    assert sev_s == "ADVERTENCIA"
    assert codes_s == ["DISCREPANCIA_PLUVIOMETRO"]
    assert "SENAMHI=16.0 mm" in reasons_s[0]

    # Si AUTODEMA reporta lluvia > 0.0 mm no se dispara discrepancia de pluviometro atascado
    is_alert_ok, sev_ok, codes_ok, _ = evaluate_alerts(
        porcentaje_llenado=55.0,
        precipitacion_mm=2.5,
        nasa_precip_mm=18.5,
    )
    assert is_alert_ok is False
    assert sev_ok == "NORMAL"
    assert codes_ok == []
