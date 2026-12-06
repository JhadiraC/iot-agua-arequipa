"""Generador ejecutivo de presentacion PowerPoint (12 diapositivas, Modo Claro optimizado).

Lee datos reales desde data/processed/etl_report.json, data/processed/anomalies_2026.csv
y data/processed/autodema_2026_represas.csv, genera graficos de alta resolucion en Modo Claro
y construye docs/Presentacion_IoT_AUTODEMA_2026.pptx con notas del presentador en las 12 laminas.
"""

from __future__ import annotations

import csv
import json
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
from lxml import etree
from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import MSO_ANCHOR, PP_ALIGN
from pptx.util import Inches, Pt

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.analytics import compute_critical_days_ranking, run_autonomy_simulation
from app.repository import SQLiteLocalRepository
from app.schemas import AutonomySimulationRequest

ETL_REPORT_PATH = PROJECT_ROOT / "data" / "processed" / "etl_report.json"
ANOMALIES_CSV_PATH = PROJECT_ROOT / "data" / "processed" / "anomalies_2026.csv"
REPRESAS_CSV_PATH = PROJECT_ROOT / "data" / "processed" / "autodema_2026_represas.csv"
REF_MAP_PATH = PROJECT_ROOT / "docs" / "referencias" / "FiveWatershedsStations.jpg"
ASSETS_DIR = PROJECT_ROOT / "docs" / "assets"
IMG_PORTADA = ASSETS_DIR / "img_portada_represa.jpg"
IMG_VALOR = ASSETS_DIR / "img_valor_cloud.jpg"
IMG_ETL = ASSETS_DIR / "img_etl_pipeline.jpg"
IMG_AUDITORIA = ASSETS_DIR / "img_auditoria_422.jpg"
IMG_DASHBOARD = ASSETS_DIR / "img_dashboard_mockup.jpg"
IMG_DEMO = ASSETS_DIR / "img_demo_cloud.jpg"
LOGOS_DIR = ASSETS_DIR / "logos"
OUTPUT_PPTX = PROJECT_ROOT / "docs" / "Presentacion_IoT_AUTODEMA_2026.pptx"

# Paleta 100% Modo Claro Institucional
C_BG = RGBColor(0xF8, 0xFA, 0xFC)
C_WHITE = RGBColor(0xFF, 0xFF, 0xFF)
C_BORDER = RGBColor(0xCB, 0xD5, 0xE1)
C_BORDER_SOFT = RGBColor(0xE2, 0xE8, 0xF0)
C_TEXT = RGBColor(0x0F, 0x17, 0x2A)
C_MUTED = RGBColor(0x47, 0x55, 0x69)
C_PRIMARY = RGBColor(0x03, 0x69, 0xA1)
C_SECONDARY = RGBColor(0x0E, 0xA5, 0xE9)
C_PRIMARY_SOFT = RGBColor(0xE0, 0xF2, 0xFE)
C_GREEN = RGBColor(0x15, 0x80, 0x3D)
C_GREEN_SOFT = RGBColor(0xEC, 0xFD, 0xF5)
C_AMBER = RGBColor(0xB4, 0x53, 0x09)
C_AMBER_SOFT = RGBColor(0xFF, 0xFB, 0xEB)
C_RED = RGBColor(0xB9, 0x1C, 0x1C)
C_RED_SOFT = RGBColor(0xFE, 0xF2, 0xF2)
C_ROW_ALT = RGBColor(0xF1, 0xF5, 0xF9)

plt.rcParams.update(
    {
        "figure.facecolor": "#FFFFFF",
        "axes.facecolor": "#FFFFFF",
        "axes.edgecolor": "#CBD5E1",
        "axes.labelcolor": "#334155",
        "xtick.color": "#475569",
        "ytick.color": "#475569",
        "text.color": "#0F172A",
        "font.family": "DejaVu Sans",
    }
)


# ---------------------------------------------------------------------------
# Graficos reales (Matplotlib 250 DPI en Modo Claro, proporcion ajustada)
# ---------------------------------------------------------------------------
def make_fill_chart(out_path: Path) -> None:
    targets = {
        "CHILI-EL-PANE": ("El Pañe (Chili)", "#0369A1"),
        "COLCA-CONDOROMA": ("Condoroma (Colca)", "#0EA5E9"),
        "CHILI-DIQUE-ESPANOLES": ("Dique Españoles", "#B91C1C"),
        "CHILI-PILLONES": ("Pillones (Chili)", "#B45309"),
    }
    series: dict[str, tuple[list[datetime], list[float]]] = {k: ([], []) for k in targets}
    with REPRESAS_CSV_PATH.open("r", encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            sid = row["station_id"]
            if sid in series and row["porcentaje_llenado"]:
                series[sid][0].append(datetime.strptime(row["fecha"], "%Y-%m-%d"))
                series[sid][1].append(float(row["porcentaje_llenado"]))

    fig, ax = plt.subplots(figsize=(6.2, 4.15), dpi=250)
    for sid, (lbl, col) in targets.items():
        ax.plot(series[sid][0], series[sid][1], label=lbl, color=col, lw=2.1)
    ax.axhline(25, color="#B91C1C", ls="--", lw=1.3, label="Crítico (25%)")
    ax.axhline(95, color="#B45309", ls=":", lw=1.3, label="Rebose (95%)")
    ax.set_ylim(0, 110)
    ax.set_ylabel("% de Llenado", fontsize=9.5, fontweight="bold")
    ax.set_title("Evolución Real del Almacenamiento 2026 (AUTODEMA)", fontsize=10.5, fontweight="bold", pad=8)
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b"))
    ax.grid(True, ls="--", alpha=0.45, color="#CBD5E1")
    ax.legend(fontsize=8.0, loc="upper right", ncol=2, frameon=True, facecolor="#FFFFFF", edgecolor="#CBD5E1")
    fig.tight_layout(pad=0.6)
    fig.savefig(out_path, dpi=250, bbox_inches="tight", facecolor="#FFFFFF")
    plt.close(fig)


def make_critical_days_chart(ranking: list, out_path: Path) -> None:
    names = [r.estacion.replace("Represa ", "") for r in ranking][::-1]
    scores = [r.puntaje_vulnerabilidad for r in ranking][::-1]
    days = [r.dias_criticos for r in ranking][::-1]
    colors = [
        "#B91C1C" if s >= 65 else "#B45309" if s >= 45 else "#0369A1" if s >= 25 else "#15803D"
        for s in scores
    ]

    fig, ax = plt.subplots(figsize=(6.7, 4.1), dpi=250)
    bars = ax.barh(names, scores, color=colors, height=0.64)
    ax.set_xlim(0, 86)
    ax.set_xlabel("Puntaje de Vulnerabilidad Hídrica (0–100)", fontsize=9, fontweight="bold")
    ax.set_title("Ranking Critical-Storage Days 2026 (8 Represas)", fontsize=10.5, fontweight="bold", pad=8)
    ax.grid(axis="x", ls="--", alpha=0.45, color="#CBD5E1")
    ax.set_axisbelow(True)
    for bar, sc, d in zip(bars, scores, days):
        ax.text(sc + 1.3, bar.get_y() + bar.get_height() / 2, f"{sc:.1f}  ({d} d <25%)",
                va="center", fontsize=8.3, fontweight="bold", color="#0F172A")
    fig.tight_layout(pad=0.6)
    fig.savefig(out_path, dpi=250, bbox_inches="tight", facecolor="#FFFFFF")
    plt.close(fig)


def make_autonomy_chart(repo: SQLiteLocalRepository, out_path: Path) -> None:
    st_map = {st.station_id: st for st in repo.list_stations(tipo_estacion="represa")}
    fig, axes = plt.subplots(1, 2, figsize=(12.2, 3.65), dpi=250, sharey=True)
    configs = [
        ("CHILI-EL-PANE", "Represa El Pañe (37.3 Hm³ · 38.4%)", axes[0]),
        ("COLCA-CONDOROMA", "Represa Condoroma (106.4 Hm³ · 40.8%)", axes[1]),
    ]
    scenarios = [
        (0, "+0% demanda", "#0369A1"),
        (25, "+25% demanda", "#0EA5E9"),
        (50, "+50% demanda", "#B45309"),
        (100, "+100% demanda", "#B91C1C"),
    ]
    for sid, title, ax in configs:
        recs = repo.list_telemetry(station_id=sid, tipo_estacion="represa", limit=5000)
        for pct, lbl, col in scenarios:
            res = run_autonomy_simulation(
                AutonomySimulationRequest(
                    station_id=sid,
                    demand_increase_pct=pct,
                    dry_season_no_inflow=True,
                    critical_threshold_pct=25.0,
                    horizon_days=180,
                ),
                st_map[sid],
                recs,
            )
            ax.plot(
                [p.dia for p in res.serie_proyectada],
                [p.porcentaje_llenado for p in res.serie_proyectada],
                label=f"{lbl} ({res.dias_hasta_umbral_critico} d)",
                color=col,
                lw=2.2,
            )
        ax.axhline(25, color="#B91C1C", ls="--", lw=1.3)
        ax.text(6, 26.2, "Umbral crítico 25%", fontsize=8.0, color="#B91C1C", fontweight="bold")
        ax.set_title(title, fontsize=10.2, fontweight="bold", pad=6)
        ax.set_xlabel("Días de estiaje sin aportes nuevos", fontsize=8.8)
        ax.set_xlim(0, 180)
        ax.set_ylim(0, 45)
        ax.grid(True, ls="--", alpha=0.45, color="#CBD5E1")
        ax.legend(fontsize=8.0, loc="upper right", frameon=True, facecolor="#FFFFFF", edgecolor="#CBD5E1")
    axes[0].set_ylabel("% Llenado Proyectado", fontsize=9.2, fontweight="bold")
    fig.tight_layout(pad=0.6)
    fig.savefig(out_path, dpi=250, bbox_inches="tight", facecolor="#FFFFFF")
    plt.close(fig)


def make_locust_chart(out_path: Path) -> None:
    labels = ["GET /health", "GET /stations", "POST (422)", "POST (201)"]
    p50 = [3, 7, 23, 29]
    p95 = [73, 140, 345, 230]
    x = list(range(len(labels)))
    w = 0.35
    fig, ax = plt.subplots(figsize=(6.1, 3.8), dpi=250)
    b1 = ax.bar([i - w / 2 for i in x], p50, width=w, label="Latencia p50 (ms)", color="#0369A1")
    b2 = ax.bar([i + w / 2 for i in x], p95, width=w, label="Latencia p95 (ms)", color="#0EA5E9")
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=8.8)
    ax.set_ylabel("Latencia (ms)", fontsize=9.2, fontweight="bold")
    ax.set_title("Prueba Real Locust (100 reqs · 0.00% fallos)", fontsize=10.2, fontweight="bold", pad=8)
    ax.set_ylim(0, 405)
    ax.grid(axis="y", ls="--", alpha=0.45, color="#CBD5E1")
    ax.set_axisbelow(True)
    for bars in (b1, b2):
        for bar in bars:
            h = bar.get_height()
            ax.text(bar.get_x() + bar.get_width() / 2, h + 7, f"{int(h)} ms", ha="center", fontsize=8.0, fontweight="bold")
    ax.legend(fontsize=8.5, loc="upper left", frameon=True, facecolor="#FFFFFF", edgecolor="#CBD5E1")
    fig.tight_layout(pad=0.6)
    fig.savefig(out_path, dpi=250, bbox_inches="tight", facecolor="#FFFFFF")
    plt.close(fig)


# ---------------------------------------------------------------------------
# Helpers PowerPoint (Modo Claro, Balance Visual y Notas del Presentador)
# ---------------------------------------------------------------------------
def add_transition(slide, kind: str = "fade") -> None:
    p_ns = "http://schemas.openxmlformats.org/presentationml/2006/main"
    tr = etree.Element(f"{{{p_ns}}}transition", spd="med")
    if kind == "push":
        etree.SubElement(tr, f"{{{p_ns}}}push", dir="l")
    else:
        etree.SubElement(tr, f"{{{p_ns}}}fade")
    slide._element.append(tr)


def set_notes(slide, text: str) -> None:
    slide.notes_slide.notes_text_frame.text = text


def set_light_bg(slide) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = C_BG


def add_slide_chrome(slide, kicker: str, title: str, page_num: int, footer_ref: str = "") -> None:
    set_light_bg(slide)
    add_transition(slide, "fade" if page_num % 2 == 1 else "push")

    bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.09))
    bar.fill.solid()
    bar.fill.fore_color.rgb = C_PRIMARY
    bar.line.fill.background()

    pill = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.45), Inches(0.20), Inches(4.5), Inches(0.30))
    pill.fill.solid()
    pill.fill.fore_color.rgb = C_PRIMARY_SOFT
    pill.line.fill.background()
    tf = pill.text_frame
    tf.margin_left = Inches(0.12)
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.text = kicker.upper()
    p.font.size = Pt(9.2)
    p.font.bold = True
    p.font.color.rgb = C_PRIMARY

    tb = slide.shapes.add_textbox(Inches(0.45), Inches(0.55), Inches(12.43), Inches(0.54))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = title
    p.font.size = Pt(24)
    p.font.bold = True
    p.font.color.rgb = C_TEXT

    sep = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.45), Inches(1.13), Inches(12.43), Inches(0.025))
    sep.fill.solid()
    sep.fill.fore_color.rgb = C_BORDER_SOFT
    sep.line.fill.background()

    ft = slide.shapes.add_textbox(Inches(0.45), Inches(7.14), Inches(11.2), Inches(0.26))
    p = ft.text_frame.paragraphs[0]
    p.text = footer_ref or "Servicios Cloud · Plataforma IoT Serverless AUTODEMA 2026 (Chili y Colca)"
    p.font.size = Pt(8.8)
    p.font.color.rgb = C_MUTED

    pg = slide.shapes.add_textbox(Inches(12.05), Inches(7.14), Inches(0.83), Inches(0.26))
    p = pg.text_frame.paragraphs[0]
    p.alignment = PP_ALIGN.RIGHT
    p.text = f"{page_num} / 12"
    p.font.size = Pt(9.5)
    p.font.bold = True
    p.font.color.rgb = C_PRIMARY


def add_card(
    slide,
    x: float,
    y: float,
    w: float,
    h: float,
    title: str,
    bullets: list[str],
    accent: RGBColor = C_PRIMARY,
    fill_rgb: RGBColor = C_WHITE,
    title_pt: float = 13.0,
    body_pt: float = 11.5,
    center_v: bool = True,
) -> None:
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    box.fill.solid()
    box.fill.fore_color.rgb = fill_rgb
    box.line.color.rgb = C_BORDER
    box.line.width = Pt(1.1)

    stripe = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(y + 0.08), Inches(0.09), Inches(h - 0.16))
    stripe.fill.solid()
    stripe.fill.fore_color.rgb = accent
    stripe.line.fill.background()

    tb = slide.shapes.add_textbox(Inches(x + 0.2), Inches(y + 0.1), Inches(w - 0.32), Inches(h - 0.2))
    tf = tb.text_frame
    tf.word_wrap = True
    if center_v:
        tf.vertical_anchor = MSO_ANCHOR.MIDDLE

    p0 = tf.paragraphs[0]
    p0.text = title
    p0.font.size = Pt(title_pt)
    p0.font.bold = True
    p0.font.color.rgb = accent

    for b in bullets:
        p = tf.add_paragraph()
        p.text = b
        p.font.size = Pt(body_pt)
        p.font.color.rgb = C_TEXT
        p.space_before = Pt(5)


def add_kpi(
    slide, x: float, y: float, w: float, h: float, label: str, value: str, sub: str, color: RGBColor, bg: RGBColor
) -> None:
    box = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    box.fill.solid()
    box.fill.fore_color.rgb = bg
    box.line.color.rgb = C_BORDER
    box.line.width = Pt(1.1)

    top_strip = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x + 0.1), Inches(y), Inches(w - 0.2), Inches(0.06))
    top_strip.fill.solid()
    top_strip.fill.fore_color.rgb = color
    top_strip.line.fill.background()

    tb = slide.shapes.add_textbox(Inches(x + 0.15), Inches(y + 0.12), Inches(w - 0.3), Inches(h - 0.2))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE

    p1 = tf.paragraphs[0]
    p1.text = label.upper()
    p1.font.size = Pt(9.5)
    p1.font.bold = True
    p1.font.color.rgb = C_MUTED

    p2 = tf.add_paragraph()
    p2.text = value
    p2.font.size = Pt(28)
    p2.font.bold = True
    p2.font.color.rgb = color
    p2.space_before = Pt(2)

    p3 = tf.add_paragraph()
    p3.text = sub
    p3.font.size = Pt(10.2)
    p3.font.color.rgb = C_MUTED
    p3.space_before = Pt(2)


def add_table(
    slide,
    x: float,
    y: float,
    w: float,
    h: float,
    headers: list[str],
    rows: list[list[str]],
    col_widths: list[float] | None = None,
    font_pt: float = 10.8,
) -> None:
    shape = slide.shapes.add_table(len(rows) + 1, len(headers), Inches(x), Inches(y), Inches(w), Inches(h))
    tbl = shape.table
    if col_widths:
        for i, cw in enumerate(col_widths):
            tbl.columns[i].width = Inches(cw)

    for c, hdr in enumerate(headers):
        cell = tbl.cell(0, c)
        cell.fill.solid()
        cell.fill.fore_color.rgb = C_PRIMARY
        cell.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = cell.text_frame.paragraphs[0]
        p.text = hdr
        p.font.size = Pt(font_pt)
        p.font.bold = True
        p.font.color.rgb = C_WHITE

    for r_idx, row in enumerate(rows, start=1):
        bg = C_WHITE if r_idx % 2 == 1 else C_ROW_ALT
        for c, val in enumerate(row):
            cell = tbl.cell(r_idx, c)
            cell.fill.solid()
            cell.fill.fore_color.rgb = bg
            cell.vertical_anchor = MSO_ANCHOR.MIDDLE
            p = cell.text_frame.paragraphs[0]
            p.text = val
            p.font.size = Pt(font_pt - 0.3)
            p.font.color.rgb = C_TEXT
            if c == 0:
                p.font.bold = True


def add_guide_strip(slide, text: str, y: float = 6.52, h: float = 0.54) -> None:
    """Franja ejecutiva discreta al pie para guiar la exposición de forma natural."""
    bar = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.45), Inches(y), Inches(12.43), Inches(h))
    bar.fill.solid()
    bar.fill.fore_color.rgb = C_ROW_ALT
    bar.line.color.rgb = C_BORDER
    bar.line.width = Pt(0.85)

    accent = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.45), Inches(y + 0.06), Inches(0.06), Inches(h - 0.12))
    accent.fill.solid()
    accent.fill.fore_color.rgb = C_PRIMARY
    accent.line.fill.background()

    tb = slide.shapes.add_textbox(Inches(0.60), Inches(y + 0.04), Inches(12.16), Inches(h - 0.08))
    tf = tb.text_frame
    tf.word_wrap = True
    tf.vertical_anchor = MSO_ANCHOR.MIDDLE
    p = tf.paragraphs[0]
    p.text = text
    p.font.size = Pt(8.6)
    p.font.color.rgb = C_MUTED


def add_framed_picture(
    slide,
    img_path: Path,
    x: float,
    y: float,
    w: float,
    h: float,
    caption: str = "",
    accent: RGBColor = C_PRIMARY,
) -> None:
    """Inserta una imagen dentro de una tarjeta blanca con borde suave y pie opcional."""
    frame = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(y), Inches(w), Inches(h))
    frame.fill.solid()
    frame.fill.fore_color.rgb = C_WHITE
    frame.line.color.rgb = C_BORDER
    frame.line.width = Pt(1.1)

    pad = 0.08
    cap_h = 0.34 if caption else 0.0
    avail_w = w - 2 * pad
    avail_h = h - 2 * pad - cap_h

    pic = slide.shapes.add_picture(str(img_path), Inches(x + pad), Inches(y + pad), width=Inches(avail_w))
    if pic.height > Inches(avail_h):
        scale = Inches(avail_h) / pic.height
        pic.height = int(pic.height * scale)
        pic.width = int(pic.width * scale)
    pic.left = int(Inches(x) + (Inches(w) - pic.width) / 2)
    pic.top = int(Inches(y + pad) + (Inches(avail_h) - pic.height) / 2)

    if caption:
        cap_bar = slide.shapes.add_shape(
            MSO_SHAPE.RECTANGLE,
            Inches(x + 0.06),
            Inches(y + h - cap_h - 0.02),
            Inches(w - 0.12),
            Inches(cap_h),
        )
        cap_bar.fill.solid()
        cap_bar.fill.fore_color.rgb = C_ROW_ALT
        cap_bar.line.fill.background()
        cap_bar.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        cp = cap_bar.text_frame.paragraphs[0]
        cp.alignment = PP_ALIGN.CENTER
        cp.text = caption
        cp.font.size = Pt(9.2)
        cp.font.bold = True
        cp.font.color.rgb = accent


def build_pptx() -> None:
    report = json.loads(ETL_REPORT_PATH.read_text(encoding="utf-8"))
    with ANOMALIES_CSV_PATH.open("r", encoding="utf-8-sig") as fh:
        anomalies_rows = list(csv.DictReader(fh))

    tot = report["totales"]
    alerts_code = report["alertas_resumen"]["por_codigo"]
    fecha_ini = report["rango_fechas"]["fecha_inicio"]
    fecha_fin = report["rango_fechas"]["fecha_fin"]

    repo = SQLiteLocalRepository(PROJECT_ROOT / "backend" / "local_dev.db")
    ranking = compute_critical_days_ranking(
        repo.list_telemetry(tipo_estacion="represa", limit=5000),
        repo.list_stations(tipo_estacion="represa"),
    ).ranking

    tmp_dir = Path(tempfile.mkdtemp(prefix="ppt_autodema_"))
    img_fill = tmp_dir / "fill.png"
    img_crit = tmp_dir / "crit.png"
    img_sim = tmp_dir / "sim.png"
    img_locust = tmp_dir / "locust.png"

    make_fill_chart(img_fill)
    make_critical_days_chart(ranking, img_crit)
    make_autonomy_chart(repo, img_sim)
    make_locust_chart(img_locust)

    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    # =========================================================================
    # SLIDE 1 — PORTADA (Hero equilibrado sin huecos)
    # =========================================================================
    s1 = prs.slides.add_slide(blank)
    set_light_bg(s1)
    add_transition(s1, "fade")

    top = s1.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.16))
    top.fill.solid()
    top.fill.fore_color.rgb = C_PRIMARY
    top.line.fill.background()

    # Hero card izquierda
    hero = s1.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.45), Inches(0.42), Inches(7.55), Inches(3.95))
    hero.fill.solid()
    hero.fill.fore_color.rgb = C_WHITE
    hero.line.color.rgb = C_BORDER
    hero.line.width = Pt(1.1)

    hero_stripe = s1.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.45), Inches(0.52), Inches(0.10), Inches(3.75))
    hero_stripe.fill.solid()
    hero_stripe.fill.fore_color.rgb = C_PRIMARY
    hero_stripe.line.fill.background()

    tag = s1.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.75), Inches(0.66), Inches(4.2), Inches(0.34))
    tag.fill.solid()
    tag.fill.fore_color.rgb = C_PRIMARY_SOFT
    tag.line.fill.background()
    tag.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    tp = tag.text_frame.paragraphs[0]
    tp.text = "SERVICIOS CLOUD · PROYECTO FINAL"
    tp.font.size = Pt(10.2)
    tp.font.bold = True
    tp.font.color.rgb = C_PRIMARY

    tb = s1.shapes.add_textbox(Inches(0.75), Inches(1.12), Inches(7.05), Inches(2.40))
    tf = tb.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.text = "Plataforma IoT Serverless de Monitoreo Hídrico — Arequipa 2026"
    p.font.size = Pt(31)
    p.font.bold = True
    p.font.color.rgb = C_TEXT

    p2 = tf.add_paragraph()
    p2.text = "Sistemas Chili y Colca | Backend FastAPI + Cloud Firestore + Dashboard en Modo Claro"
    p2.font.size = Pt(14.2)
    p2.font.bold = True
    p2.font.color.rgb = C_PRIMARY
    p2.space_before = Pt(10)

    # Badges stack dentro del hero
    badges = ["Docker + Render / Cloud Run", "Cloud Firestore + SQLite", "React + Vercel", "Locust + Pytest"]
    for idx, btxt in enumerate(badges):
        bx = 0.75 + idx * 1.76
        bp = s1.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(bx), Inches(3.78), Inches(1.68), Inches(0.36))
        bp.fill.solid()
        bp.fill.fore_color.rgb = C_ROW_ALT
        bp.line.color.rgb = C_BORDER
        bp.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        p = bp.text_frame.paragraphs[0]
        p.alignment = PP_ALIGN.CENTER
        p.text = btxt
        p.font.size = Pt(8.2)
        p.font.bold = True
        p.font.color.rgb = C_MUTED

    cover_img = IMG_PORTADA if IMG_PORTADA.exists() else REF_MAP_PATH
    if cover_img.exists():
        add_framed_picture(
            s1, cover_img, 8.20, 0.42, 4.68, 3.95,
            caption="Telemetría IoT Altoandina · Sistemas Chili y Colca (Arequipa)",
            accent=C_PRIMARY,
        )

    # 4 KPIs grandes abajo
    add_kpi(s1, 0.45, 4.50, 2.95, 1.48, "Reportes AUTODEMA", f"{report['archivos_procesados_total']} Excel", f"{fecha_ini} a {fecha_fin}", C_PRIMARY, C_WHITE)
    add_kpi(s1, 3.61, 4.50, 2.95, 1.48, "Lecturas Limpias", f"{tot['filas_limpias_totales']:,}", f"{tot['represas_count']} represas · {tot['bocatomas_count']} bocatomas", C_GREEN, C_GREEN_SOFT)
    add_kpi(s1, 6.77, 4.50, 2.95, 1.48, "Anomalías Reales", f"{len(anomalies_rows)}", "Detectadas sin alterar fuente", C_RED, C_RED_SOFT)
    add_kpi(s1, 9.93, 4.50, 2.95, 1.48, "Alertas 2026", f"{tot['filas_en_alerta']}", f"{tot['porcentaje_alertas']}% ({alerts_code['VOLUMEN_CRITICO_BAJO']} críticas)", C_AMBER, C_AMBER_SOFT)

    add_guide_strip(
        s1,
        "Plataforma IoT en la nube para monitorear el agua de Arequipa (Chili y Colca) con datos reales de todo 2026: "
        "reportes oficiales de AUTODEMA y base científica de Alvarez Cabana (2026), desplegada con FastAPI, Cloud Firestore y React en modo claro.",
        y=6.12, h=0.56,
    )

    foot_bar = s1.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.45), Inches(6.80), Inches(12.43), Inches(0.40))
    foot_bar.fill.solid()
    foot_bar.fill.fore_color.rgb = C_WHITE
    foot_bar.line.color.rgb = C_BORDER_SOFT
    fp = foot_bar.text_frame.paragraphs[0]
    fp.alignment = PP_ALIGN.CENTER
    fp.text = "Curso de Servicios Cloud  |  Fuente operativa: SIMHEI – AUTODEMA (2026)  |  Base científica: Alvarez Cabana et al. (Environments, MDPI, 2026)"
    fp.font.size = Pt(10.2)
    fp.font.color.rgb = C_MUTED
    set_notes(
        s1,
        "[30 seg]\n"
        "Buenas tardes ingeniero. Presentamos nuestra plataforma IoT en la nube para monitorear el agua de Arequipa "
        "en los sistemas Chili y Colca con datos reales de todo el 2026. Usamos los reportes oficiales de AUTODEMA "
        "y la base científica de Alvarez Cabana (2026), desplegando un sistema completo con FastAPI, Cloud Firestore y React en modo claro."
    )

    # =========================================================================
    # SLIDE 2 — EL PROBLEMA HÍDRICO Y SUSTENTO CIENTÍFICO
    # =========================================================================
    s2 = prs.slides.add_slide(blank)
    add_slide_chrome(s2, "Contexto y Sustento Científico", "El Problema Hídrico en Arequipa y Base Científica (2026)", 2)

    add_card(
        s2, 0.45, 1.28, 5.95, 2.45,
        "¿Por qué monitorear Chili y Colca?",
        [
            "• Abastecen agua potable, agricultura y energía a Arequipa (8 represas + 3 bocatomas).",
            "• Represa El Pañe opera a 4,580 m s. n. m. en condiciones altoandinas extremas.",
            "• Al 03/12/2026 el sistema acumula 276.8 / 654.5 Hm³ (42.29% global).",
        ],
        C_PRIMARY, C_WHITE, title_pt=13.0, body_pt=11.2,
    )
    add_card(
        s2, 0.45, 3.88, 5.95, 2.50,
        "Sustento Científico Directo (MDPI, 2026)",
        [
            "• Alvarez Cabana et al. (jul. 2026, Environments, 13(7), 398): define vulnerabilidad hídrica y días críticos en El Pañe citando a AUTODEMA.",
            "• Artículo complementario El Pañe (nov. 2026, Environments, 13(12), 665): evidencia difícil acceso a 4,580 m s. n. m. y urgencia de telemetría continua.",
        ],
        C_GREEN, C_GREEN_SOFT, title_pt=13.0, body_pt=11.0,
    )
    add_framed_picture(s2, img_fill, 6.62, 1.28, 6.26, 3.85)
    add_card(
        s2, 6.62, 5.26, 6.26, 1.12,
        "Contraste Real 2026 en Chili",
        ["Mientras Pillones supera el 95% durante 210 días (rebose), Dique los Españoles cae bajo el 25% durante 135 días (crítico)."],
        C_AMBER, C_AMBER_SOFT, title_pt=11.5, body_pt=10.4,
    )
    add_guide_strip(
        s2,
        "Arequipa depende de 8 represas y 3 bocatomas; a 4,580 m s. n. m. (El Pañe), heladas y nubes dificultan medir en campo y tapan satélites. "
        "Con Excel estáticos sin alertas ni proyecciones, el riesgo de escasez se nota cuando ya es tarde.",
    )
    set_notes(
        s2,
        "[1 min]\n"
        "Arequipa depende de 8 represas y 3 bocatomas. El problema, como confirman dos estudios científicos de 2026 "
        "sobre la Represa El Pañe, es que está a 4,580 metros de altura: las heladas y las nubes dificultan medir en campo "
        "y tapan las imágenes satelitales. Hoy solo se publican archivos Excel estáticos, sin alertas ni proyecciones, "
        "por lo que el riesgo de escasez se nota cuando ya es tarde."
    )

    # =========================================================================
    # SLIDE 3 — POR QUÉ NUESTRO SISTEMA Y NO SOLO AUTODEMA
    # =========================================================================
    s3 = prs.slides.add_slide(blank)
    add_slide_chrome(s3, "Argumento Clave de Ingeniería", "¿Por qué elegir nuestro sistema y NO solo el portal de AUTODEMA?", 3)

    add_table(
        s3, 0.45, 1.28, 8.38, 4.18,
        ["Criterio", "Portal SIMHEI – AUTODEMA", "Nuestra Plataforma IoT Cloud"],
        [
            ["Formato", "24 Excel mensuales estáticos descargables a mano.", "API REST en vivo + Dashboard interactivo + exportación CSV filtrada."],
            ["Calidad de datos", "Publica errores de digitación sin filtrar (23 errores reales en 2026).", "Auditoría automática (ETL + bloqueo HTTP 422 en vivo con Pydantic v2)."],
            ["Alertas", "Solo consulta pasiva en tablas.", "Motor de alertas tempranas (< 25% crítico, >= 95% rebose, >= 15 mm lluvia)."],
            ["Análisis", "Sin proyección ni evaluación de riesgo.", "Ranking de días críticos y Simulador 'Qué pasa si' a 180 días."],
            ["Ingeniería Cloud", "Sin métricas de rendimiento ni resiliencia.", "Observabilidad en vivo (latencia p95, disponibilidad %) y pruebas Locust."],
        ],
        col_widths=[1.60, 3.25, 3.53],
        font_pt=10.2,
    )
    if IMG_VALOR.exists():
        add_framed_picture(
            s3, IMG_VALOR, 9.03, 1.28, 3.85, 4.18,
            caption="De Excel estático a plataforma cloud viva",
            accent=C_PRIMARY,
        )
    add_card(
        s3, 0.45, 5.58, 12.43, 0.82,
        "Conclusión clave para Ingeniería de Sistemas",
        ["No es 'solo ver gráficos': transformamos archivos estáticos con errores en un servicio cloud auditable, escalable y orientado a decisiones."],
        C_PRIMARY, C_PRIMARY_SOFT, title_pt=11.5, body_pt=10.8,
    )
    add_guide_strip(
        s3,
        "No reemplazamos a AUTODEMA, potenciamos su fuente oficial: frente a 24 Excel estáticos con 23 errores sin filtrar, "
        "convertimos los mismos datos en una API viva que bloquea datos imposibles, genera alertas tempranas y simula sequías a 180 días.",
    )
    set_notes(
        s3,
        "[1 min 15 seg]\n"
        "Aquí está el argumento principal de por qué elegir nuestro sistema y no quedarnos solo con el portal de AUTODEMA: "
        "nosotros no reemplazamos su fuente oficial, la potenciamos. AUTODEMA entrega 24 archivos Excel estáticos que incluso "
        "contienen 23 errores reales sin filtrar. Nuestra plataforma convierte esos mismos datos en una API viva, bloquea datos "
        "imposibles automáticamente, genera alertas tempranas y permite simular sequías a 180 días."
    )

    # =========================================================================
    # SLIDE 4 — ARQUITECTURA CLOUD (FORMAS VECTORIALES NATIVAS + ICONOS)
    # =========================================================================
    s4 = prs.slides.add_slide(blank)
    add_slide_chrome(
        s4,
        "Arquitectura Serverless",
        "Arquitectura Cloud en 5 Capas",
        4,
        "Sustento científico: Abbasi et al. (2026) · Yang & Abraham (2024) · Torad et al. (2026) · Díaz-Gómez et al. (2026)",
    )

    layers = [
        ("1. IoT / INGESTA", ["esp32", "python"], C_PRIMARY, C_PRIMARY_SOFT,
         "• ESP32 + Wokwi\n  (CHILI-EL-PANE)\n• Simulador CLI\n• HTTPS POST\n• Header X-API-KEY"),
        ("2. SERVERLESS API", ["fastapi", "docker"], C_PRIMARY, C_WHITE,
         "• FastAPI en Docker\n• Render / Cloud Run\n• Pydantic HTTP 422\n• Alertas + Simulador\n• Middleware SRE"),
        ("3. DATOS NoSQL", ["firebase", "sqlite"], C_AMBER, C_AMBER_SOFT,
         "• Cloud Firestore:\n  telemetry\n  stations (merge)\n  anomalies\n• Dual local SQLite"),
        ("4. VISUALIZACIÓN", ["react", "vite", "vercel"], C_GREEN, C_GREEN_SOFT,
         "• React + Vite +\n  Recharts (Vercel)\n• 100% Modo Claro\n• 5 Pestañas\n• Exportación CSV"),
        ("5. CALIDAD Y CARGA", ["python", "pytest", "locust"], C_SECONDARY, C_WHITE,
         "• ETL Python 2026\n• Auditoría 23 anom.\n• 17 tests pytest\n• Locust headless\n  (5, 50 y 200 nodos)"),
    ]

    start_x = 0.45
    box_w = 2.26
    gap = 0.28
    for idx, (hdr_txt, logo_keys, col, bg, body) in enumerate(layers):
        x = start_x + idx * (box_w + gap)
        card = s4.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x), Inches(1.34), Inches(box_w), Inches(4.06))
        card.fill.solid()
        card.fill.fore_color.rgb = bg
        card.line.color.rgb = col
        card.line.width = Pt(1.8)

        hdr = s4.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(x), Inches(1.34), Inches(box_w), Inches(0.52))
        hdr.fill.solid()
        hdr.fill.fore_color.rgb = col
        hdr.line.fill.background()
        hdr.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
        hp = hdr.text_frame.paragraphs[0]
        hp.alignment = PP_ALIGN.CENTER
        hp.text = hdr_txt
        hp.font.size = Pt(10.0)
        hp.font.bold = True
        hp.font.color.rgb = C_WHITE

        # Bandeja blanca limpia con los logos oficiales de cada herramienta
        tray = s4.shapes.add_shape(
            MSO_SHAPE.ROUNDED_RECTANGLE, Inches(x + 0.12), Inches(1.96), Inches(box_w - 0.24), Inches(0.72)
        )
        tray.fill.solid()
        tray.fill.fore_color.rgb = C_WHITE
        tray.line.color.rgb = C_BORDER_SOFT
        tray.line.width = Pt(0.9)

        valid_logos = [LOGOS_DIR / f"{k}.png" for k in logo_keys if (LOGOS_DIR / f"{k}.png").exists()]
        if valid_logos:
            n_logos = len(valid_logos)
            max_h = 0.48 if n_logos <= 2 else 0.42
            slot_w = (box_w - 0.36) / n_logos
            for li, lpath in enumerate(valid_logos):
                pic = s4.shapes.add_picture(str(lpath), Inches(0), Inches(0), height=Inches(max_h))
                max_w_in = slot_w - 0.08
                if pic.width > Inches(max_w_in):
                    scale = Inches(max_w_in) / pic.width
                    pic.width = int(pic.width * scale)
                    pic.height = int(pic.height * scale)
                slot_left = x + 0.18 + li * slot_w
                pic.left = int(Inches(slot_left) + (Inches(slot_w) - pic.width) / 2)
                pic.top = int(Inches(1.96) + (Inches(0.72) - pic.height) / 2)

        bt = s4.shapes.add_textbox(Inches(x + 0.14), Inches(2.76), Inches(box_w - 0.28), Inches(2.55))
        btf = bt.text_frame
        btf.word_wrap = True
        for i, line in enumerate(body.split("\n")):
            lp = btf.paragraphs[0] if i == 0 else btf.add_paragraph()
            lp.text = line
            lp.font.size = Pt(10.5)
            lp.font.color.rgb = C_TEXT
            lp.space_before = Pt(3)

        if idx < 4:
            arr = s4.shapes.add_shape(
                MSO_SHAPE.RIGHT_ARROW, Inches(x + box_w + 0.04), Inches(3.22), Inches(0.20), Inches(0.34)
            )
            arr.fill.solid()
            arr.fill.fore_color.rgb = C_PRIMARY
            arr.line.fill.background()

    add_card(
        s4, 0.45, 5.54, 12.43, 0.86,
        "Diseño Cloud-Native sin Vendor Lock-in",
        ["Patrón Repository dual (STORAGE_MODE=local|firestore) + contenedor ligero python:3.11-slim ($PORT) + caché TTL 60 s para proteger la capa gratuita."],
        C_PRIMARY, C_WHITE, title_pt=11.6, body_pt=10.6,
    )
    add_guide_strip(
        s4,
        "Flujo serverless en 5 pasos a costo $0: (1) ESP32 envía con X-API-KEY → (2) FastAPI en Docker (Render) valida → "
        "(3) Cloud Firestore almacena → (4) React en Vercel visualiza → (5) ETL Python + pruebas de carga Locust respaldan.",
    )
    set_notes(
        s4,
        "[1 min]\n"
        "Nuestra arquitectura serverless funciona en 5 pasos sencillos y a costo cero: primero, un sensor simulado ESP32 "
        "envía datos con clave de seguridad X-API-KEY; segundo, nuestro backend FastAPI en Docker (Render) los valida; "
        "tercero, se guardan en Cloud Firestore; cuarto, se visualizan en el dashboard de React en Vercel; "
        "y quinto, todo está respaldado por limpieza ETL y pruebas de carga con Locust."
    )

    # =========================================================================
    # SLIDE 5 — PIPELINE ETL 2026 (2 COLUMNAS SIN HUECOS LATERALES)
    # =========================================================================
    s5 = prs.slides.add_slide(blank)
    add_slide_chrome(s5, "Ingeniería de Datos", "¿Cómo obtuvimos y limpiamos los datos? (Pipeline ETL 2026)", 5)

    steps = [
        ("1. EXTRACCIÓN", "24 archivos .xlsx de SIMHEI–AUTODEMA (12 Chili + 12 Colca)\nRango: 2026-01-01 al 2026-12-03 (337 días únicos)", C_PRIMARY, C_PRIMARY_SOFT),
        ("2. NORMALIZACIÓN", "Hoja 'Reporte', ffill() en encabezados, exclusión de 'Total Sist.',\ncorrección 'Caudal ?Recibido' (Tuti) y suma de descargas (Aguada Blanca)", C_SECONDARY, C_WHITE),
        ("3. UNIFICACIÓN", "Formato largo con 11 estaciones (CHILI-EL-PANE, COLCA-CONDOROMA...)\nElimina filas Promedio/Totales y duplicados (fecha, station_id)", C_AMBER, C_AMBER_SOFT),
        ("4. SALIDA AUDITABLE", f"{tot['filas_crudas_estacion']:,} crudas → {tot['filas_limpias_totales']:,} limpias ({tot['filas_represas']:,} represas + {tot['filas_bocatomas']:,} bocatomas)\n+ {tot['filas_vacias_descartadas']} vacías + {tot['anomalias_fisicas_detectadas']} anomalías separadas", C_GREEN, C_GREEN_SOFT),
    ]

    for i, (st_title, st_desc, col, bg) in enumerate(steps):
        y = 1.28 + i * 1.30
        add_card(s5, 0.45, y, 7.05, 1.18, st_title, st_desc.split("\n"), col, bg, title_pt=11.2, body_pt=10.0)

    # Columna derecha: ilustracion ETL + tabla por sistema + salidas auditables
    if IMG_ETL.exists():
        add_framed_picture(
            s5, IMG_ETL, 7.72, 1.28, 5.16, 2.16,
            caption=f"Pipeline ETL 2026: {tot['filas_crudas_estacion']:,} crudas → {tot['filas_limpias_totales']:,} limpias + {tot['anomalias_fisicas_detectadas']} anomalías",
            accent=C_PRIMARY,
        )

    add_table(
        s5, 7.72, 3.56, 5.16, 1.52,
        ["Sistema", "Excel", "Est.", "Limpias", "Anom."],
        [
            ["Chili", "12", "7", "2,337", "22"],
            ["Colca", "12", "4", "1,344", "1"],
            ["Total", "24", "11", "3,681", "23"],
        ],
        col_widths=[1.25, 0.80, 0.74, 1.30, 1.07],
        font_pt=10.0,
    )

    add_card(
        s5, 7.72, 5.20, 5.16, 1.18,
        "4 Salidas Auditables (data/processed/)",
        [
            "• autodema_2026_all_stations.csv (3,681) · represas.csv (2,673)",
            "• anomalies_2026.csv (23) · etl_report.json (99.3% integridad)",
        ],
        C_PRIMARY, C_WHITE, title_pt=10.8, body_pt=9.6,
    )
    add_guide_strip(
        s5,
        "Descargamos los 24 Excel oficiales de AUTODEMA (ene–dic 2026, 337 días) con celdas combinadas, subtotales y encabezados rotos; "
        "nuestro ETL en Python ordenó todo automáticamente: de 3,707 filas crudas → 3,681 limpias para las 11 estaciones.",
    )
    set_notes(
        s5,
        "[1 min]\n"
        "¿Cómo sacamos los datos? Descargamos los 24 archivos Excel oficiales de AUTODEMA de enero a diciembre de 2026 (337 días). "
        "Como venían con celdas combinadas, subtotales y errores de texto en los encabezados, creamos un script ETL en Python "
        "que los ordena automáticamente. De 3,707 filas crudas obtuvimos 3,681 filas limpias listas para enviarse a las 11 estaciones."
    )

    # =========================================================================
    # SLIDE 6 — DOBLE BARRERA DE DETECCIÓN DE ANOMALÍAS
    # =========================================================================
    s6 = prs.slides.add_slide(blank)
    add_slide_chrome(
        s6,
        "Calidad de Datos",
        "Método de Detección de Anomalías: Doble Barrera de Validación",
        6,
        "Sustento científico: Abraham & Santhosh (abril 2026, Zenodo) — detección de anomalías IoT en la nube de Firebase",
    )

    add_card(
        s6, 0.45, 1.28, 4.35, 2.24,
        "Barrera 1 — Auditoría ETL (Históricos)",
        [
            "• Desviación > 500 m en nivel_embalse_msnm vs. mediana histórica de cada represa.",
            "• Regla física: volumen_util_hm3 > 120% de capacidad máxima o valores negativos.",
            "• Separa sin inventar ni sobrescribir (anomalies_2026.csv).",
        ],
        C_AMBER, C_AMBER_SOFT, title_pt=11.5, body_pt=9.8,
    )
    add_card(
        s6, 4.98, 1.28, 4.35, 2.24,
        "Barrera 2 — Validación en Vivo (HTTP 422)",
        [
            "• FastAPI + Pydantic v2 rechaza al instante niveles fuera de [2000, 6000] m.s.n.m. o > 120%.",
            "• Registra automáticamente el intento en la colección anomalies.",
            "• Demostrable en vivo: esp32_simulator.py --inject-anomaly.",
        ],
        C_RED, C_RED_SOFT, title_pt=11.5, body_pt=9.8,
    )
    if IMG_AUDITORIA.exists():
        add_framed_picture(
            s6, IMG_AUDITORIA, 9.51, 1.28, 3.37, 2.24,
            caption="Escudo físico y estadístico HTTP 422",
            accent=C_RED,
        )

    add_table(
        s6, 0.45, 3.66, 12.43, 2.72,
        ["Evidencia Real en AUTODEMA (23 errores)", "Estación", "Valor Crudo Detectado", "Referencia Real"],
        [
            ["19 días en agosto (chili_2026_08.xlsx)", "Dique los Españoles", "1,645 a 95,386 Hm³", "Capacidad máx. 9.09 Hm³"],
            ["Error de tipeo de nivel (08-07 y 11-05)", "Dique los Españoles", "446.96 y 441.42 m.s.n.m.", "Mediana 4,417.8 m.s.n.m."],
            ["Error de tipeo de nivel (09-29 y 10-17)", "Bamputañe / Chalhuanca", "492.77 y 435.63 m.s.n.m.", "Mediana > 4,300 m.s.n.m."],
            ["Decimal desplazado 10× (colca_2026_06)", "Represa Condoroma", "41,485.54 m.s.n.m.", "Mediana 4,142.7 m.s.n.m."],
        ],
        col_widths=[3.85, 2.65, 3.05, 2.88],
        font_pt=10.5,
    )
    add_guide_strip(
        s6,
        "Doble barrera sin alterar originales: ETL separa desviaciones > 500 m o > 120% de capacidad y Pydantic bloquea en vivo con HTTP 422. "
        "Así hallamos 23 errores reales: Dique los Españoles (95,386 Hm³ vs. 9.09 máx.) y Condoroma (41,485 m.s.n.m.).",
    )
    set_notes(
        s6,
        "[1 min 15 seg]\n"
        "¿Cómo sabe el programa que un dato es erróneo? Aplicamos una doble barrera sin inventar ni modificar los datos originales. "
        "En el ETL comparamos cada altura contra la mediana histórica de su represa: si se desvía más de 500 metros o el volumen "
        "supera el 120% de su capacidad, se separa como anomalía. Y en vivo, Pydantic bloquea al instante cualquier dato fuera de rango "
        "con error HTTP 422 y lo registra en Firestore. Así descubrimos 23 errores reales de AUTODEMA, como Dique los Españoles "
        "reportando 95,386 Hm³ cuando su capacidad máxima es solo 9.09 Hm³, o Condoroma a 41,485 metros de altura."
    )

    # =========================================================================
    # SLIDE 7 — ALERTAS TEMPRANAS Y CRITICAL-STORAGE DAYS
    # =========================================================================
    s7 = prs.slides.add_slide(blank)
    add_slide_chrome(
        s7,
        "Analítica de Riesgo Hídrico",
        "Alertas Tempranas y Días de Almacenamiento Crítico (2026)",
        7,
        "Sustento científico: Alvarez Cabana et al. (2026) · Torad et al. (2026)",
    )

    add_kpi(s7, 0.45, 1.28, 3.98, 1.20, "Alertas Críticas (< 25%)", f"{alerts_code['VOLUMEN_CRITICO_BAJO']}", "VOLUMEN_CRITICO_BAJO", C_RED, C_RED_SOFT)
    add_kpi(s7, 4.68, 1.28, 3.98, 1.20, "Riesgo Rebose (>= 95%)", f"{alerts_code['NIVEL_MAXIMO_REBOSE']}", "NIVEL_MAXIMO_REBOSE", C_AMBER, C_AMBER_SOFT)
    add_kpi(s7, 8.90, 1.28, 3.98, 1.20, "Lluvia Intensa (>= 15 mm)", f"{alerts_code['PRECIPITACION_INTENSA']}", "PRECIPITACION_INTENSA", C_PRIMARY, C_PRIMARY_SOFT)

    add_framed_picture(s7, img_crit, 0.45, 2.62, 6.75, 3.78)

    add_card(
        s7, 7.42, 2.62, 5.46, 3.78,
        "GET /api/v1/analytics/critical-days",
        [
            f"• Total 2026: {tot['filas_en_alerta']} lecturas en alerta ({tot['porcentaje_alertas']}%).",
            "• #1 Dique los Españoles: 135 días críticos (42.6% del año).",
            "• #2 Bamputañe: cierra diciembre en 0.75% de volumen útil.",
            "• #3 Chalhuanca: mínimo anual de 0.40% (41 días críticos).",
            "• #8 Pillones: 210 días en riesgo de rebose (>= 95%).",
        ],
        C_PRIMARY, C_WHITE, title_pt=13.0, body_pt=11.2,
    )
    add_guide_strip(
        s7,
        "Sobre datos limpios de 2026, el motor detectó 538 días en alerta (14.62% del año): 209 críticas (< 25%), 267 rebose y 74 lluvias intensas. "
        "Pillones concentra el riesgo de rebose, mientras Dique los Españoles destaca por vaciado crítico.",
    )
    set_notes(
        s7,
        "[1 min]\n"
        "Sobre los datos limpios de 2026, el motor detectó 538 días con alerta, es decir, el 14.62% del año: "
        "209 alertas críticas por debajo del 25% de llenado, 267 por riesgo de rebose y 74 por lluvias intensas. "
        "En el gráfico vemos que Pillones concentra la mayoría de alertas por rebose, mientras Dique los Españoles "
        "destaca por riesgo de vaciado crítico."
    )

    # =========================================================================
    # SLIDE 8 — SIMULADOR "QUÉ PASA SI" (180 DÍAS)
    # =========================================================================
    s8 = prs.slides.add_slide(blank)
    add_slide_chrome(
        s8,
        "Simulación Determinística",
        "Simulador 'Qué pasa si' de Autonomía Hídrica (180 días)",
        8,
        "Inspirado en escenarios de demanda de Alvarez Cabana et al. (Environments, MDPI, 2026)",
    )

    add_framed_picture(s8, img_sim, 0.45, 1.28, 12.43, 3.36)

    add_card(
        s8, 0.45, 4.78, 6.08, 1.62,
        "Cómo funciona (POST /analytics/simulate-autonomy)",
        [
            "• Usa último volumen útil real 2026 y descarga promedio (Hm³/día = m³/s × 0.0864).",
            "• Simula +0%, +25%, +50%, +100% demanda + modo estiaje sin aportes.",
            "• Calcula días al umbral crítico (25%), agotamiento (0%) y curva de 180 días.",
        ],
        C_PRIMARY, C_WHITE, title_pt=11.8, body_pt=10.2,
    )
    add_card(
        s8, 6.80, 4.78, 6.08, 1.62,
        "Hallazgo Real: El Pañe vs. Condoroma en Estiaje",
        [
            "• El Pañe (37.3 Hm³): de 101.7 días (+0%) cae a 50.8 días (+100%).",
            "• Condoroma (106.4 Hm³): descarga alta (7.61 m³/s) → cae a 31.3 días (+100%).",
            "• Modelo determinístico 100% auditable, sin cajas negras ni datos inventados.",
        ],
        C_AMBER, C_AMBER_SOFT, title_pt=11.8, body_pt=10.2,
    )
    add_guide_strip(
        s8,
        "Inspirado en Alvarez Cabana (2026), el simulador 'Qué pasa si' multiplica el caudal de descarga × 0.0864 (Hm³/día) "
        "para probar +25%, +50% o +100% de demanda en época seca y calcular exactamente cuántos días resiste antes de caer al 25%.",
    )
    set_notes(
        s8,
        "[1 min]\n"
        "Inspirados en los escenarios de demanda de Alvarez Cabana (2026), creamos un simulador 'Qué pasa si'. "
        "Usa una fórmula física directa: multiplica el caudal de descarga por 0.0864 para saber cuántos hectómetros cúbicos "
        "se consumen al día. Así podemos probar aumentos de demanda del 25%, 50% o 100% en época seca y saber exactamente "
        "cuántos días aguanta una represa antes de caer al umbral crítico del 25%."
    )

    # =========================================================================
    # SLIDE 9 — DASHBOARD WEB EN MODO CLARO (5 PESTAÑAS)
    # =========================================================================
    s9 = prs.slides.add_slide(blank)
    add_slide_chrome(
        s9,
        "Interfaz Web · React + Vite + Recharts",
        "Dashboard Web en Modo Claro (5 Pestañas Funcionales)",
        9,
        "Sustento: Díaz-Gómez et al. (2026) — interfaces React < 1,000 ms  |  Herrera Liendo (2026, UCSP Arequipa)",
    )

    # Banner superior completo con URL de Vercel
    url_bar = s9.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.45), Inches(1.26), Inches(12.43), Inches(0.42))
    url_bar.fill.solid()
    url_bar.fill.fore_color.rgb = C_GREEN_SOFT
    url_bar.line.color.rgb = C_GREEN
    url_bar.line.width = Pt(1.2)
    url_bar.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    up = url_bar.text_frame.paragraphs[0]
    up.alignment = PP_ALIGN.CENTER
    up.text = "Desplegado en producción (Vercel):  https://iot-agua-arequipa.vercel.app   |   100% Modo Claro Institucional (#F8FAFC)"
    up.font.size = Pt(11.2)
    up.font.bold = True
    up.font.color.rgb = C_GREEN

    if IMG_DASHBOARD.exists():
        add_framed_picture(
            s9, IMG_DASHBOARD, 0.45, 1.80, 5.20, 4.60,
            caption="Vista Web React + Vite + Recharts · 100% Modo Claro",
            accent=C_PRIMARY,
        )

    tabs_info = [
        ("1. Resumen Ejecutivo", "KPIs globales Chili + Colca, tarjetas tipo semáforo por represa y comparativa de llenado.", C_PRIMARY, C_WHITE),
        ("2. Series Temporales y Alertas", "Filtros por sistema, estación y fecha; umbrales 25% / 95% / 15 mm y botón Exportar CSV.", C_SECONDARY, C_WHITE),
        ("3. Vulnerabilidad y Simulador", "Ranking Critical-Storage Days 2026 + curva interactiva de autonomía a 180 días.", C_AMBER, C_AMBER_SOFT),
        ("4. Calidad de Datos (Auditoría)", "Tabla auditable con las 23 anomalías reales del ETL y rechazos HTTP 422 en vivo.", C_RED, C_RED_SOFT),
        ("5. Observabilidad Cloud", "Estado /health, modo Firestore/Local, latencia promedio, p95, peticiones y disponibilidad %.", C_GREEN, C_GREEN_SOFT),
    ]

    for idx, (t_title, t_desc, col, bg) in enumerate(tabs_info):
        y_tab = 1.80 + idx * 0.93
        add_card(s9, 5.85, y_tab, 7.03, 0.84, t_title, [t_desc], col, bg, title_pt=11.0, body_pt=9.8)

    add_guide_strip(
        s9,
        "Dashboard web en React + Vite desplegado en Vercel (100% modo claro) organizando la operación en 5 pestañas conectadas al backend real: "
        "Resumen, Series + CSV, Simulador 180 días, Auditoría de 23 anomalías y Observabilidad Cloud.",
    )

    set_notes(
        s9,
        "[30 seg — Puente al Dashboard]\n"
        "Toda esta analítica se consume en vivo desde nuestro dashboard web en React y Vite desplegado en Vercel, "
        "diseñado 100% en modo claro institucional con 5 pestañas: Resumen Ejecutivo, Series Temporales con descarga CSV, "
        "Vulnerabilidad y Simulador, Auditoría de Calidad de Datos y Observabilidad Cloud."
    )

    # =========================================================================
    # SLIDE 10 — SEGURIDAD, CUOTAS CLOUD Y PRUEBAS LOCUST
    # =========================================================================
    s10 = prs.slides.add_slide(blank)
    add_slide_chrome(
        s10,
        "Operación Cloud, FinOps y Carga",
        "Seguridad, Control de Cuotas y Pruebas de Carga (Locust)",
        10,
        "Sustento: Abbasi et al. (2026) · Yang & Abraham (2024) · Torad et al. (2026) [latencia cloud 300–800 ms]",
    )

    add_card(
        s10, 0.45, 1.28, 6.08, 2.48,
        "Seguridad y Control de Costos (FinOps)",
        [
            "• Escritura protegida con X-API-KEY (compare_digest) y CORS estricto.",
            "• Secretos aislados en Secret Files de Render (.env y firebase-key.json en .gitignore).",
            "• Cuota gratuita Spark (20K escr./50K lect. día): colección stations, caché TTL 60 s y polling manual.",
        ],
        C_PRIMARY, C_WHITE, title_pt=12.4, body_pt=10.6,
    )
    add_card(
        s10, 0.45, 3.90, 6.08, 2.50,
        "Validación Técnica y Escenarios Locust",
        [
            "• 17/17 pruebas unitarias pytest aprobadas (alertas, 422, simulador, CSV).",
            "• Prueba headless Locust: 100 peticiones, 0.00% fallos, p50 = 24 ms, p95 = 230 ms.",
            "• Escenarios preparados para 5, 50 y 200 nodos concurrentes (< 29% cuota diaria).",
        ],
        C_GREEN, C_GREEN_SOFT, title_pt=12.4, body_pt=10.6,
    )
    add_framed_picture(s10, img_locust, 6.75, 1.28, 6.13, 3.56)
    add_kpi(s10, 6.75, 4.98, 2.95, 1.42, "Pruebas pytest", "17 / 17", "100% aprobadas", C_GREEN, C_GREEN_SOFT)
    add_kpi(s10, 9.93, 4.98, 2.95, 1.42, "Fallos Locust", "0.00%", "p50 24 ms · p95 230 ms", C_PRIMARY, C_PRIMARY_SOFT)

    add_guide_strip(
        s10,
        "En la nube logramos mediana 336 ms y p95 487 ms (< 1 s, dentro del rango 300–800 ms de Torad, 2026); 17/17 tests pytest y Locust con 0% fallos. "
        "Claves aisladas en Secret Files de Render y cuota Firestore optimizada con colección resumen stations.",
    )

    set_notes(
        s10,
        "[1 min]\n"
        "Probamos el sistema en condiciones reales. En la nube obtuvimos una mediana de 336 milisegundos y un p95 de 487 milisegundos: "
        "está por debajo de 1 segundo y dentro del rango real de 300 a 800 ms que reporta la literatura científica (Torad, 2026). "
        "Pasamos las 17 pruebas unitarias y Locust con 0% de fallos. Además, cuidamos la seguridad aislando las claves en Secret Files "
        "de Render y optimizamos la cuota gratuita de Firestore usando una colección resumen de estaciones."
    )

    # =========================================================================
    # SLIDE 11 — TRAZABILIDAD CIENTÍFICA (8 ARTÍCULOS, FULL CANVAS)
    # =========================================================================
    s11 = prs.slides.add_slide(blank)
    add_slide_chrome(s11, "Rigor Académico", "Trazabilidad Científica: ¿Qué artículo sustenta cada parte?", 11)

    add_table(
        s11, 0.45, 1.28, 12.43, 5.12,
        ["Artículo / Autor (Año)", "Aporte clave", "Componente que sustenta"],
        [
            ["Alvarez Cabana et al. (jul. 2026, MDPI)", "Problema hídrico El Pañe y almacenamiento crítico.", "Alertas < 25%, Critical-Storage Days y Simulador."],
            ["Artículo El Pañe RF (nov. 2026, MDPI)", "Difícil acceso a 4,580 m s. n. m. y vacíos de datos.", "Justificación de telemetría IoT continua."],
            ["Abraham & Santhosh (abr. 2026, Zenodo)", "IoT en agua + detección de anomalías en Firebase.", "Validación física 422 y auditoría en Firestore."],
            ["Herrera Liendo (2026, UCSP Arequipa)", "Antecedente local IoT ambiental en Google Cloud.", "Pertinencia regional en Arequipa."],
            ["Abbasi et al. (sep. 2026, MDPI)", "Serverless, cold starts y Denial-of-Wallet.", "Backend, observabilidad y control cuota Spark."],
            ["Yang & Abraham (dic. 2024, MDPI)", "Evaluación de contenedores serverless (Cloud Run).", "Elección de backend contenerizado en Docker."],
            ["Torad et al. (jun. 2026, MDPI)", "API REST autenticada a Firestore (300–800 ms).", "Flujo X-API-KEY y benchmark de pruebas Locust."],
            ["Díaz-Gómez et al. (2026, MDPI)", "Arquitecturas web reactivas sub-segundo (< 1,000 ms).", "Dashboard React + Vite en Modo Claro."],
        ],
        col_widths=[3.65, 4.45, 4.33],
        font_pt=9.9,
    )
    add_guide_strip(
        s11,
        "Cada componente técnico está respaldado por 8 artículos recientes (2024–2026) en tres ejes: "
        "dominio hídrico de El Pañe, monitoreo IoT con auditoría en Firebase y arquitecturas serverless de baja latencia.",
    )
    set_notes(
        s11,
        "[35 seg]\n"
        "Para cerrar, cada parte técnica de este proyecto está respaldada por 8 artículos recientes (2024–2026) en tres ejes: "
        "el dominio hídrico de El Pañe, el monitoreo IoT en Firebase y las arquitecturas serverless de baja latencia."
    )

    # =========================================================================
    # SLIDE 12 — CONCLUSIONES Y DEMOSTRACIÓN EN VIVO
    # =========================================================================
    s12 = prs.slides.add_slide(blank)
    add_slide_chrome(s12, "Cierre y Demostración", "Conclusiones y Demostración en Vivo", 12)

    conclusions = [
        ("1. De Excel estático a plataforma cloud viva",
         "Convertimos 24 archivos de AUTODEMA en una plataforma auditable, con alertas tempranas, ranking de vulnerabilidad y simulador a 180 días.",
         C_PRIMARY, C_WHITE),
        ("2. Auditoría real de 23 errores oficiales",
         "Detectamos y aislamos 23 anomalías de digitación mediante reglas estadísticas y físicas (HTTP 422) sin alterar ni inventar datos.",
         C_RED, C_RED_SOFT),
        ("3. Arquitectura real de costo $0 y medible",
         "Firebase Spark + Render Docker + Vercel con seguridad X-API-KEY, caché FinOps, 17/17 tests pytest y pruebas de carga Locust.",
         C_GREEN, C_GREEN_SOFT),
        ("4. Lista para Demostración en Vivo",
         "Verificación directa en tiempo real del flujo IoT completo: ingesta, bloqueo 422, simulación de autonomía y métricas SRE.",
         C_AMBER, C_AMBER_SOFT),
    ]

    coords = [
        (0.45, 1.30, 3.74, 2.06),
        (4.36, 1.30, 3.74, 2.06),
        (0.45, 3.52, 3.74, 2.06),
        (4.36, 3.52, 3.74, 2.06),
    ]
    for (ct, cb, col, bg), (x, y, w, h) in zip(conclusions, coords):
        add_card(s12, x, y, w, h, ct, [cb], col, bg, title_pt=11.4, body_pt=10.0)

    if IMG_DEMO.exists():
        add_framed_picture(
            s12, IMG_DEMO, 8.30, 1.30, 4.58, 4.28,
            caption="Ecosistema IoT Cloud en Vivo · Costo $0",
            accent=C_PRIMARY,
        )

    # Franja inferior con los 3 accesos de la demo en vivo
    demo_strip = s12.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(0.45), Inches(5.72), Inches(12.43), Inches(0.66))
    demo_strip.fill.solid()
    demo_strip.fill.fore_color.rgb = C_PRIMARY
    demo_strip.line.fill.background()
    demo_strip.text_frame.vertical_anchor = MSO_ANCHOR.MIDDLE
    dp = demo_strip.text_frame.paragraphs[0]
    dp.alignment = PP_ALIGN.CENTER
    dp.text = "DEMO EN VIVO:   Dashboard (Vercel: iot-agua-arequipa.vercel.app)   ·   API Swagger (Render /docs)   ·   Base NoSQL (Cloud Firestore)"
    dp.font.size = Pt(11.6)
    dp.font.bold = True
    dp.font.color.rgb = C_WHITE

    add_guide_strip(
        s12,
        "Con esto concluimos la parte teórica y pasamos a la demostración en vivo: Dashboard en Vercel, documentación interactiva Swagger en Render y colección en Cloud Firestore.",
    )

    set_notes(
        s12,
        "[25 seg]\n"
        "Con esto concluimos la parte teórica y pasamos ahora a la demostración en vivo en Vercel, Swagger y Firestore."
    )

    OUTPUT_PPTX.parent.mkdir(parents=True, exist_ok=True)
    saved_path = OUTPUT_PPTX
    try:
        prs.save(str(saved_path))
    except PermissionError:
        saved_path = OUTPUT_PPTX.with_name(f"{OUTPUT_PPTX.stem}_Mejorada{OUTPUT_PPTX.suffix}")
        prs.save(str(saved_path))
        print(f"AVISO | {OUTPUT_PPTX.name} estaba abierto en PowerPoint; se guardó en {saved_path.name}")
    print(f"OK | Slides: {len(prs.slides)} | Archivo: {saved_path} ({saved_path.stat().st_size:,} bytes)")


if __name__ == "__main__":
    build_pptx()
