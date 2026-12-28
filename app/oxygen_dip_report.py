"""Doctor-ready PDF of one local day's oxygen dips.

Uses fpdf2, a pure-Python library that installs cleanly on python:3.12-slim
without extra system packages. Built-in fonts are Latin-1, so the report
writes O2 rather than the O₂ glyph.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from app.analytics import MOVEMENT_AWAKE_THRESHOLD
from app.models import OwletReading
from app.oxygen_dips import (
    BACKFILL_AVERAGE_WINDOW_SECONDS,
    DIP_TRACE_PAD_SECONDS,
    OxygenDipEvent,
    RawOxygenDip,
    dip_trace_window,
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
PDF_DIP_CHART_HEIGHT_MM = 38
PDF_DIP_BLOCK_HEIGHT_MM = 62
PDF_PAGE_BOTTOM_MM = 278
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
PDF_O2_COLOR = (37, 99, 180)
PDF_HR_COLOR = (162, 28, 175)
PDF_MOVE_COLOR = (180, 120, 20)
PDF_WARN_COLOR = (185, 28, 28)
PDF_CRITICAL_COLOR = (127, 29, 29)
PDF_O2_FLOOR = 70.0
PDF_O2_CEILING = 100.0
PDF_SCALE_PAD_FRACTION = 0.08
PDF_TIME_TICK_COUNT = 4


def pdf_filename(day_iso: str, extracted_at: datetime | None = None, tz: tzinfo | None = None) -> str:
    if extracted_at is None or tz is None:
        return f"{PDF_FILENAME_PREFIX}-{day_iso}.pdf"
    stamp = extracted_at.astimezone(tz).strftime("%H%M%S")
    return f"{PDF_FILENAME_PREFIX}-{day_iso}-{stamp}.pdf"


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


def _ensure_space(pdf: _DipReportPDF, needed_mm: float) -> None:
    if pdf.get_y() + needed_mm > PDF_PAGE_BOTTOM_MM:
        pdf.add_page()


def _aware(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment


def _series_bounds(
    values: list[float],
    *,
    floor: float | None = None,
    ceiling: float | None = None,
) -> tuple[float, float]:
    lo = min(values)
    hi = max(values)
    if floor is not None:
        lo = min(lo, floor)
    if ceiling is not None:
        hi = max(hi, ceiling)
    if hi <= lo:
        hi = lo + 1
    pad = (hi - lo) * PDF_SCALE_PAD_FRACTION
    return lo - pad, hi + pad


def _y_of(value: float, lo: float, hi: float, top: float, height: float) -> float:
    return top + height - ((value - lo) / (hi - lo)) * height


def _draw_polyline(
    pdf: _DipReportPDF,
    points: list[tuple[float, float]],
    *,
    t0: float,
    t1: float,
    left: float,
    width: float,
    top: float,
    height: float,
    lo: float,
    hi: float,
    color: tuple[int, int, int],
) -> None:
    if len(points) < 2:
        return
    pdf.set_draw_color(*color)
    pdf.set_line_width(0.45)
    previous: tuple[float, float] | None = None
    previous_t: float | None = None
    span = max(t1 - t0, 1)
    for stamp, value in points:
        x = left + ((stamp - t0) / span) * width
        y = _y_of(value, lo, hi, top, height)
        if previous is not None and previous_t is not None and stamp - previous_t <= 90:
            pdf.line(previous[0], previous[1], x, y)
        previous = (x, y)
        previous_t = stamp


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
        if start <= _aware(row.recorded_at) <= end and not is_offline_reading(row)
    ]
    if len(window) < 2:
        pdf.set_font("Helvetica", size=8)
        pdf.set_text_color(90, 90, 90)
        pdf.cell(0, 5, "Not enough live readings to draw traces for this event.", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        return

    t0 = start.timestamp()
    t1 = max(end.timestamp(), t0 + 1)
    series = (
        ("O2 %", PDF_O2_COLOR, lambda row: row.oxygen_saturation, PDF_O2_FLOOR, PDF_O2_CEILING),
        ("HR bpm", PDF_HR_COLOR, lambda row: row.heart_rate, None, None),
        (
            "Movement",
            PDF_MOVE_COLOR,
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
            points.append((_aware(row.recorded_at).timestamp(), number))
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
            _draw_polyline(
                pdf,
                points,
                t0=t0,
                t1=t1,
                left=left,
                width=usable,
                top=top,
                height=PDF_TRACE_HEIGHT_MM,
                lo=lo,
                hi=hi,
                color=color,
            )
            if label == "O2 %":
                warn_y = _y_of(o2_warn, lo, hi, top, PDF_TRACE_HEIGHT_MM)
                if top <= warn_y <= top + PDF_TRACE_HEIGHT_MM:
                    pdf.set_draw_color(*PDF_WARN_COLOR)
                    pdf.set_line_width(0.2)
                    pdf.set_dash_pattern(dash=1, gap=1)
                    pdf.line(left, warn_y, left + usable, warn_y)
                    pdf.set_dash_pattern()
        pdf.set_y(top + PDF_TRACE_HEIGHT_MM + 2)


def _collect_series(
    window: list[OwletReading],
    getter,
    *,
    allow_zero: bool,
) -> tuple[list[tuple[float, float]], list[float]]:
    points: list[tuple[float, float]] = []
    values: list[float] = []
    for row in window:
        value = getter(row)
        if value is None:
            continue
        number = float(value)
        if not allow_zero and number <= 0:
            continue
        points.append((_aware(row.recorded_at).timestamp(), number))
        values.append(number)
    return points, values


def draw_dip_overlay_chart(
    pdf: _DipReportPDF,
    readings: list[OwletReading],
    dip: RawOxygenDip,
    *,
    tz: tzinfo,
    movement_source: str,
    o2_warn: int,
    o2_critical: int,
) -> tuple[datetime, datetime]:
    """Draw one compact overlay of O2, HR, and movement for a single raw dip."""
    start, end = dip_trace_window(dip)
    window = [
        row
        for row in readings
        if start <= _aware(row.recorded_at) <= end and not is_offline_reading(row)
    ]
    pdf.set_font("Helvetica", size=7.5)
    pdf.set_text_color(50, 50, 50)
    pdf.multi_cell(
        0,
        4,
        f"Trace window {format_clock(start, tz)} - {format_clock(end, tz)}  "
        f"({DIP_TRACE_PAD_SECONDS}s before start to {DIP_TRACE_PAD_SECONDS}s after close)",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    if len(window) < 2:
        pdf.set_text_color(90, 90, 90)
        pdf.cell(0, 5, "Not enough readings to draw this dip overlay.", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        return start, end

    o2_pts, o2_vals = _collect_series(window, lambda row: row.oxygen_saturation, allow_zero=False)
    hr_pts, hr_vals = _collect_series(window, lambda row: row.heart_rate, allow_zero=False)
    mv_pts, mv_vals = _collect_series(
        window, lambda row: movement_value(row, movement_source), allow_zero=True
    )

    o2_scale_values = list(o2_vals) if o2_vals else [float(o2_warn)]
    o2_scale_values.extend([float(o2_warn), float(o2_critical)])
    o2_lo, o2_hi = _series_bounds(o2_scale_values)
    hr_lo, hr_hi = _series_bounds(hr_vals or [0.0, 1.0])
    mv_lo, mv_hi = _series_bounds(mv_vals or [0.0], floor=0.0)

    left = pdf.l_margin + 14
    width = PDF_TRACE_WIDTH_MM - 28
    top = pdf.get_y()
    height = PDF_DIP_CHART_HEIGHT_MM
    pdf.set_draw_color(210, 210, 210)
    pdf.set_fill_color(252, 250, 246)
    pdf.rect(left, top, width, height, style="DF")

    t0 = start.timestamp()
    t1 = max(end.timestamp(), t0 + 1)
    _draw_polyline(
        pdf, mv_pts, t0=t0, t1=t1, left=left, width=width, top=top, height=height,
        lo=mv_lo, hi=mv_hi, color=PDF_MOVE_COLOR,
    )
    _draw_polyline(
        pdf, hr_pts, t0=t0, t1=t1, left=left, width=width, top=top, height=height,
        lo=hr_lo, hi=hr_hi, color=PDF_HR_COLOR,
    )
    _draw_polyline(
        pdf, o2_pts, t0=t0, t1=t1, left=left, width=width, top=top, height=height,
        lo=o2_lo, hi=o2_hi, color=PDF_O2_COLOR,
    )

    for threshold, color in ((o2_warn, PDF_WARN_COLOR), (o2_critical, PDF_CRITICAL_COLOR)):
        if o2_lo <= threshold <= o2_hi:
            y = _y_of(float(threshold), o2_lo, o2_hi, top, height)
            pdf.set_draw_color(*color)
            pdf.set_line_width(0.2)
            pdf.set_dash_pattern(dash=1, gap=1)
            pdf.line(left, y, left + width, y)
            pdf.set_dash_pattern()

    pdf.set_font("Helvetica", size=6.5)
    pdf.set_text_color(*PDF_O2_COLOR)
    pdf.text(pdf.l_margin, top + 3, f"{o2_hi:.0f}%")
    pdf.text(pdf.l_margin, top + height, f"{o2_lo:.0f}%")
    pdf.set_text_color(*PDF_HR_COLOR)
    pdf.text(left + width + 1.5, top + 3, f"{hr_hi:.0f}")
    pdf.text(left + width + 1.5, top + height, f"{hr_lo:.0f}")

    pdf.set_y(top + height + 1)
    tick_y = pdf.get_y()
    pdf.set_font("Helvetica", size=6.5)
    pdf.set_text_color(80, 80, 80)
    span = max((end - start).total_seconds(), 1)
    for index in range(PDF_TIME_TICK_COUNT + 1):
        frac = index / PDF_TIME_TICK_COUNT
        tick_at = start + timedelta(seconds=span * frac)
        label = format_clock(tick_at, tz)
        x = left + frac * width
        pdf.set_draw_color(160, 160, 160)
        pdf.line(x, top + height, x, top + height + 1.2)
        text_x = min(max(x - 7, pdf.l_margin), left + width - 12)
        pdf.text(text_x, tick_y + 3.2, label)
    pdf.set_y(tick_y + 5)

    pdf.set_font("Helvetica", size=7)
    pdf.set_text_color(*PDF_O2_COLOR)
    pdf.cell(38, 4, "O2 % (left)")
    pdf.set_text_color(*PDF_HR_COLOR)
    pdf.cell(40, 4, "HR bpm (right)")
    pdf.set_text_color(*PDF_MOVE_COLOR)
    move_lo = min(mv_vals) if mv_vals else 0
    move_hi = max(mv_vals) if mv_vals else 0
    pdf.cell(58, 4, f"Movement {movement_source} {move_lo:.0f}-{move_hi:.0f}")
    pdf.set_text_color(*PDF_WARN_COLOR)
    pdf.cell(28, 4, f"warn {o2_warn}%")
    pdf.set_text_color(*PDF_CRITICAL_COLOR)
    pdf.cell(0, 4, f"crit {o2_critical}%", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    nadir = f"nadir {dip.lowest_oxygen:.1f}% at {format_clock(dip.lowest_oxygen_at, tz)}"
    hr_note = (
        f"HR {int(round(dip.heart_rate_at_lowest))} bpm at nadir"
        if dip.heart_rate_at_lowest is not None
        else "HR -"
    )
    move_note = "movement -" if dip.peak_movement is None else f"peak movement {dip.peak_movement:.0f}"
    pdf.set_text_color(40, 40, 40)
    pdf.cell(0, 4, f"{nadir}   {hr_note}   {move_note}", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    return start, end


def _dip_summary_line(dip: RawOxygenDip, tz: tzinfo, o2_warn: int) -> str:
    recovery = (
        format_clock(dip.recovery_at, tz)
        if dip.status == "recovered"
        else _status_label(dip)
    )
    start = format_clock(dip.start_at, tz)
    if dip.from_backfill:
        start += "*"
    return (
        f"{start}  recovered {recovery}  {dip.duration_seconds}s under {o2_warn}%  "
        f"low {dip.lowest_oxygen:.1f}%  {_hr_context(dip)}  "
        f"gap {_gap_text(dip)}  {_movement_context(dip)}"
    )


def render_oxygen_dip_pdf(
    report: dict[str, Any],
    *,
    day_iso: str,
    tz: tzinfo,
    baby_name: str | None = None,
    window_start: datetime | None = None,
    window_end: datetime | None = None,
    extracted_at: datetime | None = None,
    partial_day: bool = False,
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
    if partial_day and window_start is not None and window_end is not None and extracted_at is not None:
        start_clock = format_clock(window_start, tz)
        end_clock = format_clock(window_end, tz)
        extracted_clock = format_clock(extracted_at, tz)
        pdf.cell(
            0,
            6,
            f"{day_iso} · {start_clock} - {end_clock} {timezone_label(tz)} "
            f"(extracted at {extracted_clock})",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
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
    pdf.cell(0, 7, "Per-dip overlay traces (O2, heart rate, movement)", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

    movement_source = str(report["movement_source"])
    o2_warn = int(report["o2_warn"])
    o2_critical = int(report["o2_critical"])
    for index, dip in enumerate(dips, start=1):
        _ensure_space(pdf, PDF_DIP_BLOCK_HEIGHT_MM)
        pdf.set_font("Helvetica", "B", 9)
        pdf.set_text_color(20, 20, 20)
        backfill = "  [imported 10-minute averages]" if dip.from_backfill else ""
        pdf.multi_cell(
            0,
            5,
            f"Dip {index}: {_dip_summary_line(dip, tz, o2_warn)}{backfill}",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        draw_dip_overlay_chart(
            pdf,
            readings,
            dip,
            tz=tz,
            movement_source=movement_source,
            o2_warn=o2_warn,
            o2_critical=o2_critical,
        )
        pdf.ln(2)

    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 7, "Event traces (O2, heart rate, movement)", new_x=XPos.LMARGIN, new_y=YPos.NEXT)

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
            if trace_start <= _aware(row.recorded_at).timestamp() <= trace_end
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
