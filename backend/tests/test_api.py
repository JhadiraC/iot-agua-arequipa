"""Pruebas de integracion completas para el backend FastAPI AUTODEMA 2026 (esquema en espanol)."""

from __future__ import annotations

import csv
import io
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ALL_STATIONS_CSV = (
    Path(__file__).resolve().parent.parent.parent
    / "data"
    / "processed"
    / "autodema_2026_all_stations.csv"
)


def _dam_payload(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "fecha": "2026-03-15",
        "sistema": "Chili",
        "station_id": "CHILI-EL-PANE",
        "estacion": "Represa El Pañe",
        "tipo_estacion": "represa",
        "vol_util_max_hm3": 97.18,
        "nivel_embalse_msnm": 4536.2,
        "volumen_util_hm3": 60.0,
        "porcentaje_llenado": 61.74,
        "caudal_ingreso_m3s": None,
        "caudal_descarga_m3s": 2.5,
        "precipitacion_mm": 4.2,
        "evaporacion_mm": None,
    }
    base.update(overrides)
    return base


def _bocatoma_payload(**overrides: object) -> dict[str, object]:
    base: dict[str, object] = {
        "fecha": "2026-03-15",
        "sistema": "Colca",
        "station_id": "COLCA-TUTI",
        "estacion": "Bocatoma Tuti",
        "tipo_estacion": "bocatoma",
        "vol_util_max_hm3": None,
        "nivel_embalse_msnm": None,
        "volumen_util_hm3": None,
        "porcentaje_llenado": None,
        "caudal_ingreso_m3s": 14.5,
        "caudal_descarga_m3s": 11.86,
        "precipitacion_mm": 0.0,
        "evaporacion_mm": None,
    }
    base.update(overrides)
    return base


def test_health_and_cloud_metrics(client: TestClient) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok", "storage_mode": "local"}

    metrics_resp = client.get("/api/v1/cloud-metrics")
    assert metrics_resp.status_code == 200
    data = metrics_resp.json()
    assert data["storage_mode"] == "local"
    assert data["total_requests"] >= 1
    assert data["server_errors_5xx"] == 0
    assert data["availability_percentage"] == 100.0
    assert data["avg_latency_ms"] >= 0.0
    assert data["p95_latency_ms"] >= 0.0


def test_ingest_requires_valid_api_key(client: TestClient) -> None:
    assert client.post("/api/v1/telemetry", json=_dam_payload()).status_code == 401
    assert (
        client.post(
            "/api/v1/telemetry",
            json=_dam_payload(),
            headers={"X-API-KEY": "wrong-key"},
        ).status_code
        == 401
    )


def test_ingest_normal_and_alert_telemetry(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    # Auto-calculo de porcentaje_llenado
    ok_resp = client.post(
        "/api/v1/telemetry",
        json=_dam_payload(porcentaje_llenado=None),
        headers=auth_headers,
    )
    assert ok_resp.status_code == 201
    ok_data = ok_resp.json()
    assert ok_data["porcentaje_llenado"] == 61.74
    assert ok_data["is_alert"] is False
    assert ok_data["alert_severity"] == "NORMAL"

    # Alerta critica (< 25%) + precipitacion intensa (>= 15 mm)
    crit_resp = client.post(
        "/api/v1/telemetry",
        json=_dam_payload(
            station_id="CHILI-DIQUE-ESPANOLES",
            estacion="Represa Dique los Españoles",
            vol_util_max_hm3=9.09,
            nivel_embalse_msnm=4417.0,
            volumen_util_hm3=1.5,
            porcentaje_llenado=None,
            precipitacion_mm=18.5,
        ),
        headers=auth_headers,
    )
    assert crit_resp.status_code == 201
    crit_data = crit_resp.json()
    assert crit_data["is_alert"] is True
    assert crit_data["alert_severity"] == "CRITICA"
    assert set(crit_data["alert_codes"]) == {
        "VOLUMEN_CRITICO_BAJO",
        "PRECIPITACION_INTENSA",
    }


@pytest.mark.parametrize(
    "bad_overrides",
    [
        {"nivel_embalse_msnm": 441.42},
        {"nivel_embalse_msnm": 41485.54},
        {
            "station_id": "CHILI-DIQUE-ESPANOLES",
            "estacion": "Represa Dique los Españoles",
            "vol_util_max_hm3": 9.09,
            "volumen_util_hm3": 95386.0,
            "porcentaje_llenado": None,
        },
        {"caudal_descarga_m3s": -2.5},
    ],
)
def test_physical_anomalies_return_422_and_combine_with_anomalies_csv(
    client: TestClient,
    auth_headers: dict[str, str],
    bad_overrides: dict[str, object],
) -> None:
    resp = client.post(
        "/api/v1/telemetry",
        json=_dam_payload(**bad_overrides),
        headers=auth_headers,
    )
    assert resp.status_code == 422

    anomalies = client.get("/api/v1/anomalies").json()
    # 23 anomalias reales desde data/processed/anomalies_2026.csv + 1 rechazada en vivo
    assert anomalies["etl_anomalies_count"] == 23
    assert anomalies["live_anomalies_count"] == 1
    assert anomalies["total_anomalies"] == 24
    assert anomalies["anomalies"][0]["source"] == "live_api"


def test_list_telemetry_stations_summary_and_csv_export(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    client.post(
        "/api/v1/telemetry",
        json=_dam_payload(fecha="2026-01-10", volumen_util_hm3=50.0, porcentaje_llenado=51.45),
        headers=auth_headers,
    )
    client.post(
        "/api/v1/telemetry",
        json=_dam_payload(
            sistema="Colca",
            station_id="COLCA-CONDOROMA",
            estacion="Represa Condoroma",
            fecha="2026-01-11",
            vol_util_max_hm3=261.132,
            nivel_embalse_msnm=4133.5,
            volumen_util_hm3=130.5,
            porcentaje_llenado=49.97,
            caudal_ingreso_m3s=3.2,
            caudal_descarga_m3s=9.5,
        ),
        headers=auth_headers,
    )
    client.post(
        "/api/v1/telemetry",
        json=_bocatoma_payload(fecha="2026-01-11", precipitacion_mm=19.0),
        headers=auth_headers,
    )

    colca_all = client.get("/api/v1/telemetry", params={"sistema": "Colca"}).json()
    assert len(colca_all) == 2

    alerts_only = client.get("/api/v1/telemetry", params={"only_alerts": True}).json()
    assert len(alerts_only) == 1
    assert alerts_only[0]["station_id"] == "COLCA-TUTI"

    represas = client.get("/api/v1/stations", params={"tipo_estacion": "represa"}).json()
    assert len(represas) == 2

    summary = client.get("/api/v1/summary").json()
    assert summary["total_lecturas"] == 3
    assert summary["total_estaciones"] == 3
    assert summary["represas_count"] == 2
    assert summary["bocatomas_count"] == 1
    assert summary["total_alertas"] == 1
    assert summary["volumen_util_actual_hm3"] == pytest.approx(180.5, rel=1e-3)

    csv_resp = client.get("/api/v1/export/csv", params={"sistema": "Colca"})
    assert csv_resp.status_code == 200
    assert "text/csv" in csv_resp.headers["content-type"]
    rows = list(csv.DictReader(io.StringIO(csv_resp.text)))
    assert len(rows) == 2
    assert all(r["sistema"] == "Colca" for r in rows)


def test_critical_days_and_autonomy_180_day_curve(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    # Dique los Espanoles en estado critico (< 25%) 2 de 2 dias
    for day, vol in [("2026-01-01", 1.2), ("2026-01-02", 1.4)]:
        client.post(
            "/api/v1/telemetry",
            json=_dam_payload(
                station_id="CHILI-DIQUE-ESPANOLES",
                estacion="Represa Dique los Españoles",
                fecha=day,
                vol_util_max_hm3=9.09,
                nivel_embalse_msnm=4417.0,
                volumen_util_hm3=vol,
                porcentaje_llenado=round(vol / 9.09 * 100.0, 2),
                caudal_descarga_m3s=0.5,
            ),
            headers=auth_headers,
        )

    # El Pane estable (~72% llenado, 2.0 m3/s descarga)
    for day, vol in [("2026-01-01", 68.0), ("2026-01-02", 70.0)]:
        client.post(
            "/api/v1/telemetry",
            json=_dam_payload(
                station_id="CHILI-EL-PANE",
                estacion="Represa El Pañe",
                fecha=day,
                vol_util_max_hm3=97.18,
                nivel_embalse_msnm=4538.0,
                volumen_util_hm3=vol,
                porcentaje_llenado=round(vol / 97.18 * 100.0, 2),
                caudal_descarga_m3s=2.0,
            ),
            headers=auth_headers,
        )

    crit = client.get("/api/v1/analytics/critical-days").json()
    assert crit["total_represas"] == 2
    assert crit["total_dias_criticos"] == 2
    assert crit["ranking"][0]["station_id"] == "CHILI-DIQUE-ESPANOLES"
    assert crit["ranking"][0]["rank"] == 1

    # Simular autonomia para CHILI-EL-PANE con +100% demanda y estiaje sin aportes
    sim_resp = client.post(
        "/api/v1/analytics/simulate-autonomy",
        json={
            "station_id": "CHILI-EL-PANE",
            "demand_increase_pct": 100.0,
            "dry_season_no_inflow": True,
            "critical_threshold_pct": 25.0,
            "horizon_days": 180,
        },
    )
    assert sim_resp.status_code == 200
    sim = sim_resp.json()
    assert sim["station_id"] == "CHILI-EL-PANE"
    # Base 2.0 m3/s * (1 + 1.0) = 4.0 m3/s -> 4.0 * 0.0864 = 0.3456 Hm3/dia
    assert sim["consumo_diario_hm3"] == pytest.approx(0.3456, abs=1e-4)
    # 70.0 Hm3 / 0.3456 = 202.5 dias hasta agotamiento; curva de 181 puntos (dias 0..180)
    assert sim["dias_hasta_agotamiento"] == pytest.approx(202.5, abs=0.2)
    assert sim["dias_hasta_umbral_critico"] is not None
    assert len(sim["serie_proyectada"]) == 181
    assert sim["serie_proyectada"][0]["dia"] == 0
    assert sim["serie_proyectada"][-1]["dia"] == 180
    assert sim["serie_proyectada"][0]["volumen_util_hm3"] > sim["serie_proyectada"][-1]["volumen_util_hm3"]


def test_autodema_2026_all_stations_csv_compatibility(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    """Verifica ingesta real desde data/processed/autodema_2026_all_stations.csv."""
    assert ALL_STATIONS_CSV.exists(), f"Falta CSV de Fase 1: {ALL_STATIONS_CSV}"

    with ALL_STATIONS_CSV.open("r", encoding="utf-8-sig", newline="") as fh:
        rows = list(csv.DictReader(fh))[:15]

    assert len(rows) == 15

    def _opt(val: str | None) -> float | None:
        return float(val) if val not in (None, "") else None

    for row in rows:
        payload = {
            "fecha": row["fecha"],
            "sistema": row["sistema"],
            "station_id": row["station_id"],
            "estacion": row["estacion"],
            "tipo_estacion": row["tipo_estacion"],
            "vol_util_max_hm3": _opt(row["vol_util_max_hm3"]),
            "nivel_embalse_msnm": _opt(row["nivel_embalse_msnm"]),
            "volumen_util_hm3": _opt(row["volumen_util_hm3"]),
            "porcentaje_llenado": _opt(row["porcentaje_llenado"]),
            "caudal_ingreso_m3s": _opt(row["caudal_ingreso_m3s"]),
            "caudal_descarga_m3s": _opt(row["caudal_descarga_m3s"]),
            "precipitacion_mm": _opt(row["precipitacion_mm"]),
            "evaporacion_mm": _opt(row["evaporacion_mm"]),
        }
        resp = client.post("/api/v1/telemetry", json=payload, headers=auth_headers)
        assert resp.status_code == 201, f"Fallo en fila {row}: {resp.text}"

    summary = client.get("/api/v1/summary").json()
    assert summary["total_lecturas"] == 15
    assert summary["total_estaciones"] >= 8


def test_ingest_classic_and_multisource_payloads(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    """Verifica compatibilidad retroactiva (clasico) + ingesta multi-fuente y alerta cruzada."""
    # 1. Payload clasico sin campos NASA/SENAMHI -> 201
    classic_resp = client.post(
        "/api/v1/telemetry",
        json=_dam_payload(fecha="2026-06-01", precipitacion_mm=1.0),
        headers=auth_headers,
    )
    assert classic_resp.status_code == 201
    classic_body = classic_resp.json()
    assert classic_body["nasa_precip_mm"] is None
    assert classic_body["senamhi_precip_mm"] is None
    assert classic_body["is_alert"] is False

    # 2. Payload multi-fuente completo con discrepancia de pluviometro -> 201 + DISCREPANCIA_PLUVIOMETRO
    multi_payload = {
        **_dam_payload(fecha="2026-06-02", precipitacion_mm=0.0),
        "nasa_precip_mm": 19.4,
        "nasa_temp_c": 4.2,
        "nasa_tmax_c": 11.8,
        "nasa_tmin_c": -3.1,
        "nasa_rh_pct": 64.5,
        "nasa_rad_mj_m2": 21.3,
        "senamhi_precip_mm": 17.2,
        "senamhi_tmax_c": 12.0,
        "senamhi_tmin_c": -2.8,
    }
    multi_resp = client.post(
        "/api/v1/telemetry",
        json=multi_payload,
        headers=auth_headers,
    )
    assert multi_resp.status_code == 201
    multi_body = multi_resp.json()
    assert multi_body["nasa_precip_mm"] == 19.4
    assert multi_body["nasa_rad_mj_m2"] == 21.3
    assert multi_body["senamhi_precip_mm"] == 17.2
    assert multi_body["is_alert"] is True
    assert multi_body["alert_severity"] == "ADVERTENCIA"
    assert "DISCREPANCIA_PLUVIOMETRO" in multi_body["alert_codes"]

    # 3. Exportacion CSV incluye las columnas multi-fuente
    csv_resp = client.get("/api/v1/export/csv", params={"station_id": "CHILI-EL-PANE"})
    assert csv_resp.status_code == 200
    assert "nasa_precip_mm" in csv_resp.text
    assert "senamhi_precip_mm" in csv_resp.text


def test_idempotent_upsert_by_station_and_date_preserves_latest_station_date(
    client: TestClient, auth_headers: dict[str, str]
) -> None:
    """Reenviar (station_id, fecha) actualiza el mismo registro sin duplicar ni retroceder stations."""
    # 1. Insertar fecha mas reciente (2026-12-03)
    r_dec = client.post(
        "/api/v1/telemetry",
        json=_dam_payload(fecha="2026-12-03", precipitacion_mm=1.0),
        headers=auth_headers,
    )
    assert r_dec.status_code == 201
    assert r_dec.json()["id"] == "CHILI-EL-PANE_2026-12-03"

    # 2. Reenviar misma fecha (2026-12-03) con datos enriquecidos NASA/SENAMHI -> mismo ID, 1 solo registro
    r_dec_upd = client.post(
        "/api/v1/telemetry",
        json={
            **_dam_payload(fecha="2026-12-03", precipitacion_mm=0.0),
            "nasa_precip_mm": 18.0,
            "senamhi_precip_mm": 5.5,
        },
        headers=auth_headers,
    )
    assert r_dec_upd.status_code == 201
    assert r_dec_upd.json()["id"] == "CHILI-EL-PANE_2026-12-03"
    assert r_dec_upd.json()["nasa_precip_mm"] == 18.0
    assert "DISCREPANCIA_PLUVIOMETRO" in r_dec_upd.json()["alert_codes"]

    # 3. Enviar fecha anterior (2026-01-05) -> no debe retroceder last_reading de stations
    r_jan = client.post(
        "/api/v1/telemetry",
        json=_dam_payload(fecha="2026-01-05", precipitacion_mm=4.0),
        headers=auth_headers,
    )
    assert r_jan.status_code == 201

    tel = client.get("/api/v1/telemetry", params={"station_id": "CHILI-EL-PANE"}).json()
    assert len(tel) == 2
    assert [r["fecha"] for r in tel] == ["2026-12-03", "2026-01-05"]
    assert tel[0]["nasa_precip_mm"] == 18.0

    stations = client.get("/api/v1/stations").json()
    assert len(stations) == 1
    assert stations[0]["last_reading"]["fecha"] == "2026-12-03"


def test_firestore_cache_avoids_repeated_scans_and_hot_updates() -> None:
    """Verifica que la cache TTL evita lecturas repetidas a Firestore y actualiza en caliente."""
    from app.repository import FirestoreRepository
    from app.schemas import TelemetryIn

    class _FakeSnap:
        def __init__(self, doc_id: str, data: dict[str, object]) -> None:
            self.id = doc_id
            self._data = data
            self.exists = True

        def to_dict(self) -> dict[str, object]:
            return dict(self._data)

    class _FakeDocRef:
        def __init__(self, store: dict[str, dict[str, object]], doc_id: str) -> None:
            self._store = store
            self._id = doc_id

        def set(self, data: dict[str, object], merge: bool = False) -> None:
            if merge and self._id in self._store:
                self._store[self._id].update(data)
            else:
                self._store[self._id] = dict(data)

        def get(self) -> _FakeSnap:
            snap = _FakeSnap(self._id, self._store.get(self._id, {}))
            snap.exists = self._id in self._store
            return snap

    class _FakeCollection:
        def __init__(self, name: str, store: dict[str, dict[str, object]], counters: dict[str, int]) -> None:
            self._name = name
            self._store = store
            self._counters = counters

        def stream(self) -> list[_FakeSnap]:
            self._counters[self._name] = self._counters.get(self._name, 0) + 1
            return [_FakeSnap(k, v) for k, v in self._store.items()]

        def document(self, doc_id: str | None = None) -> _FakeDocRef:
            return _FakeDocRef(self._store, doc_id or "auto-id")

    class _FakeFirestoreClient:
        def __init__(self) -> None:
            self.stores: dict[str, dict[str, dict[str, object]]] = {
                "telemetry": {},
                "stations": {},
                "anomalies": {},
            }
            self.stream_calls: dict[str, int] = {}

        def collection(self, name: str) -> _FakeCollection:
            return _FakeCollection(name, self.stores[name], self.stream_calls)

    fake_client = _FakeFirestoreClient()
    repo = FirestoreRepository(client=fake_client, cache_ttl_seconds=600.0)

    # Sembrar 1 lectura inicial y cargar caches
    repo.save_telemetry(TelemetryIn(**_dam_payload(fecha="2026-12-01")))
    assert len(repo.list_telemetry(limit=50)) == 1
    assert len(repo.list_stations()) == 1
    assert repo.get_summary().total_lecturas == 1
    assert fake_client.stream_calls.get("telemetry", 0) == 1
    assert fake_client.stream_calls.get("stations", 0) == 1

    # Llamadas repetidas deben servirse desde cache (0 nuevas llamadas stream)
    for _ in range(5):
        assert len(repo.list_telemetry(station_id="CHILI-EL-PANE", limit=50)) == 1
        assert len(repo.list_stations()) == 1
        assert repo.get_summary().total_lecturas == 1
    assert fake_client.stream_calls.get("telemetry", 0) == 1
    assert fake_client.stream_calls.get("stations", 0) == 1

    # Un POST nuevo actualiza la cache en caliente sin re-escanear Firestore
    repo.save_telemetry(TelemetryIn(**_dam_payload(fecha="2026-12-02")))
    assert len(repo.list_telemetry(limit=50)) == 2
    assert repo.get_summary().total_lecturas == 2
    assert fake_client.stream_calls.get("telemetry", 0) == 1
    assert fake_client.stream_calls.get("stations", 0) == 1


def test_firestore_429_triggers_transparent_fallback_with_3681_rows() -> None:
    """Ante 429 ResourceExhausted de Firestore, activa fallback con las 3,681 filas y 200 OK."""
    from app.main import create_app, get_repository
    from app.repository import FirestoreRepository

    class ResourceExhausted(Exception):
        pass

    class _QuotaExhaustedCollection:
        def stream(self) -> list[object]:
            raise ResourceExhausted("429 Quota exceeded.")

        def document(self, doc_id: str | None = None) -> object:
            raise ResourceExhausted("429 Quota exceeded.")

    class _QuotaExhaustedClient:
        def collection(self, name: str) -> _QuotaExhaustedCollection:
            return _QuotaExhaustedCollection()

    fallback_repo = FirestoreRepository(client=_QuotaExhaustedClient(), cache_ttl_seconds=600.0)
    app = create_app()
    app.dependency_overrides[get_repository] = lambda: fallback_repo

    with TestClient(app) as tc:
        summary_resp = tc.get("/api/v1/summary")
        assert summary_resp.status_code == 200
        summary = summary_resp.json()
        assert summary["total_lecturas"] == 3681
        assert summary["total_estaciones"] == 11
        assert summary["total_alertas"] == 545

        health_resp = tc.get("/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["storage_mode"] == "firestore (fallback-cache-429)"

        stations_resp = tc.get("/api/v1/stations")
        assert stations_resp.status_code == 200
        assert len(stations_resp.json()) == 11
        assert any(s["last_reading"]["fecha"] == "2026-12-03" for s in stations_resp.json())
