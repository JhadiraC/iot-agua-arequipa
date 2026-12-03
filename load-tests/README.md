# Pruebas de Carga con Locust — AUTODEMA 2026 (`load-tests/`)

Usa `load-tests/locustfile.py` con las **`3,681` lecturas reales** de `data/processed/autodema_2026_all_stations.csv` (esquema en español, IDs como `CHILI-EL-PANE`) y una mezcla de:
- **70%** `POST /api/v1/telemetry` (lecturas válidas → `HTTP 201`)
- **10%** `POST /api/v1/telemetry [anomaly-422]` (dato corrupto `nivel_embalse_msnm=441.42` → valida resiliencia `HTTP 422`)
- **10%** `GET /api/v1/stations` (`HTTP 200`)
- **10%** `GET /health` (`HTTP 200`)

## Instalación
```powershell
backend\.venv\Scripts\pip.exe install -r load-tests/requirements.txt
```

## Presupuesto de cuota gratuita de Cloud Firestore (20,000 escrituras/día)

| Escenario | Nodos (`-u`) | Ramp-up (`-r`) | Duración (`-t`) | Escrituras Firestore aprox. | CSV de salida |
| --- | ---: | ---: | ---: | ---: | --- |
| 1. Carga baja | 5 | 5/s | 45 s | ~115 | `load-tests/results/run_5_*.csv` |
| 2. Carga media | 50 | 10/s | 45 s | ~1,125 | `load-tests/results/run_50_*.csv` |
| 3. Pico / Autoescalado | 200 | 25/s | 45 s | ~4,500 | `load-tests/results/run_200_*.csv` |
| **Total 3 escenarios** | — | — | **2m 15s** | **~5,740 (< 29% cuota diaria)** | — |

## Ejecución reproducible en PowerShell (desde la raíz del proyecto)

### Opción A — Script automatizado (`run_scenarios.ps1`)
```powershell
.\load-tests\run_scenarios.ps1 -TargetUrl "http://127.0.0.1:8080" -ApiKey "tu-api-key" -Duration "45s"
```

### Opción B — Comandos individuales
```powershell
$env:IOT_API_KEY = "tu-api-key"
New-Item -ItemType Directory -Force -Path load-tests\results | Out-Null

# Escenario 1: 5 nodos concurrentes
backend\.venv\Scripts\locust.exe -f load-tests/locustfile.py --headless -u 5 -r 5 -t 45s --host http://127.0.0.1:8080 --csv load-tests/results/run_5

# Escenario 2: 50 nodos concurrentes
backend\.venv\Scripts\locust.exe -f load-tests/locustfile.py --headless -u 50 -r 10 -t 45s --host http://127.0.0.1:8080 --csv load-tests/results/run_50

# Escenario 3: 200 nodos concurrentes (Cloud Run)
backend\.venv\Scripts\locust.exe -f load-tests/locustfile.py --headless -u 200 -r 25 -t 45s --host https://TU-SERVICIO.run.app --csv load-tests/results/run_200
```
