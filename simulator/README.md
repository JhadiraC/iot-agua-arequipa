# Simulador de Nodos ESP32 — AUTODEMA 2026 (`simulator/`)

Reproduce lecturas reales de `data/processed/autodema_2026_all_stations.csv` hacia `POST /api/v1/telemetry` con soporte para `--only-represas`, `--limit` e `--inject-anomaly`.

## Ejemplos de uso (desde la raíz del proyecto)

### Prueba rápida de 50 lecturas de represas + inyección de anomalía `422`
```powershell
python simulator/esp32_simulator.py `
  --url http://127.0.0.1:8080/api/v1/telemetry `
  --api-key utp-arequipa-local-dev-key `
  --only-represas `
  --limit 50 `
  --mode concurrent `
  --workers 5 `
  --interval 0 `
  --inject-anomaly
```

### Carga completa local de las 11 estaciones (`3,681` lecturas)
```powershell
python simulator/esp32_simulator.py `
  --url http://127.0.0.1:8080/api/v1/telemetry `
  --api-key utp-arequipa-local-dev-key `
  --mode concurrent `
  --workers 8 `
  --interval 0
```

Exporta las latencias a `simulator/latency_results.csv` (`timestamp,station_id,status_code,latency_ms`).

## Sketch Wokwi (`wokwi_esp32_sketch.ino`)
Simula el nodo `CHILI-EL-PANE` (Represa El Pañe, Sistema Chili) enviando lecturas reales 2026 al endpoint `/api/v1/telemetry`.
