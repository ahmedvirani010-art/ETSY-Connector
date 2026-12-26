"""Business-Owner PDF report generator for Etsy research and shop catalog sync."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping


def export_research_pdf(report: Mapping[str, Any], out_path: str | Path) -> Path:
    """Render a clean Phonics Planet PDF brief from a `research_keywords` report."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
    from reportlab.lib.units import inch
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    dest = Path(out_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    navy = colors.HexColor("#1A1943")
    teal = colors.HexColor("#12C8C9")
    gold = colors.HexColor("#F0CA39")
    light_teal = colors.HexColor("#E0F7F7")
    border = colors.HexColor("#CBD5E1")

    doc = SimpleDocTemplate(
        str(dest),
        pagesize=letter,
        leftMargin=0.5 * inch,
        rightMargin=0.5 * inch,
        topMargin=0.45 * inch,
        bottomMargin=0.45 * inch,
        title=f"Phonics Planet Etsy Research — {report.get('query', '')}",
    )
    styles = getSampleStyleSheet()
    h_tag = ParagraphStyle("HTag", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8, textColor=teal)
    h_title = ParagraphStyle("HTitle", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=14, leading=18, textColor=colors.white)
    h_sub = ParagraphStyle("HSub", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, textColor=gold)
    sec_h = ParagraphStyle("SecH", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=10.5, leading=14, textColor=navy)
    body = ParagraphStyle("Body", parent=styles["Normal"], fontName="Helvetica", fontSize=8.5, leading=11.5)
    bold_s = ParagraphStyle("BoldS", parent=styles["Normal"], fontName="Helvetica-Bold", fontSize=8.5, leading=11.5, textColor=navy)

    data = report.get("verifiedApiData") or {}
    story = []

    banner = Table(
        [
            [Paragraph("PHONICS PLANET • VERIFIED ETSY MARKET RESEARCH BRIEF", h_tag)],
            [Paragraph(f"Keyword Query: \"{report.get('query', '')}\"", h_title)],
            [Paragraph(f"Generated {report.get('generatedAtUtc', '')} • Strictly Read-Only Etsy Open API v3", h_sub)],
        ],
        colWidths=[7.5 * inch],
    )
    banner.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), navy),
                ("LEFTPADDING", (0, 0), (-1, -1), 12),
                ("RIGHTPADDING", (0, 0), (-1, -1), 12),
                ("TOPPADDING", (0, 0), (0, 0), 10),
                ("BOTTOMPADDING", (0, -1), (-1, -1), 10),
            ]
        )
    )
    story.append(banner)
    story.append(Spacer(1, 10))

    story.append(Paragraph("1. Verified Etsy Marketplace Snapshot", sec_h))
    story.append(Spacer(1, 4))
    metrics = [
        [
            Paragraph("Competing Active Listings", bold_s),
            Paragraph(f"{data.get('totalResultsEstimate', 0):,}", body),
            Paragraph("Non-Star Median Price (Stage 1)", bold_s),
            Paragraph(f"${data.get('nonStarMedianPriceUsd') or 'N/A'}", body),
        ],
        [
            Paragraph("Overall Median Price (USD)", bold_s),
            Paragraph(f"${data.get('medianPriceUsd') or 'N/A'}", body),
            Paragraph("25th–75th Price Corridor", bold_s),
            Paragraph(f"${data.get('p25PriceUsd') or 'N/A'} – ${data.get('p75PriceUsd') or 'N/A'}", body),
        ],
        [
            Paragraph("Avg Favorites (Top 20)", bold_s),
            Paragraph(f"{data.get('avgFavoritesTop20', 0)}", body),
            Paragraph("Digital Download Share", bold_s),
            Paragraph(f"{data.get('digitalListingSharePct', 0)}%", body),
        ],
    ]
    m_tbl = Table(metrics, colWidths=[1.95 * inch, 1.8 * inch, 1.95 * inch, 1.8 * inch])
    m_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), light_teal),
                ("GRID", (0, 0), (-1, -1), 0.5, border),
                ("PADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(m_tbl)
    story.append(Spacer(1, 10))

    story.append(Paragraph("2. Top Observed Competitor Tags (Checked Against <=20 Character Rule)", sec_h))
    story.append(Spacer(1, 4))
    tag_rows = [[Paragraph("Tag Phrase", bold_s), Paragraph("Count", bold_s), Paragraph("Chars", bold_s), Paragraph("<=20 Char Fit", bold_s)]]
    for item in (data.get("topObservedTags") or [])[:15]:
        tag_rows.append(
            [
                Paragraph(str(item.get("tag", "")), body),
                Paragraph(str(item.get("observedCount", 0)), body),
                Paragraph(str(item.get("charLength", 0)), body),
                Paragraph("Yes" if item.get("fits20CharLimit") else "Too Long", body),
            ]
        )
    t_tbl = Table(tag_rows, colWidths=[3.6 * inch, 1.2 * inch, 1.2 * inch, 1.5 * inch])
    t_tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), light_teal),
                ("GRID", (0, 0), (-1, -1), 0.5, border),
                ("PADDING", (0, 0), (-1, -1), 4.5),
            ]
        )
    )
    story.append(t_tbl)
    story.append(Spacer(1, 8))

    gov = (report.get("evidenceGovernance") or {}).get("searchVolumeDisclaimer") or ""
    story.append(Paragraph(f"<i>Evidence Note: {gov}</i>", body))
    doc.build(story)
    return dest
