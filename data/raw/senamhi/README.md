# Datos Meteorológicos Oficiales — SENAMHI Perú (Arequipa)

Esta carpeta recibe los archivos reales descargados del portal oficial del **SENAMHI** para enriquecer la serie maestra de **SIMHEI – AUTODEMA (2026)**.

> **Importante:** Este proyecto **no genera ni simula** datos falsos del SENAMHI. Si esta carpeta no contiene archivos `.csv` o `.xlsx`, `etl/clean_senamhi_2026.py` generará `data/processed/senamhi_2026.csv` vacío (solo encabezados) sin interrumpir el resto del sistema.

## Cómo descargar datos reales

1. Ingresa al portal de datos abiertos del SENAMHI:
   `https://observatorio.senamhi.gob.pe/investigadores/datos`
2. Filtra por **Departamento: Arequipa** y descarga el periodo **2026** en formato `.csv` o `.xlsx` para estaciones cercanas a las cuencas **Chili** y **Colca** (por ejemplo: *Imata*, *Patahuasi*, *Sibayo*, *Chivay*, *La Pampilla*).
3. Guarda los archivos descargados dentro de `data/raw/senamhi/` usando el nombre clave definido en `etl/senamhi_mapping.json`, por ejemplo:
   - `imata_2026.csv` (o `.xlsx`)
   - `patahuasi_2026.csv`
   - `sibayo_2026.csv`
   - `chivay_2026.csv`
   - `la_pampilla_2026.csv`
4. Ejecuta el pipeline multi-fuente:
   ```powershell
   .\backend\.venv\Scripts\python.exe etl\clean_senamhi_2026.py
   .\backend\.venv\Scripts\python.exe etl\merge_multisource_2026.py
   ```
