"""Configuracion de la aplicacion y umbrales hidraulicos AUTODEMA 2026."""

from __future__ import annotations

import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND_DIR = Path(__file__).resolve().parent.parent
PROJECT_ROOT = BACKEND_DIR.parent

# Cargar backend/.env para ejecucion local sin sobrescribir variables explicitas
load_dotenv(BACKEND_DIR / ".env", override=False)

# Normalizar GOOGLE_APPLICATION_CREDENTIALS relativo respecto a backend/
_creds_env = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS", "").strip()
if _creds_env:
    _creds_path = Path(_creds_env)
    if not _creds_path.is_absolute():
        os.environ["GOOGLE_APPLICATION_CREDENTIALS"] = str(
            (BACKEND_DIR / _creds_path).resolve()
        )

# ---------------------------------------------------------------------------
# Limites fisicos de validacion (consistentes con etl/clean_autodema_2026.py)
# ---------------------------------------------------------------------------
MIN_ELEVATION_MSNM: float = 2000.0
MAX_ELEVATION_MSNM: float = 6000.0
MAX_SURCHARGE_RATIO: float = 1.20  # >120% de capacidad max -> error fisico/digitacion

# ---------------------------------------------------------------------------
# Umbrales de alertas tempranas (consistentes con data/processed/etl_report.json)
# ---------------------------------------------------------------------------
CRITICAL_LOW_FILL_PCT: float = 25.0
HIGH_OVERFLOW_FILL_PCT: float = 95.0
HIGH_PRECIPITATION_MM: float = 15.0


def get_storage_mode() -> str:
    """Devuelve el modo de almacenamiento activo: 'local' (SQLite) o 'firestore' (GCP)."""
    mode = os.environ.get("STORAGE_MODE", "local").strip().lower()
    if mode not in {"local", "firestore"}:
        raise ValueError(
            f"Unsupported STORAGE_MODE='{mode}'. Expected 'local' or 'firestore'."
        )
    return mode


def get_local_db_path() -> Path:
    """Ruta de la base SQLite para desarrollo local y pruebas."""
    env_path = os.environ.get("LOCAL_DB_PATH", "").strip()
    if env_path:
        path = Path(env_path)
        return path if path.is_absolute() else (BACKEND_DIR / path)
    return BACKEND_DIR / "local_dev.db"


def get_anomalies_csv_path() -> Path:
    """Ruta al archivo anomalies_2026.csv (repo local o fallback dentro del contenedor backend/data/)."""
    env_path = os.environ.get("ANOMALIES_CSV_PATH", "").strip()
    if env_path:
        path = Path(env_path)
        return path if path.is_absolute() else (PROJECT_ROOT / path)
    repo_path = PROJECT_ROOT / "data" / "processed" / "anomalies_2026.csv"
    if repo_path.exists():
        return repo_path
    return BACKEND_DIR / "data" / "anomalies_2026.csv"


def get_iot_api_key() -> str | None:
    """API Key esperada desde variable de entorno IOT_API_KEY (nunca hardcodeada)."""
    key = os.environ.get("IOT_API_KEY", "").strip()
    return key or None


def get_allowed_origins() -> list[str]:
    """Lista de origenes CORS desde ALLOWED_ORIGINS."""
    raw = os.environ.get(
        "ALLOWED_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    )
    origins = [o.strip() for o in raw.split(",") if o.strip()]
    return origins or ["http://localhost:5173"]


def get_firestore_project_id() -> str | None:
    """ID opcional del proyecto GCP para cliente Firestore."""
    project_id = os.environ.get("FIRESTORE_PROJECT_ID", "").strip()
    return project_id or None


def get_firestore_cache_ttl_seconds() -> float:
    """TTL en segundos de la cache en memoria de Firestore (default: 600 s = 10 min)."""
    raw = os.environ.get("FIRESTORE_CACHE_TTL_SECONDS", "600").strip()
    try:
        val = float(raw)
        return max(1.0, val)
    except ValueError:
        return 600.0


def get_multisource_csv_path() -> Path:
    """Ruta al dataset limpio multi-fuente (repo local o fallback dentro del contenedor backend/data/)."""
    env_path = os.environ.get("MULTISOURCE_CSV_PATH", "").strip()
    if env_path:
        path = Path(env_path)
        return path if path.is_absolute() else (PROJECT_ROOT / path)
    repo_path = PROJECT_ROOT / "data" / "processed" / "multisource_2026_all_stations.csv"
    if repo_path.exists():
        return repo_path
    return BACKEND_DIR / "data" / "multisource_2026_all_stations.csv"
