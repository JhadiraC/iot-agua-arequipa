"""Motor de alertas tempranas alineado a umbrales AUTODEMA 2026."""

from __future__ import annotations

from app.config import (
    CRITICAL_LOW_FILL_PCT,
    HIGH_OVERFLOW_FILL_PCT,
    HIGH_PRECIPITATION_MM,
)
from app.schemas import SeveridadAlerta


def evaluate_alerts(
    porcentaje_llenado: float | None = None,
    precipitacion_mm: float | None = None,
) -> tuple[bool, SeveridadAlerta, list[str], list[str]]:
    """Evalua umbrales y devuelve (is_alert, severidad, codigos, motivos)."""
    codes: list[str] = []
    reasons: list[str] = []
    severity: SeveridadAlerta = "NORMAL"

    if porcentaje_llenado is not None:
        if porcentaje_llenado < CRITICAL_LOW_FILL_PCT:
            codes.append("VOLUMEN_CRITICO_BAJO")
            reasons.append(
                f"Volumen crítico bajo ({porcentaje_llenado:.2f}% < {CRITICAL_LOW_FILL_PCT:.0f}%)"
            )
            severity = "CRITICA"
        elif porcentaje_llenado >= HIGH_OVERFLOW_FILL_PCT:
            codes.append("NIVEL_MAXIMO_REBOSE")
            reasons.append(
                f"Nivel máximo / riesgo de rebose ({porcentaje_llenado:.2f}% >= {HIGH_OVERFLOW_FILL_PCT:.0f}%)"
            )
            if severity != "CRITICA":
                severity = "ADVERTENCIA"

    if precipitacion_mm is not None and precipitacion_mm >= HIGH_PRECIPITATION_MM:
        codes.append("PRECIPITACION_INTENSA")
        reasons.append(
            f"Precipitación intensa ({precipitacion_mm:.2f} mm >= {HIGH_PRECIPITATION_MM:.0f} mm)"
        )
        if severity != "CRITICA":
            severity = "ADVERTENCIA"

    return (len(codes) > 0, severity, codes, reasons)
