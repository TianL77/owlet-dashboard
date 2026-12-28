"""Doctor-ready PDF of one local day's oxygen dips.

Uses fpdf2, a pure-Python library that installs cleanly on python:3.12-slim
without extra system packages. Built-in fonts are Latin-1, so the report
writes O2 rather than the O₂ glyph.
"""

from __future__ import annotations

from datetime import datetime, timedelta, tzinfo
from typing import Any

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from app.analytics import MOVEMENT_AWAKE_THRESHOLD
from app.models import OwletReading
from app.oxygen_dips import (
    BACKFILL_AVERAGE_WINDOW_SECONDS,
    OxygenDipEvent,
    RawOxygenDip,
    format_clock,
    movement_value,
    timezone_label,
)
from app.quality import is_offline_reading

PDF_PAGE_FORMAT = "A4"
PDF_MARGIN_MM = 12
PDF_TRACE_HEIGHT_MM = 22
PDF_TRACE_WIDTH_MM = 186
PDF_TRACE_PAD_SECONDS = 60
PDF_TITLE = "Owlet Dashboard - daily O2 dip report"
PDF_DISCLAIMER = (
    "Retrospective trend viewing only. This report is not a medical monitor "
    "and does not replace the official Owlet app or Base Station alarms."
)
PDF_BACKFILL_NOTICE = (
    "Imported Owlet history is present for this day. Those rows are 10-minute "
    "averages stored as one reading per minute, so per-second dip timing is "
    "not available for the imported periods."
)
PDF_ZERO_DIP_MESSAGE = "No dips below the O2 warning threshold were recorded on this day."
PDF_FILENAME_PREFIX = "owlet-o2-dips"


def pdf_filename(day_iso: str) -> str:
    return f"{PDF_FILENAME_PREFIX}-{day_iso}.pdf"


class _DipReportPDF(FPDF):
    def footer(self) -> None:
        self.set_y(-12)
        self.set_font("Helvetica", size=8)
        self.set_text_color(110, 110, 110)
        self.cell(0, 8, f"Page {self.page_no()}  |  {PDF_DISCLAIMER}", align="C")


def _status_label(dip: RawOxygenDip) -> str:
    if dip.status == "recovered":
        return "recovered"
    if dip.status == "interrupted_offline":
        return "interrupted by offline gap"
    if dip.status == "interrupted_gap":
        return "interrupted by missing data"
    return "unresolved"


def _hr_context(dip: RawOxygenDip) -> str:
    parts: list[str] = []
    if dip.heart_rate_at_lowest is not None:
        parts.append(f"{int(round(dip.heart_rate_at_lowest))} bpm at low")
    if dip.min_heart_rate is not None and dip.max_heart_rate is not None:
        parts.append(f"{int(round(dip.min_heart_rate))}-{int(round(dip.max_heart_rate))} bpm")
    return "; ".join(parts) if parts else "-"


def _movement_context(dip: RawOxygenDip) -> str:
    if dip.peak_movement is None:
        return "-"
    peak = f"peak {dip.peak_movement:.0f}"
    if dip.movement_elevated:
        return f"{peak}, elevated (>= {MOVEMENT_AWAKE_THRESHOLD})"
    return f"{peak}, quiet"


def _gap_text(dip: RawOxygenDip) -> str:
    if dip.gap_before_next_seconds is None:
        return "-"
    return f"{dip.gap_before_next_seconds}s"


def _draw_trace(
    pdf: _DipReportPDF,
    readings: list[OwletReading],
    *,
    start: datetime,
    end: datetime,
    movement_source: str,
    o2_warn: int,
) -> None:
    window = [
        row
        for row in readings
        if start <= row.recorded_at <= end and not is_offline_reading(row)
    ]
    if len(window) < 2:
        pdf.set_font("Helvetica", size=8)
        pdf.set_text_color(90, 90, 90)
        pdf.cell(0, 5, "Not enough live readings to draw traces for this event.", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        return

    t0 = start.timestamp()
    t1 = max(end.timestamp(), t0 + 1)
    series = (
        ("O2 %", (40, 90, 180), lambda row: row.oxygen_saturation, 70.0, 100.0),
        ("HR bpm", (162, 28, 175), lambda row: row.heart_rate, None, None),
        (
            "Movement",
            (180, 120, 20),
            lambda row: movement_value(row, movement_source),
            0.0,
            None,
        ),
    )
    left = pdf.l_margin
    usable = PDF_TRACE_WIDTH_MM
    for label, color, getter, floor, ceiling in series:
        points: list[tuple[float, float]] = []
        values: list[float] = []
        for row in window:
            value = getter(row)
            if value is None:
                continue
            number = float(value)
            if label != "Movement" and number <= 0:
                continue
            points.append((row.recorded_at.timestamp(), number))
            values.append(number)
        pdf.set_font("Helvetica", size=8)
        pdf.set_text_color(60, 60, 60)
        pdf.cell(0, 4, label, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        top = pdf.get_y()
        pdf.set_draw_color(210, 210, 210)
        pdf.rect(left, top, usable, PDF_TRACE_HEIGHT_MM)
        if len(points) >= 2:
            lo = min(values) if floor is None else min(floor, min(values))
            hi = max(values) if ceiling is None else max(ceiling, max(values))
            if hi <= lo:
                hi = lo + 1
            pdf.set_draw_color(*color)
            pdf.set_line_width(0.3)
            previous: tuple[float, float] | None = None
            previous_t: float | None = None
            for stamp, value in points:
                x = left + ((stamp - t0) / (t1 - t0)) * usable
                y = top + PDF_TRACE_HEIGHT_MM - ((value - lo) / (hi - lo)) * PDF_TRACE_HEIGHT_MM
                if previous is not None and previous_t is not None and stamp - previous_t <= 90:
                    pdf.line(previous[0], previous[1], x, y)
                previous = (x, y)
                previous_t = stamp
            if label == "O2 %":
                warn_y = top + PDF_TRACE_HEIGHT_MM - ((o2_warn - lo) / (hi - lo)) * PDF_TRACE_HEIGHT_MM
                if top <= warn_y <= top + PDF_TRACE_HEIGHT_MM:
                    pdf.set_draw_color(185, 28, 28)
                    pdf.set_line_width(0.2)
                    pdf.set_dash_pattern(dash=1, gap=1)
                    pdf.line(left, warn_y, left + usable, warn_y)
                    pdf.set_dash_pattern()
        pdf.set_y(top + PDF_TRACE_HEIGHT_MM + 2)


def render_oxygen_dip_pdf(
    report: dict[str, Any],
    *,
    day_iso: str,
    tz: tzinfo,
    baby_name: str | None = None,
) -> bytes:
    pdf = _DipReportPDF(orientation="P", unit="mm", format=PDF_PAGE_FORMAT)
    pdf.set_compression(False)
    pdf.set_auto_page_break(auto=True, margin=16)
    pdf.set_margins(PDF_MARGIN_MM, PDF_MARGIN_MM, PDF_MARGIN_MM)
    pdf.add_page()

    pdf.set_font("Helvetica", "B", 16)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 8, PDF_TITLE, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", size=11)
    who = f" for {baby_name}" if baby_name else ""
    pdf.cell(0, 6, f"Date covered: {day_iso}{who}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(0, 6, f"Timezone: {timezone_label(tz)}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.cell(
        0,
        6,
        f"O2 warning threshold: {report['o2_warn']}%    "
        f"O2 critical threshold: {report['o2_critical']}%",
        new_x=XPos.LMARGIN, new_y=YPos.NEXT,
    )
    lowest = report["lowest_oxygen"]
    lowest_text = "-" if lowest is None else f"{lowest:.1f}%"
    pdf.cell(
        0,
        6,
        f"Events: {report['event_count']}    "
        f"Individual raw dips: {report['raw_dip_count']}    "
        f"Lowest O2: {lowest_text}",
        new_x=XPos.LMARGIN, new_y=YPos.NEXT,
    )
    pdf.ln(2)
    pdf.set_font("Helvetica", size=9)
    pdf.set_text_color(70, 70, 70)
    pdf.multi_cell(0, 4.5, PDF_DISCLAIMER)
    if report["contains_backfill"]:
        pdf.ln(1)
        pdf.set_text_color(140, 70, 10)
        pdf.multi_cell(0, 4.5, PDF_BACKFILL_NOTICE)
    pdf.ln(3)

    dips: list[RawOxygenDip] = report["dips"]
    events: list[OxygenDipEvent] = report["events"]
    readings: list[OwletReading] = report["readings"]

    if not dips:
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(20, 20, 20)
        pdf.multi_cell(0, 6, PDF_ZERO_DIP_MESSAGE)
        return bytes(pdf.output())

    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 7, "Individual raw dips", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    headers = (
        "Start",
        "Recovery",
        "Dur s",
        "Low O2",
        "HR context",
        "Gap next",
        "Movement",
    )
    widths = (22, 28, 16, 16, 42, 18, 44)
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_fill_color(240, 236, 228)
    for header, width in zip(headers, widths, strict=True):
        pdf.cell(width, 6, header, border=1, fill=True)
    pdf.ln()

    pdf.set_font("Helvetica", size=7.5)
    for dip in dips:
        recovery = (
            format_clock(dip.recovery_at, tz)
            if dip.status == "recovered"
            else _status_label(dip)
        )
        start = format_clock(dip.start_at, tz)
        if dip.from_backfill:
            start += "*"
        values = (
            start,
            recovery,
            str(dip.duration_seconds),
            f"{dip.lowest_oxygen:.1f}%",
            _hr_context(dip),
            _gap_text(dip),
            _movement_context(dip),
        )
        if pdf.get_y() > 270:
            pdf.add_page()
            pdf.set_font("Helvetica", "B", 8)
            for header, width in zip(headers, widths, strict=True):
                pdf.cell(width, 6, header, border=1, fill=True)
            pdf.ln()
            pdf.set_font("Helvetica", size=7.5)
        for value, width in zip(values, widths, strict=True):
            pdf.cell(width, 6, value[:42], border=1)
        pdf.ln()

    if any(dip.from_backfill for dip in dips):
        pdf.ln(1)
        pdf.set_font("Helvetica", size=8)
        pdf.set_text_color(90, 90, 90)
        pdf.multi_cell(
            0,
            4,
            f"* Start time comes from imported {BACKFILL_AVERAGE_WINDOW_SECONDS // 60}-minute "
            "Owlet averages; duration is approximate.",
        )

    pdf.ln(4)
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 7, "Event traces (O2, heart rate, movement)", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    movement_source = str(report["movement_source"])
    o2_warn = int(report["o2_warn"])
    for index, event in enumerate(events, start=1):
        if pdf.get_y() > 230:
            pdf.add_page()
        pdf.set_font("Helvetica", "B", 10)
        pdf.set_text_color(20, 20, 20)
        backfill = "  [imported 10-minute averages]" if event.from_backfill else ""
        pdf.cell(
            0,
            6,
            f"Event {index}: {format_clock(event.start_at, tz)} to "
            f"{format_clock(event.end_at, tz)}  lowest {event.lowest_oxygen:.1f}%  "
            f"{len(event.dips)} raw dip(s){backfill}",
            new_x=XPos.LMARGIN, new_y=YPos.NEXT,
        )
        pad = PDF_TRACE_PAD_SECONDS
        trace_start = event.start_at.timestamp() - pad
        trace_end = event.end_at.timestamp() + pad
        window_rows = [
            row
            for row in readings
            if trace_start <= row.recorded_at.timestamp() <= trace_end
        ]
        _draw_trace(
            pdf,
            window_rows,
            start=event.start_at - timedelta(seconds=pad),
            end=event.end_at + timedelta(seconds=pad),
            movement_source=movement_source,
            o2_warn=o2_warn,
        )
        pdf.ln(2)

    return bytes(pdf.output())
