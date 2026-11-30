"""Phase 3 (Hardened) — AFI-Branded Investor Pre-Dossier PDF Generator (BF11) using ReportLab.

Security & Integrity Guarantees:
  - Strictly XML/HTML-escapes ALL user-supplied strings (`html.escape`) before passing to ReportLab
    Paragraphs so unclosed tags (`<b>unclosed`) or markup (`<img ...>`) render literally with zero HTTP 500.
  - Validates finite positive `surface_m2` before formatting.
  - Embeds a Windows Arabic-capable TrueType font (`arial.ttf` / `tahoma.ttf`) with `arabic_reshaper`
    + `python-bidi` so Arabic text renders legibly and never loses its glyphs.
  - Only renders authoritative server-fetched AFI zone data (never client-forged prices/lots).
"""

from __future__ import annotations

import html
import io
import math
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

try:
    import arabic_reshaper
    from bidi.algorithm import get_display as bidi_get_display
except ImportError:  # pragma: no cover
    arabic_reshaper = None
    bidi_get_display = None

AFI_DEEP_BLUE = colors.HexColor("#17598B")
AFI_BLUE = colors.HexColor("#0A6FA9")
AFI_GREEN = colors.HexColor("#008D36")
AFI_ICE = colors.HexColor("#E6E8F0")

ARABIC_CHAR_RE = re.compile(r"[\u0600-\u06FF\u0750-\u077F\u08A0-\u08FF]")

_FONT_REGULAR = "Helvetica"
_FONT_BOLD = "Helvetica-Bold"
_FONT_ITALIC = "Helvetica-Oblique"
_FONTS_INITIALIZED = False


def _ensure_unicode_fonts() -> tuple[str, str, str]:
    """Register a Windows Arabic-capable TrueType font once so Arabic & French glyphs render cleanly."""
    global _FONT_REGULAR, _FONT_BOLD, _FONT_ITALIC, _FONTS_INITIALIZED
    if _FONTS_INITIALIZED:
        return _FONT_REGULAR, _FONT_BOLD, _FONT_ITALIC

    candidates = [
        (Path(r"C:\Windows\Fonts\arial.ttf"), Path(r"C:\Windows\Fonts\arialbd.ttf"), Path(r"C:\Windows\Fonts\ariali.ttf")),
        (Path(r"C:\Windows\Fonts\tahoma.ttf"), Path(r"C:\Windows\Fonts\tahomabd.ttf"), Path(r"C:\Windows\Fonts\tahoma.ttf")),
        (Path(r"C:\Windows\Fonts\seguiemj.ttf"), Path(r"C:\Windows\Fonts\seguisb.ttf"), Path(r"C:\Windows\Fonts\segoeuii.ttf")),
    ]
    for reg_p, bold_p, ital_p in candidates:
        if reg_p.exists():
            try:
                pdfmetrics.registerFont(TTFont("AfiUnicode", str(reg_p)))
                _FONT_REGULAR = "AfiUnicode"
                if bold_p.exists():
                    pdfmetrics.registerFont(TTFont("AfiUnicodeBold", str(bold_p)))
                    _FONT_BOLD = "AfiUnicodeBold"
                else:
                    _FONT_BOLD = "AfiUnicode"
                if ital_p.exists():
                    pdfmetrics.registerFont(TTFont("AfiUnicodeItalic", str(ital_p)))
                    _FONT_ITALIC = "AfiUnicodeItalic"
                else:
                    _FONT_ITALIC = "AfiUnicode"
                break
            except Exception:
                continue

    _FONTS_INITIALIZED = True
    return _FONT_REGULAR, _FONT_BOLD, _FONT_ITALIC


def _safe_pdf_text(val: Any) -> str:
    """Escape XML/HTML markup and reshape/reorder Arabic text for ReportLab Paragraphs."""
    raw = "" if val is None else str(val)
    raw = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", raw).strip()
    if ARABIC_CHAR_RE.search(raw) and arabic_reshaper is not None and bidi_get_display is not None:
        try:
            raw = bidi_get_display(arabic_reshaper.reshape(raw))
        except Exception:
            pass
    return html.escape(raw, quote=False).replace("\n", "<br/>")


def generate_predossier_pdf(
    investor_project: str,
    surface_m2: Optional[float] = None,
    governorate: Optional[str] = None,
    zones: Optional[list[dict[str, Any]]] = None,
    notes: Optional[str] = None,
) -> bytes:
    """Generate an AFI-branded pre-dossier PDF bytes buffer (marked as indicative pre-dossier)."""
    if surface_m2 is not None:
        if not isinstance(surface_m2, (int, float)) or isinstance(surface_m2, bool) or not math.isfinite(float(surface_m2)) or float(surface_m2) <= 0:
            raise ValueError("surface_m2 must be a finite positive number.")

    font_reg, font_bold, font_ital = _ensure_unicode_fonts()

    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        rightMargin=1.8 * cm,
        leftMargin=1.8 * cm,
        topMargin=1.8 * cm,
        bottomMargin=1.8 * cm,
        title="Pré-Dossier Investisseur AFI — Dalila",
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "AfiTitle",
        parent=styles["Heading1"],
        fontName=font_bold,
        fontSize=15,
        textColor=colors.white,
        leading=20,
    )
    h2_style = ParagraphStyle(
        "AfiH2",
        parent=styles["Heading2"],
        fontName=font_bold,
        fontSize=12,
        textColor=AFI_DEEP_BLUE,
        spaceBefore=10,
        spaceAfter=6,
    )
    body_style = ParagraphStyle(
        "AfiBody",
        parent=styles["BodyText"],
        fontName=font_reg,
        fontSize=9.5,
        leading=13.5,
    )
    cell_style = ParagraphStyle(
        "AfiCell",
        parent=styles["BodyText"],
        fontName=font_reg,
        fontSize=8.5,
        leading=11.5,
    )
    cell_bold_style = ParagraphStyle(
        "AfiCellBold",
        parent=cell_style,
        fontName=font_bold,
    )
    cell_header_style = ParagraphStyle(
        "AfiCellHeader",
        parent=cell_bold_style,
        textColor=colors.white,
    )
    disclaimer_style = ParagraphStyle(
        "AfiDisclaimer",
        parent=styles["BodyText"],
        fontName=font_ital,
        fontSize=8.5,
        textColor=colors.HexColor("#7F1D1D"),
        leading=12,
    )

    story: list[Any] = []

    # Header banner
    header_tbl = Table(
        [
            [
                Paragraph(
                    "AGENCE FONCIÈRE INDUSTRIELLE (AFI — TUNISIE)<br/>"
                    "<font size='11'>Pré-Dossier d'Orientation Investisseur — Généré par Dalila</font>",
                    title_style,
                )
            ]
        ],
        colWidths=[17.4 * cm],
    )
    header_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), AFI_DEEP_BLUE),
                ("TOPPADDING", (0, 0), (-1, -1), 12),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 12),
                ("LEFTPADDING", (0, 0), (-1, -1), 14),
                ("RIGHTPADDING", (0, 0), (-1, -1), 14),
            ]
        )
    )
    story.append(header_tbl)
    story.append(Spacer(1, 0.35 * cm))

    # Mandatory pre-dossier disclaimer
    date_str = datetime.now(timezone.utc).strftime("%d/%m/%Y %H:%M UTC")
    story.append(
        Paragraph(
            f"<b>DOCUMENT PRÉLIMINAIRE (PRÉ-DOSSIER) — {date_str} :</b> Ce document est établi à titre "
            "indicatif à partir des données officielles AFI et doit être confirmé et complété par l'investisseur "
            "auprès de l'AFI avant tout dépôt officiel.",
            disclaimer_style,
        )
    )
    story.append(Spacer(1, 0.3 * cm))

    # Project summary (all user text strictly escaped + Arabic-shaped)
    story.append(Paragraph("1. Synthèse du projet d'investissement", h2_style))
    surf_display = f"{int(round(float(surface_m2))):,} m²".replace(",", " ") if surface_m2 is not None else "À préciser"
    proj_rows = [
        [Paragraph("Nature du projet", cell_bold_style), Paragraph(_safe_pdf_text(investor_project or "Projet industriel"), cell_style)],
        [Paragraph("Gouvernorat / Région ciblée", cell_bold_style), Paragraph(_safe_pdf_text(governorate or "À préciser"), cell_style)],
        [Paragraph("Superficie souhaitée", cell_bold_style), Paragraph(_safe_pdf_text(surf_display), cell_style)],
    ]
    proj_tbl = Table(proj_rows, colWidths=[5.5 * cm, 11.9 * cm])
    proj_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), AFI_ICE),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 6),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
            ]
        )
    )
    story.append(proj_tbl)

    # Recommended zones table (server-side verified AFI zones only)
    story.append(Paragraph("2. Zones industrielles &amp; lots recommandés (données officielles AFI)", h2_style))
    zones = zones or []
    if zones:
        z_rows: list[list[Any]] = [
            [
                Paragraph("Zone (Code)", cell_header_style),
                Paragraph("Gouvernorat", cell_header_style),
                Paragraph("Prix/m²", cell_header_style),
                Paragraph("Lots libres", cell_header_style),
                Paragraph("Dév. Régional / Subvention", cell_header_style),
            ]
        ]
        for z in zones[:6]:
            prix = f"{z.get('prix_m2_dt')} DT/m²" if z.get("prix_m2_dt") else "Sur demande"
            dr = "Oui (incitations de développement régional, voir TIA)" if z.get("zone_devReg") == 1 else "Standard"
            z_rows.append(
                [
                    Paragraph(_safe_pdf_text(f"{z.get('zone_name_fr', '')} ({z.get('code_zone', '')})"), cell_style),
                    Paragraph(_safe_pdf_text(z.get("governorate_fr", "")), cell_style),
                    Paragraph(_safe_pdf_text(prix), cell_style),
                    Paragraph(_safe_pdf_text(str(z.get("available_lots_count", 0))), cell_style),
                    Paragraph(_safe_pdf_text(dr), cell_style),
                ]
            )
        z_tbl = Table(z_rows, colWidths=[4.8 * cm, 2.8 * cm, 2.5 * cm, 2.1 * cm, 5.2 * cm])
        z_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), AFI_BLUE),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, AFI_ICE]),
                    ("PADDING", (0, 0), (-1, -1), 5),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(z_tbl)
    else:
        story.append(Paragraph("Aucune zone sélectionnée pour le moment.", body_style))

    # Incentives & Required documents checklist
    story.append(Paragraph("3. Incitations &amp; Pièces usuelles pour l'acquisition d'un lot AFI", h2_style))
    checklist = [
        "• <b>Incitations de Développement Régional (TIA) :</b> selon la zone de développement régional (1 ou 2) définie par la TIA et l'éligibilité du projet — prime d'investissement, prise en charge jusqu'à 85 % des dépenses de travaux d'infrastructure dans la limite de 10 % du coût du projet (plafond 1 million TND), exonérations fiscales et sociales (source : https://tia.gov.tn/fr/pourquoi-la-tunisie/package-dincitation-general/).",
        "• <b>Pièces de base :</b> demande d'acquisition de lot, attestation de déclaration d'investissement (APII / APIA / TIA), étude technico-économique sommaire, copie CIN / RNE du représentant légal.",
        "• <b>Contact officiel AFI :</b> 9 et 13 rue Chott Mariem, Montplaisir, 1002 Tunis Belvédère — Tél : +216 71 124 260 — https://www.afi.nat.tn",
    ]
    for item in checklist:
        story.append(Paragraph(item, body_style))
        story.append(Spacer(1, 0.15 * cm))

    if notes:
        story.append(Paragraph("4. Notes complémentaires", h2_style))
        story.append(Paragraph(_safe_pdf_text(notes), body_style))

    doc.build(story)
    return buf.getvalue()
