"""Phase 3 — AFI-Branded Investor Pre-Dossier PDF Generator (BF11) using ReportLab."""

from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Any, Optional

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import cm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

AFI_DEEP_BLUE = colors.HexColor("#17598B")
AFI_BLUE = colors.HexColor("#0A6FA9")
AFI_GREEN = colors.HexColor("#008D36")
AFI_ICE = colors.HexColor("#E6E8F0")


def generate_predossier_pdf(
    investor_project: str,
    surface_m2: Optional[float] = None,
    governorate: Optional[str] = None,
    zones: Optional[list[dict[str, Any]]] = None,
    notes: Optional[str] = None,
) -> bytes:
    """Generate an AFI-branded pre-dossier PDF bytes buffer (marked as indicative pre-dossier)."""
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
        fontName="Helvetica-Bold",
        fontSize=16,
        textColor=colors.white,
        leading=20,
    )
    h2_style = ParagraphStyle(
        "AfiH2",
        parent=styles["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=12,
        textColor=AFI_DEEP_BLUE,
        spaceBefore=10,
        spaceAfter=6,
    )
    body_style = ParagraphStyle(
        "AfiBody",
        parent=styles["BodyText"],
        fontName="Helvetica",
        fontSize=9.5,
        leading=13.5,
    )
    disclaimer_style = ParagraphStyle(
        "AfiDisclaimer",
        parent=styles["BodyText"],
        fontName="Helvetica-Oblique",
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

    # Project summary
    story.append(Paragraph("1. Synthèse du projet d'investissement", h2_style))
    proj_rows = [
        ["Nature du projet", investor_project or "Projet industriel"],
        ["Gouvernorat / Région ciblée", governorate or "À préciser"],
        ["Superficie souhaitée", f"{int(surface_m2):,} m²".replace(",", " ") if surface_m2 else "À préciser"],
    ]
    proj_tbl = Table(proj_rows, colWidths=[5.5 * cm, 11.9 * cm])
    proj_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), AFI_ICE),
                ("FONTNAME", (0, 0), (0, -1), "Helvetica-Bold"),
                ("FONTSIZE", (0, 0), (-1, -1), 9.5),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(proj_tbl)

    # Recommended zones table
    story.append(Paragraph("2. Zones industrielles & lots recommandés (données officielles AFI)", h2_style))
    zones = zones or []
    if zones:
        z_rows = [["Zone (Code)", "Gouvernorat", "Prix/m²", "Lots libres", "Dév. Régional / Subvention"]]
        for z in zones[:6]:
            prix = f"{z.get('prix_m2_dt')} DT/m²" if z.get("prix_m2_dt") else "Sur demande"
            dr = "Oui (jusqu'à 85 % APII)" if z.get("zone_devReg") == 1 else "Standard"
            z_rows.append(
                [
                    f"{z.get('zone_name_fr', '')} ({z.get('code_zone', '')})",
                    str(z.get("governorate_fr", "")),
                    prix,
                    str(z.get("available_lots_count", 0)),
                    dr,
                ]
            )
        z_tbl = Table(z_rows, colWidths=[4.8 * cm, 2.8 * cm, 2.5 * cm, 2.1 * cm, 5.2 * cm])
        z_tbl.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), AFI_BLUE),
                    ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                    ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                    ("FONTSIZE", (0, 0), (-1, -1), 8.5),
                    ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#CBD5E1")),
                    ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, AFI_ICE]),
                    ("PADDING", (0, 0), (-1, -1), 5),
                ]
            )
        )
        story.append(z_tbl)
    else:
        story.append(Paragraph("Aucune zone sélectionnée pour le moment.", body_style))

    # Incentives & Required documents checklist
    story.append(Paragraph("3. Incitations & Pièces usuelles pour l'acquisition d'un lot AFI", h2_style))
    checklist = [
        "• <b>Subvention Développement Régional :</b> déduction APII pouvant atteindre jusqu'à 85 % du prix du terrain (selon zone et éligibilité officielle du projet).",
        "• <b>Pièces de base :</b> demande d'acquisition de lot, attestation de déclaration d'investissement (APII / APIA / TIA), étude technico-économique sommaire, copie CIN / RNE du représentant légal.",
        "• <b>Contact officiel AFI :</b> 9 et 13 rue Chott Mariem, Montplaisir, 1002 Tunis Belvédère — Tél : +216 71 124 260 — https://www.afi.nat.tn",
    ]
    for item in checklist:
        story.append(Paragraph(item, body_style))
        story.append(Spacer(1, 0.15 * cm))

    if notes:
        story.append(Paragraph("4. Notes complémentaires", h2_style))
        story.append(Paragraph(notes, body_style))

    doc.build(story)
    return buf.getvalue()
