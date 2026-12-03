# SIMHEI – AUTODEMA 2026 | Sistema IoT Serverless de Monitoreo Hídrico (Arequipa)

Proyecto final del curso **Servicios Cloud** basado en la **Idea 4: Sistema IoT con backend serverless**. Procesa los **24 reportes Excel oficiales de todo el año 2026** del portal **SIMHEI – AUTODEMA** (sistemas regulados **Chili** y **Colca**, Arequipa, Perú), alineado con el artículo científico de **Alvarez Cabana et al. (*Environments*, MDPI, julio 2026)** sobre vulnerabilidad hídrica y *Critical-Storage Days* en la Represa El Pañe.

---

## Arquitectura del Sistema

```mermaid
flowchart LR
    A["Nodos ESP32 Simulados\n(simulator/esp32_simulator.py\n+ Wokwi CHILI-EL-PANE)"] -->|"HTTPS POST /api/v1/telemetry\nHeader: X-API-KEY"| B["Backend Serverless\nFastAPI + Pydantic v2\n(Google Cloud Run / Local)"]
    B -->|"Validacion fisica HTTP 422"| AN[("Auditoria de Anomalias\nanomalies + anomalies_2026.csv")]
    B -->|"Escritura + Upsert"| C[("Cloud Firestore / SQLite\n• telemetry\n• stations")]
    B -->|"Middleware Observabilidad"| M["/api/v1/cloud-metrics\n(avg, p95, % disponibilidad)"]
    D["Dashboard Web Modo Claro\nReact + Vite + Tailwind + Recharts\n(5 Pestanas)"] -->|"HTTPS GET/POST"| B
    E["Pruebas de Carga\nLocust (5 / 50 / 200 nodos)"] -->|"POST/GET"| B
```

---

## Valor Diferencial frente al Portal SIMHEI – AUTODEMA

| Capacidad | Portal tradicional SIMHEI – AUTODEMA | Nuestra Plataforma Serverless (2026) |
| --- | --- | --- |
| **Formato de datos** | 24 archivos Excel mensuales separados con celdas combinadas y errores de tipeo (`Caudal ?Recibido`, `Total Sist.`) | Pipeline ETL automatizado (`3,681` filas limpias en formato largo + API REST + descarga CSV) |
| **Auditoría de calidad de datos** | Publica valores corruptos sin alerta (ej. `441.42 m.s.n.m.`, `41485.54 m.s.n.m.`, `95,386 Hm³`) | Detecta y separa **`23` anomalías reales** en `anomalies_2026.csv` + rechaza en vivo con **`HTTP 422`** |
| **Alertas tempranas** | Tablas estáticas sin semáforo | Motor automático: `CRITICA` (`< 25%`), `ADVERTENCIA` (`≥ 95%` rebose o `≥ 15 mm` lluvia) |
| **Vulnerabilidad hídrica** | No calcula días críticos ni ranking | Endpoint `GET /api/v1/analytics/critical-days` (*Critical-Storage Days* 2026 y ranking por represa) |
| **Simulación “Qué pasa si”** | No disponible | `POST /api/v1/analytics/simulate-autonomy` (curva determinística hasta `180` días para `+0%`, `+25%`, `+50%`, `+100%` demanda y estiaje) |
| **Observabilidad Cloud** | No expone métricas SRE | Middleware en vivo (`GET /api/v1/cloud-metrics`: latencia prom./p50/p95, errores y `%` disponibilidad) |

---

## Resumen del Dataset Real 2026 (Fase 1 — ETL)

Ejecución de `etl/clean_autodema_2026.py` sobre los **24 archivos `.xlsx`** de `data/raw/` (`2026-01-01` al `2026-12-03`, `337` días únicos):
- **Filas limpias totales** (`data/processed/autodema_2026_all_stations.csv`): **`3,681`** (`Chili`: `2,337` · `Colca`: `1,344`)
- **Estaciones detectadas (`11`)**: **`8` represas** (`2,673` filas en `autodema_2026_represas.csv`: `CHILI-EL-PANE`, `CHILI-BAMPUTANE`, `CHILI-DIQUE-ESPANOLES`, `CHILI-PILLONES`, `CHILI-CHALHUANCA`, `CHILI-EL-FRAYLE`, `CHILI-AGUADA-BLANCA`, `COLCA-CONDOROMA`) y **`3` bocatomas** (`1,008` filas: `COLCA-TUTI`, `COLCA-PITAY`, `COLCA-SANTA-RITA`)
- **Alertas detectadas**: **`538`** (`14.62%` — `209` `VOLUMEN_CRITICO_BAJO`, `267` `NIVEL_MAXIMO_REBOSE`, `74` `PRECIPITACION_INTENSA`)
- **Anomalías reales auditadas** (`data/processed/anomalies_2026.csv`): **`23`** (`20` en Dique los Españoles, `1` en Bamputañe, `1` en Chalhuanca, `1` en Condoroma)

---

## Estructura del Proyecto

```text
iot-agua-arequipa/
├── data/
│   ├── raw/                  # 24 archivos Excel reales AUTODEMA 2026 (Chili y Colca)
│   └── processed/            # autodema_2026_all_stations.csv, autodema_2026_represas.csv, anomalies_2026.csv, etl_report.json
├── etl/
│   └── clean_autodema_2026.py
├── backend/
│   ├── app/                  # main.py, config.py, schemas.py, alerts.py, analytics.py, metrics.py, repository.py
│   ├── tests/                # Suite pytest (17 pruebas unitarias y de integracion)
│   ├── Dockerfile            # Imagen ligera python:3.11-slim (puerto dinamico $PORT)
│   ├── .dockerignore
│   ├── .env.example
│   ├── firestore.indexes.json
│   └── requirements.txt
├── simulator/
│   ├── esp32_simulator.py    # CLI con --only-represas, --limit, --inject-anomaly y latency_results.csv
│   ├── wokwi_esp32_sketch.ino # Sketch ESP32 para CHILI-EL-PANE
│   └── README.md
├── dashboard/                # React + Vite + Tailwind + Recharts (100% Modo Claro, 5 pestanas)
│   ├── src/components/       # TabExecutiveSummary, TabTimeSeriesAlerts, TabVulnerabilitySimulator, TabDataQuality, TabCloudObservability
│   ├── .env.example          # VITE_API_URL
│   └── package.json
├── load-tests/
│   ├── locustfile.py         # Carga real AUTODEMA 2026 (70% POST, 10% 422, 10% stations, 10% health)
│   ├── run_scenarios.ps1     # Ejecuta escenarios 5, 50 y 200 nodos exportando CSV
│   ├── requirements.txt
│   └── README.md
└── .gitignore
```

---

## 1. Ejecución en Modo Local (`STORAGE_MODE=local`, sin consumo de cuota cloud)

### Paso 1 — ETL (opcional, los 4 archivos de `data/processed/` ya están generados)
```powershell
python etl/clean_autodema_2026.py
```

### Paso 2 — Backend FastAPI + Pruebas `pytest`
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Ejecutar pruebas automatizadas (17 passed)
pytest

# Crear backend/.env desde plantilla (NO subir .env a Git)
Copy-Item .env.example .env
# Asegurar en backend/.env:
#   STORAGE_MODE=local
#   LOCAL_DB_PATH=local_dev.db
#   IOT_API_KEY=tu-clave-local

uvicorn app.main:app --host 127.0.0.1 --port 8080 --reload
```
Documentación interactiva OpenAPI en `http://127.0.0.1:8080/docs`.

### Paso 3 — Simulador ESP32 (en otra terminal, desde la raíz)
```powershell
# Prueba rapida (60 lecturas + inyeccion de anomalia HTTP 422)
python simulator/esp32_simulator.py `
  --url http://127.0.0.1:8080/api/v1/telemetry `
  --api-key tu-clave-local `
  --limit 60 `
  --mode concurrent `
  --workers 5 `
  --interval 0 `
  --inject-anomaly
```

### Paso 4 — Dashboard Web en Modo Claro (en otra terminal)
```powershell
cd dashboard
Copy-Item .env.example .env
npm install
npm run dev
```
Abre `http://127.0.0.1:5173/`.

---

## 2. Cambio a Cloud Firestore (`STORAGE_MODE=firestore`)

1. En Firebase Console → **Configuración del proyecto → Cuentas de servicio**, genera una clave privada JSON y guárdala como `backend/firebase-key.json` (**bloqueada automáticamente por `.gitignore`**).
2. En `backend/.env` (también ignorado por Git), configura:
   ```env
   STORAGE_MODE=firestore
   GOOGLE_APPLICATION_CREDENTIALS=./firebase-key.json
   FIRESTORE_PROJECT_ID=tu-proyecto-gcp
   IOT_API_KEY=tu-clave-secreta
   ALLOWED_ORIGINS=http://localhost:5173,http://127.0.0.1:5173
   ```
3. Reinicia `uvicorn`. Para cuidar la cuota gratuita de Firestore (`20,000` escrituras y `50,000` lecturas/día), el backend incluye caché TTL de `60 s` en `/summary` y `/stations`, colección `stations` con `merge=True`, y el dashboard arranca en modo de refresco **Manual**.

---

## 3. Despliegue Contenerizado (Docker y Google Cloud Run)

### Construcción y prueba local con Docker
```powershell
cd backend
docker build -t autodema-iot-backend .
docker run --rm -p 8080:8080 -e STORAGE_MODE=local -e IOT_API_KEY=dev-key autodema-iot-backend
```

### Despliegue en Google Cloud Run (Plan Blaze / Créditos educativos)
```powershell
$PROJECT_ID = "tu-proyecto-gcp"
$REGION     = "us-central1"
$SERVICE    = "autodema-iot-api"
$SA_NAME    = "iot-api-runner"
$SA_EMAIL   = "$SA_NAME@$PROJECT_ID.iam.gserviceaccount.com"

gcloud config set project $PROJECT_ID
gcloud services enable run.googleapis.com firestore.googleapis.com secretmanager.googleapis.com cloudbuild.googleapis.com

# Service Account con minimo privilegio (sin archivos JSON en produccion)
gcloud iam service-accounts create $SA_NAME --display-name="AUTODEMA IoT Cloud Run SA"
gcloud projects add-iam-policy-binding $PROJECT_ID --member="serviceAccount:$SA_EMAIL" --role="roles/datastore.user"
gcloud projects add-iam-policy-binding $PROJECT_ID --member="serviceAccount:$SA_EMAIL" --role="roles/secretmanager.secretAccessor"

# Guardar IOT_API_KEY en Secret Manager
$SECRET_VAL = Read-Host "Ingresa IOT_API_KEY segura"
$SECRET_VAL | gcloud secrets create IOT_API_KEY --data-file=-

# Desplegar indices compuestos de Firestore (backend/firestore.indexes.json)
firebase use $PROJECT_ID
firebase deploy --only firestore:indexes

# Desplegar Cloud Run con limite de instancias para proteger presupuesto
gcloud run deploy $SERVICE `
  --source ./backend `
  --region $REGION `
  --platform managed `
  --allow-unauthenticated `
  --service-account $SA_EMAIL `
  --set-env-vars "STORAGE_MODE=firestore,ALLOWED_ORIGINS=https://TU-DASHBOARD.vercel.app" `
  --set-secrets "IOT_API_KEY=IOT_API_KEY:latest" `
  --min-instances 0 `
  --max-instances 5 `
  --memory 512Mi
```

> **Alternativa sin tarjeta (Plan Spark)**: mantén Cloud Firestore en Firebase Spark, despliega `backend/Dockerfile` en **Render Free Tier** (cargando `IOT_API_KEY` y la credencial JSON como *Secret File*) y despliega `dashboard/` en **Vercel** o **Firebase Hosting** configurando `VITE_API_URL`.

---

## 4. Pruebas de Carga con Locust (5, 50 y 200 nodos)

```powershell
backend\.venv\Scripts\pip.exe install -r load-tests/requirements.txt
.\load-tests\run_scenarios.ps1 -TargetUrl "http://127.0.0.1:8080" -ApiKey "tu-clave-local" -Duration "45s"
```
Ver detalle de presupuesto de escrituras y comandos individuales en [`load-tests/README.md`](load-tests/README.md).

---

## Seguridad y Control de Versiones

`.gitignore` bloquea `.env`, `.env.*`, `*key.json`, `*credentials*.json`, `local_dev.db`, `*.db`, `.venv/`, `node_modules/`, `dashboard/dist/` y `__pycache__/`. Nunca se almacenan credenciales ni API keys en el código fuente.
