"""Concise multi-day oxygen PDF using the daily report styling."""

from __future__ import annotations

from datetime import datetime, tzinfo
from typing import Any

from fpdf.enums import XPos, YPos

from app.oxygen_dip_labels import LABEL_LOWEST_O2
from app.oxygen_dip_report import (
    PDF_DISCLAIMER,
    PDF_MARGIN_MM,
    PDF_PAGE_FORMAT,
    _DipReportPDF,
    _draw_wrapped_table,
    _pdf_safe,
)
from app.oxygen_dip_weekly import (
    AVERAGED_DATA_ONLY_LABEL,
    AVG_O2_LABEL,
    PARTIAL_DAY_LABEL,
    PARTLY_AVERAGED_LABEL,
    WEEKLY_HEAT_BLOCK_HOURS,
)
from app.oxygen_dips import timezone_label

PDF_WEEKLY_TITLE = "Owlet Dashboard - weekly O2 report"
PDF_WEEKLY_FILENAME_PREFIX = "owlet-o2-weekly"
WEEKLY_BAR_MAX_WIDTH_MM = 90
WEEKLY_BAR_HEIGHT_MM = 4.2
WEEKLY_HEAT_CELL_MM = 8
WEEKLY_DAY_WIDTHS = (22, 11, 24, 28, 20, 28, 16, 21, 12)
WEEKLY_EVENT_WIDTHS = (22, 18, 38, 16, 18, 22, 50)
WEEKLY_CONTENT_WIDTH_MM = sum(WEEKLY_DAY_WIDTHS)


def weekly_pdf_filename(start_iso: str, end_iso: str) -> str:
    return f"{PDF_WEEKLY_FILENAME_PREFIX}-{start_iso}-to-{end_iso}.pdf"


def render_weekly_oxygen_pdf(
    report: dict[str, Any],
    *,
    tz: tzinfo,
    baby_name: str | None = None,
    extracted_at: datetime | None = None,
) -> bytes:
    pdf = _DipReportPDF(orientation="P", unit="mm", format=PDF_PAGE_FORMAT)
    pdf.set_compression(False)
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.set_margins(PDF_MARGIN_MM, PDF_MARGIN_MM, PDF_MARGIN_MM)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 16)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 8, PDF_WEEKLY_TITLE, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", size=11)
    who = f" for {baby_name}" if baby_name else ""
    pdf.cell(
        0,
        6,
        f"Days covered: {report['start']} to {report['end']}{who}",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.cell(0, 6, f"Timezone: {timezone_label(tz)}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    if extracted_at is not None:
        pdf.cell(
            0,
            6,
            f"Extracted at {extracted_at.astimezone(tz).strftime('%Y-%m-%d %H:%M:%S')}",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
    pdf.ln(2)
    pdf.set_font("Helvetica", size=9)
    pdf.set_text_color(70, 70, 70)
    pdf.multi_cell(0, 4.5, PDF_DISCLAIMER)
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 7, "At a glance", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    headers = (
        "Day",
        "Hours",
        "Cover",
        f"Below {report['o2_warn']}%",
        f"Below {report['o2_critical']}%",
        LABEL_LOWEST_O2,
        "Single / cluster",
        "Credible / suspect",
        "Feeds",
    )
    rows = []
    for day in report.get("days") or []:
        day_label = str(day.get("date") or "")
        if day.get("partial") and day.get("partial_to"):
            day_label += f" {PARTIAL_DAY_LABEL} (to {day['partial_to']})"
        if day.get("future"):
            rows.append((day_label, "-", "-", "-", "-", "-", "-", "-", "-"))
            continue
        if day.get("averaged_only"):
            average = day.get("average_oxygen")
            average_text = (
                "-"
                if average is None
                else f"{AVG_O2_LABEL} {float(average):.1f}%"
            )
            rows.append(
                (
                    f"{day_label} {AVERAGED_DATA_ONLY_LABEL}",
                    "-",
                    "-",
                    "-",
                    "-",
                    average_text,
                    "-",
                    "-",
                    str(int(day.get("feeds_logged") or 0)),
                )
            )
            continue
        if day.get("partly_averaged") and day.get("live_from"):
            day_label += f" {PARTLY_AVERAGED_LABEL} (live from {day['live_from']})"
        lowest_text = str(day.get("lowest_label") or "-")
        if day.get("lowest_excluding_suspect_differs"):
            lowest_text = (
                f"{day.get('lowest_excluding_label') or '-'}; "
                f"suspect recorded reading {lowest_text}"
            )
        rows.append(
            (
                day_label,
                f"{float(day.get('monitored_hours') or 0):.1f}",
                str(day.get("coverage_label") or f"{float(day.get('coverage_percent') or 0):.0f}%"),
                (
                    f"{int(day.get('seconds_below_warn') or 0)}s "
                    f"{float(day.get('percent_below_warn') or 0):.1f}% "
                    f"{float(day.get('seconds_below_warn_per_hour') or 0):.0f}/h"
                ),
                (
                    f"{int(day.get('seconds_below_critical') or 0)}s "
                    f"{float(day.get('percent_below_critical') or 0):.1f}%"
                ),
                lowest_text,
                f"{int(day.get('single_count') or 0)}/{int(day.get('cluster_count') or 0)}",
                f"{int(day.get('credible_count') or 0)}/{int(day.get('suspect_count') or 0)}",
                str(int(day.get("feeds_logged") or 0)),
            )
        )
    _draw_wrapped_table(pdf, headers, rows, WEEKLY_DAY_WIDTHS)
    pdf.set_x(pdf.l_margin)
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(20, 20, 20)
    pdf.multi_cell(0, 5, _pdf_safe(str(report.get("trend_verdict") or "")), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", size=8)
    pdf.set_text_color(40, 40, 40)
    for line in report.get("findings") or []:
        pdf.set_x(pdf.l_margin)
        pdf.multi_cell(0, 4, _pdf_safe(str(line)), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.ln(2)
    _draw_trend_chart(pdf, report)
    pdf.ln(2)
    _draw_heat_strip(pdf, report)
    pdf.ln(2)
    from app.oxygen_dip_report import _ensure_space

    _ensure_space(pdf, 42)
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 7, "Sleep-state rates for the week", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    sleep_rows = [
        (
            str(row.get("label") or ""),
            f"{float(row.get('monitored_minutes') or 0):.1f}",
            str(int(row.get("seconds_below_warn") or 0)),
            f"{float(row.get('seconds_below_warn_per_hour') or 0):.1f}",
        )
        for row in report.get("sleep_rows") or []
    ]
    if sleep_rows:
        _draw_wrapped_table(
            pdf,
            ("State", "Minutes monitored", f"Seconds below {report['o2_warn']}%", "Seconds per hour"),
            sleep_rows,
            (40, 40, 50, 40),
        )
    pdf.set_x(pdf.l_margin)
    pdf.ln(2)
    _ensure_space(pdf, 42)
    pdf.set_font("Helvetica", "B", 12)
    pdf.cell(0, 7, "Around each feed, logged days only", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    feed_rows = [
        (
            str(row.get("label") or ""),
            f"{float(row.get('monitored_minutes') or 0):.1f}",
            f"{float(row.get('seconds_below_warn_per_hour') or 0):.1f}",
        )
        for row in report.get("feed_rows") or []
    ]
    if feed_rows:
        _draw_wrapped_table(
            pdf,
            ("When", "Minutes monitored", f"Seconds below {report['o2_warn']}% per hour"),
            feed_rows,
            (50, 50, 70),
        )
    else:
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", size=8)
        pdf.multi_cell(0, 4, "No logged feeds in this range.", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_x(pdf.l_margin)
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 7, "Top credible events", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    event_rows = [
        (
            str(event.get("day") or ""),
            str(event.get("time") or ""),
            str(event.get("kind") or ""),
            str(int(event.get("longest_single") or 0)),
            str(int(event.get("seconds_below_warn") or 0)),
            str(event.get("sleep_state") or ""),
            str(event.get("note") or "-") or "-",
        )
        for event in report.get("top_events") or []
    ]
    if event_rows:
        _draw_wrapped_table(
            pdf,
            (
                "Day",
                "Time",
                "Single or cluster",
                "Longest",
                f"Below {report['o2_warn']}%",
                "Sleep",
                "Note",
            ),
            event_rows,
            WEEKLY_EVENT_WIDTHS,
        )
    else:
        pdf.set_x(pdf.l_margin)
        pdf.set_font("Helvetica", size=8)
        pdf.multi_cell(0, 4, "No credible events in this range.", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    return bytes(pdf.output())


def _draw_trend_chart(pdf: _DipReportPDF, report: dict[str, Any]) -> None:
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(
        0,
        7,
        f"Seconds below {report['o2_warn']}% per monitored hour",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    live_days = [
        day
        for day in report.get("days") or []
        if not day.get("averaged_only") and not day.get("future")
    ]
    peak = max(
        (float(day.get("seconds_below_warn_per_hour") or 0) for day in live_days),
        default=0.0,
    )
    pdf.set_font("Helvetica", size=8)
    for day in report.get("days") or []:
        pdf.set_text_color(40, 40, 40)
        label = str(day.get("date") or "")
        pdf.cell(24, WEEKLY_BAR_HEIGHT_MM + 1.2, label)
        if day.get("future"):
            pdf.cell(0, WEEKLY_BAR_HEIGHT_MM + 1.2, "-", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            continue
        if day.get("averaged_only"):
            pdf.cell(0, WEEKLY_BAR_HEIGHT_MM + 1.2, AVERAGED_DATA_ONLY_LABEL, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            continue
        rate = float(day.get("seconds_below_warn_per_hour") or 0)
        width = 0 if peak <= 0 else WEEKLY_BAR_MAX_WIDTH_MM * rate / peak
        y = pdf.get_y()
        pdf.set_fill_color(70, 110, 170)
        pdf.rect(pdf.l_margin + 24, y + 0.6, max(width, 0.4), WEEKLY_BAR_HEIGHT_MM, style="F")
        lowest = day.get("lowest_oxygen")
        lowest_text = "-" if lowest is None else f"lowest {float(lowest):.1f}%"
        if day.get("lowest_excluding_suspect_differs") and day.get("lowest_oxygen_excluding_suspect") is not None:
            lowest_text = (
                f"lowest {float(day['lowest_oxygen_excluding_suspect']):.1f}%"
                f" ({float(lowest):.1f}% suspect)"
            )
        pdf.set_xy(pdf.l_margin + 24 + WEEKLY_BAR_MAX_WIDTH_MM + 2, y)
        pdf.cell(0, WEEKLY_BAR_HEIGHT_MM + 1.2, f"{rate:.1f}/h  {lowest_text}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)


def _draw_heat_strip(pdf: _DipReportPDF, report: dict[str, Any]) -> None:
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(
        0,
        7,
        f"Time of day: seconds below {report['o2_warn']}% in {WEEKLY_HEAT_BLOCK_HOURS}-hour blocks",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.set_font("Helvetica", size=7)
    pdf.cell(24, 5, "")
    for index in range(24 // WEEKLY_HEAT_BLOCK_HOURS):
        start_hour = index * WEEKLY_HEAT_BLOCK_HOURS
        pdf.cell(WEEKLY_HEAT_CELL_MM + 4, 5, f"{start_hour:02d}")
    pdf.ln(5)
    peak = 1
    for day in report.get("days") or []:
        for value in day.get("heat_blocks") or []:
            if value is None:
                continue
            peak = max(peak, int(value))
    for day in report.get("days") or []:
        pdf.set_text_color(40, 40, 40)
        pdf.cell(24, WEEKLY_HEAT_CELL_MM, str(day.get("date") or "")[-5:])
        if day.get("future"):
            pdf.cell(0, WEEKLY_HEAT_CELL_MM, "-", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            continue
        if day.get("averaged_only"):
            pdf.cell(0, WEEKLY_HEAT_CELL_MM, AVERAGED_DATA_ONLY_LABEL, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
            continue
        y = pdf.get_y()
        x = pdf.l_margin + 24
        heat_blocks = day.get("heat_blocks") or [None] * (24 // WEEKLY_HEAT_BLOCK_HOURS)
        for value in heat_blocks:
            if value is None:
                pdf.set_fill_color(255, 255, 255)
                pdf.rect(x, y, WEEKLY_HEAT_CELL_MM, WEEKLY_HEAT_CELL_MM - 1, style="F")
                pdf.set_xy(x, y)
                pdf.cell(WEEKLY_HEAT_CELL_MM, WEEKLY_HEAT_CELL_MM - 1, "-", align="C")
            else:
                intensity = int(value) / peak
                shade = int(245 - 140 * intensity)
                pdf.set_fill_color(shade, shade, 255)
                pdf.rect(x, y, WEEKLY_HEAT_CELL_MM, WEEKLY_HEAT_CELL_MM - 1, style="F")
                pdf.set_xy(x, y)
                pdf.cell(WEEKLY_HEAT_CELL_MM, WEEKLY_HEAT_CELL_MM - 1, str(int(value)), align="C")
            x += WEEKLY_HEAT_CELL_MM + 4
        pdf.set_xy(pdf.l_margin, y + WEEKLY_HEAT_CELL_MM)
