"""Descarga logos oficiales en PNG para las 5 capas de arquitectura (Diapositiva 4)."""

from __future__ import annotations

import urllib.request
from pathlib import Path

OUT_DIR = Path(__file__).resolve().parent / "assets" / "logos"
OUT_DIR.mkdir(parents=True, exist_ok=True)

BASE = "https://raw.githubusercontent.com/marwin1991/profile-technology-icons/main/icons"

LOGO_SOURCES: dict[str, list[str]] = {
    # Capa 1: IoT / Ingesta (ESP32 / Arduino / Wokwi)
    "esp32": [
        "https://img.icons8.com/color/144/arduino.png",
        f"{BASE}/c++.png",
    ],
    "iot_chip": [
        "https://img.icons8.com/color/144/microchip.png",
        "https://img.icons8.com/color/144/raspberry-pi.png",
    ],
    # Capa 2: Serverless API (FastAPI + Docker)
    "fastapi": [
        f"{BASE}/fastapi.png",
        "https://img.icons8.com/color/144/api-settings.png",
    ],
    "docker": [
        f"{BASE}/docker.png",
        "https://img.icons8.com/color/144/docker.png",
    ],
    # Capa 3: Datos NoSQL (Firebase / Firestore + SQLite)
    "firebase": [
        f"{BASE}/firebase.png",
        "https://img.icons8.com/color/144/firebase.png",
    ],
    "sqlite": [
        f"{BASE}/sqlite.png",
        "https://img.icons8.com/color/144/sql.png",
    ],
    # Capa 4: Visualizacion (React + Vite + Vercel)
    "react": [
        f"{BASE}/react.png",
        "https://img.icons8.com/color/144/react-native.png",
    ],
    "vite": [
        f"{BASE}/vite.png",
        "https://img.icons8.com/fluency/144/vite.png",
    ],
    "vercel": [
        "https://assets.vercel.com/image/upload/front/favicon/vercel/180x180.png",
        f"{BASE}/vercel.png",
    ],
    # Capa 5: Calidad y Carga (Python + Pytest + Locust)
    "python": [
        f"{BASE}/python.png",
        "https://img.icons8.com/color/144/python.png",
    ],
    "pytest": [
        f"{BASE}/pytest.png",
        "https://docs.pytest.org/en/stable/_static/pytest_logo_curves.svg",
    ],
    "locust": [
        "https://docs.locust.io/en/stable/_static/favicon.ico",
        "https://raw.githubusercontent.com/locustio/locust/master/docs/_static/locust_logo.png",
        "https://img.icons8.com/color/144/speed.png",
    ],
}

HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}


def download_all() -> None:
    from PIL import Image
    import io

    for name, urls in LOGO_SOURCES.items():
        saved = False
        for url in urls:
            try:
                req = urllib.request.Request(url, headers=HEADERS)
                with urllib.request.urlopen(req, timeout=12) as resp:
                    data = resp.read()
                img = Image.open(io.BytesIO(data)).convert("RGBA")
                out_path = OUT_DIR / f"{name}.png"
                img.save(out_path, "PNG")
                print(f"OK   {name:10s} <- {url} ({img.size[0]}x{img.size[1]})")
                saved = True
                break
            except Exception as exc:
                print(f"SKIP {name:10s} <- {url} ({exc})")
        if not saved:
            print(f"FAIL {name}")


if __name__ == "__main__":
    download_all()
