"""Doctor-ready PDF of one local day's oxygen dips.

Uses fpdf2, a pure-Python library that installs cleanly on python:3.12-slim
without extra system packages. Built-in fonts are Latin-1, so the report
writes O2 rather than the O₂ glyph.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, tzinfo
from typing import Any

from fpdf import FPDF
from fpdf.enums import XPos, YPos

from app.dip_notes import (
    PDF_NOTE_PREFIX,
    format_feed_before_label,
    format_note_text,
    format_related_note,
    parse_note_time,
    relate_notes_to_windows,
)
from app.feed_units import (
    FEED_SESSION_GAP_MINUTES,
    PDF_FEED_AMOUNT_HEADER,
    PDF_FEED_SESSION_TOPUP_LABEL,
    PDF_LOGGED_FEEDS_TITLE,
    format_feed_event_amount,
    format_thickener,
)
from app.feed_window import format_feed_window_label
from app.feed_window_stats import (
    PDF_FEED_WINDOW_SUMMARY_NOTE,
    PDF_FEED_WINDOW_SUMMARY_TITLE,
    format_feed_window_stats_cell,
)
from app.models import OwletReading
from app.oxygen_dip_clusters import (
    format_stretch_length_label,
    overlay_dip_for_stretch,
)
from app.oxygen_dip_findings import (
    CREDIBLE_EVENTS_TITLE,
    GLANCE_TITLE,
    GLOSSARY_TITLE,
    KEY_FINDINGS_TITLE,
    build_key_findings,
    format_feed_cycle_source_note,
)
from app.oxygen_dip_flags import assessment_for_dip
from app.oxygen_dip_labels import (
    COMPACT_CHART_HEIGHT_MM,
    COMPACT_GRAPH_AFTER_PLOT_GAP_MM,
    COMPACT_GRAPH_BLOCK_GAP_MM,
    COMPACT_GRAPH_BLOCK_PAD_MM,
    COMPACT_GRAPH_CAPTION_FONT_SIZE,
    COMPACT_GRAPH_CAPTION_LINE_MM,
    COMPACT_GRAPH_EMPTY_OVERLAY_LINE_MM,
    COMPACT_GRAPH_HEADER_FONT_SIZE,
    COMPACT_GRAPH_HEADER_LINE_MM,
    COMPACT_GRAPH_NOTE_LINE_MM,
    COMPACT_GRAPH_STATS_LINE_MM,
    COMPACT_LABEL_MIN_GAP_MM,
    DAILY_GRAPHS_PER_PAGE,
    GRAPH_SECTION_LEADING_GAP_MM,
    GRAPH_SECTION_TITLE_FONT_SIZE,
    GRAPH_SECTION_TITLE_LINE_MM,
    LABEL_DURATION,
    LABEL_FEED,
    LABEL_HEART_RATE_AT_LOWEST,
    LABEL_LAST_FEED_FROM_END,
    LABEL_LONGEST,
    LABEL_LOWEST_O2,
    LABEL_MINUTES_MONITORED,
    LABEL_NEARBY_CARE,
    LABEL_NOTE,
    LABEL_PERCENT_TIME,
    LABEL_SLEEP_STATE,
    LABEL_START,
    LABEL_STATE,
    LABEL_STATUS,
    LABEL_STRETCHES,
    LABEL_TIME,
    LABEL_TIME_SINCE_PREVIOUS_DIP,
    LABEL_TIME_TO_RECOVER,
    NOTABLE_EPISODE_MIN_SECONDS,
    O2_AXIS_MAJOR_STEP_PERCENT,
    O2_AXIS_MINOR_STEP_PERCENT,
    PDF_AXIS_LABEL_MIN_GAP_MM,
    PDF_AXIS_TARGET_MAX_LABELS,
    PDF_GRAPH_SECTION_TITLE,
    PDF_HR_AXIS_PAD_BPM,
    PDF_HR_AXIS_STEP_BPM,
    PDF_HR_AXIS_WIDE_STEP_BPM,
    PDF_HR_AXIS_WIDER_STEP_BPM,
    PDF_LEGEND_AFTER_ROW_MM,
    PDF_LEGEND_FONT_SIZE,
    PDF_LEGEND_ROW_MM,
    PDF_LEGEND_TEXT_COLOR,
    PDF_LEGEND_TOP_GAP_MM,
    PDF_LONG_DIP_TABLE_TITLE,
    PDF_MOVE_AXIS_PAD,
    PDF_MOVE_AXIS_STEPS,
    PDF_O2_LABEL_CROWDED_STEP_PERCENT,
    PDF_O2_LABEL_MIN_GAP_MM,
    PDF_O2_LABEL_STEP_PERCENT,
    PDF_SLEEP_LEGEND_AFTER_MM,
    PDF_SLEEP_LEGEND_FONT_SIZE,
    PDF_SLEEP_LEGEND_LABEL_WIDTH_MM,
    PDF_SLEEP_LEGEND_ROW_MM,
    PDF_SLEEP_LEGEND_SWATCH_GAP_MM,
    PDF_SLEEP_LEGEND_SWATCH_MM,
    PDF_SLEEP_LEGEND_TEXT_GAP_MM,
    PDF_SUMMARY_RANKING_NOTE,
    PDF_SUMMARY_STRETCH_COUNT_LABEL,
    SUMMARY_GRAPHS_PER_PAGE,
    count_noun,
    seconds_below_critical_label,
    seconds_below_warn_per_hour_label,
)
from app.oxygen_dip_summary import group_stretches_into_episodes
from app.oxygen_dip_time_axis import (
    EPISODE_GRAPH_GRID_SECONDS,
    PDF_TIME_AXIS_LABEL_ROW_MM,
    PDF_TIME_AXIS_ROTATED_LABEL_ROW_MM,
    PDF_TIME_FULL_LABEL_FONT_SIZE,
    PDF_TIME_SHORT_LABEL_COLOR,
    PDF_TIME_SHORT_LABEL_FONT_SIZE,
    PDF_TIME_SHORT_LABEL_ROTATION_DEG,
    episode_graph_window,
    format_episode_time_caption,
    is_full_clock_tick,
    iter_aligned_ticks,
    plan_episode_time_labels,
)
from app.oxygen_dips import (
    BACKFILL_AVERAGE_WINDOW_SECONDS,
    CARE_EVENT_FEED_KIND,
    MOVEMENT_ARTIFACT_THRESHOLD,
    SUMMARY_MIN_DURATION_SECONDS,
    RawOxygenDip,
    format_clock,
    movement_value,
    normalized_sleep_state,
    sleep_state_display_label,
    timezone_label,
)
from app.quality import is_offline_reading

PDF_PAGE_FORMAT = "A4"
PDF_MARGIN_MM = 12
PDF_AUTO_PAGE_BREAK_MARGIN_MM = 16
PDF_TRACE_HEIGHT_MM = 22
PDF_TRACE_WIDTH_MM = 186
PDF_TRACE_PAD_SECONDS = 60
PDF_DIP_CHART_HEIGHT_MM = 36
PDF_DIP_BLOCK_HEIGHT_MM = 102
PDF_PAGE_BOTTOM_MM = 278
PDF_AXIS_LEFT_GUTTER_MM = 12.5
PDF_AXIS_TICK_MARK_MM = 1.3
PDF_AXIS_LABEL_GAP_MM = 0.7
PDF_RIGHT_HR_COLUMN_WIDTH_MM = 8.2
PDF_RIGHT_COLUMN_GAP_MM = 1.2
PDF_RIGHT_MOVE_COLUMN_WIDTH_MM = 6.4
PDF_AXIS_RIGHT_GUTTER_MM = (
    PDF_AXIS_TICK_MARK_MM
    + PDF_AXIS_LABEL_GAP_MM
    + PDF_RIGHT_HR_COLUMN_WIDTH_MM
    + PDF_RIGHT_COLUMN_GAP_MM
    + PDF_AXIS_TICK_MARK_MM
    + PDF_AXIS_LABEL_GAP_MM
    + PDF_RIGHT_MOVE_COLUMN_WIDTH_MM
)
PDF_AXIS_TITLE_ABOVE_MM = 3.6
PDF_OVERLAY_TOP_PAD_MM = 6.0
PDF_GRID_MINOR_COLOR = (226, 222, 214)
PDF_GRID_MAJOR_COLOR = (168, 162, 152)
PDF_GRID_MINOR_LINE_WIDTH = 0.08
PDF_GRID_MAJOR_LINE_WIDTH = 0.18
PDF_LEGEND_SWATCH_WIDTH_MM = 6.2
PDF_LEGEND_SWATCH_GAP_MM = 1.4
PDF_LEGEND_ITEM_GAP_MM = 3.2
PDF_O2_AXIS_FLOOR = 70
PDF_O2_AXIS_CEILING = 100
PDF_INTERVAL_LABEL_MIN_COUNT = 4
PDF_INTERVAL_LABEL_MAX_COUNT = 7
PDF_VALUE_STRIP_ROW_MM = 3.5
PDF_VALUE_STRIP_LABEL_WIDTH_MM = 10
PDF_MARKER_RADIUS_MM = 0.65
PDF_TIME_TICK_LABEL_HALF_WIDTH_MM = 7
PDF_TIME_TICK_LABEL_WIDTH_MM = 14
PDF_MIN_TICK_GAP_MM = 16.5
PDF_GRID_COLOR = (214, 210, 202)
PDF_TICK_COLOR = (160, 160, 160)
PDF_TITLE = "Owlet Dashboard - daily O2 dip report"
PDF_SUMMARY_TITLE = "Oxygen Dip Summary Report (>=45s)"
PDF_SUMMARY_FILTER_NOTE = (
    "Listed when time below the warning level is at least 45s, or one dip lasted "
    "that long. Nearby dips are grouped as a cluster. Ranking uses time actually "
    "below the warning level, then the longest single dip, not the cluster span. "
    "Brief motion while O2 stays below the warning threshold stays inside a dip. "
    "Pure motion-only stretches are excluded. Awake dips included and labelled."
)
PDF_TABLE_FONT_SIZE = 7
PDF_TABLE_HEADER_HEIGHT_MM = 6
PDF_TABLE_LINE_HEIGHT_MM = 3.6
PDF_TABLE_MIN_START_MM = PDF_TABLE_HEADER_HEIGHT_MM * 2
PDF_TABLE_CELL_PAD_MM = 0.6
PDF_EVENT_TRACE_HEIGHT_MM = 24
PDF_EVENT_AXIS_LEFT_MM = 12
PDF_EVENT_AXIS_BOTTOM_MM = 6
PDF_EVENT_BLOCK_HEIGHT_MM = 118
PDF_FEED_SOURCE_LOGGED = "Logged feeds from the care log"
PDF_FEED_SOURCE_ESTIMATED = (
    "No feeds were logged for this day. Feed-cycle rows use estimated 3-hour anchors "
    "at 00:00, 03:00, 06:00, 09:00, 12:00, 15:00, 18:00 and 21:00 local time."
)
PDF_IMPORTED_STATS_NOTE = (
    "Imported Owlet 10-minute average rows are labelled with * and excluded from "
    "second-level duration, episode, feed-cycle, and sleep-state statistics."
)
PDF_DISCLAIMER = (
    "Retrospective trend viewing only. This report is not a medical monitor "
    "and does not replace the official Owlet app or Base Station alarms."
)
PDF_GLANCE_FILL = (245, 242, 236)
PDF_GLANCE_LABEL_WIDTH_MM = 74
PDF_GLANCE_VALUE_WIDTH_MM = 112
PDF_CREDIBLE_WIDTHS = (18, 58, 14, 28, 34, 34)
PDF_LONG_DIP_WIDTHS = (18, 58, 14, 28, 20, 48)
PDF_FEED_TABLE_WIDTHS = (42, 36, 22, 24, 62)
PDF_FEED_SUMMARY_WIDTHS = (48, 28, 110)
PDF_FINDINGS_FONT_SIZE = 8
PDF_FINDINGS_LINE_MM = 3.8
PDF_BACKFILL_NOTICE = (
    "Imported Owlet history is present for this day. Those rows are 10-minute "
    "averages stored as one reading per minute, so per-second dip timing is "
    "not available for the imported periods."
)
PDF_ZERO_DIP_MESSAGE = "No dips below the O2 warning threshold were recorded on this day."
PDF_ZERO_SUMMARY_DIP_MESSAGE = "No dips >= 45s"
PDF_FILENAME_PREFIX = "owlet-o2-dips"
PDF_SUMMARY_FILENAME_PREFIX = "owlet-oxygen-dips-summary-45s"
PDF_O2_COLOR = (37, 99, 180)
PDF_HR_COLOR = (162, 28, 175)
PDF_MOVE_COLOR = (180, 120, 20)
PDF_O2_LABEL_COLOR = (22, 64, 128)
PDF_HR_LABEL_COLOR = (96, 16, 112)
PDF_MOVE_LABEL_COLOR = (112, 68, 8)
PDF_WARN_COLOR = (185, 28, 28)
PDF_CRITICAL_COLOR = (127, 29, 29)
PDF_O2_FLOOR = 70.0
PDF_O2_CEILING = 100.0
PDF_SCALE_PAD_FRACTION = 0.08
PDF_TIME_TICK_COUNT = 4
PDF_INTERVAL_VALUES_CAPTION = "Interval values at labeled times"
PDF_SLEEP_BAND_COLORS = {
    "15": (232, 224, 245),
    "8": (237, 233, 254),
    "1": (254, 243, 199),
    "0": (236, 232, 226),
}
PDF_SLEEP_LEGEND = (
    ("15", "Deep sleep"),
    ("8", "Light sleep"),
    ("1", "Awake"),
    ("0", "Inactive"),
)


def pdf_filename(
    day_iso: str,
    extracted_at: datetime | None = None,
    tz: tzinfo | None = None,
    *,
    min_duration_seconds: int = 0,
) -> str:
    prefix = (
        PDF_SUMMARY_FILENAME_PREFIX
        if min_duration_seconds >= SUMMARY_MIN_DURATION_SECONDS
        else PDF_FILENAME_PREFIX
    )
    if extracted_at is None or tz is None:
        return f"{prefix}-{day_iso}.pdf"
    stamp = extracted_at.astimezone(tz).strftime("%H%M%S")
    return f"{prefix}-{day_iso}-{stamp}.pdf"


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
    if dip.status == "interrupted_motion" or dip.ended_at_motion:
        return "ended at motion"
    return "unresolved"


def _hr_context(dip: RawOxygenDip) -> str:
    parts: list[str] = []
    if dip.heart_rate_at_lowest is not None:
        parts.append(f"{int(round(dip.heart_rate_at_lowest))} bpm")
    if dip.min_heart_rate is not None and dip.max_heart_rate is not None:
        parts.append(
            f"{int(round(dip.min_heart_rate))}-{int(round(dip.max_heart_rate))}"
        )
    return " ".join(parts) if parts else "-"


def _movement_context(dip: RawOxygenDip) -> str:
    if dip.peak_movement is None:
        peak = "-"
    else:
        peak = f"peak {dip.peak_movement:.0f}"
        if dip.elevated_movement_seconds:
            peak = f"{peak}, {dip.elevated_movement_seconds}s elevated"
        elif dip.movement_elevated:
            peak = f"{peak}, elevated"
        else:
            peak = f"{peak}, quiet"
    if dip.ended_at_motion:
        return f"{peak}, ended at motion"
    return peak


def _sleep_context(dip: RawOxygenDip) -> str:
    return dip.sleep_state_summary or "Unknown"


def _gap_text(dip: RawOxygenDip) -> str:
    if dip.gap_before_next_seconds is None:
        return "-"
    return f"{dip.gap_before_next_seconds}s"


def _ensure_space(pdf: _DipReportPDF, needed_mm: float) -> None:
    if pdf.get_y() + needed_mm > PDF_PAGE_BOTTOM_MM:
        pdf.add_page()


def _draw_kept_together_note(pdf: _DipReportPDF, text: str) -> None:
    pdf.set_font("Helvetica", size=8)
    pdf.set_text_color(70, 70, 70)
    needed = float(
        pdf.multi_cell(
            0,
            4,
            text,
            dry_run=True,
            output="HEIGHT",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        or 4
    )
    _ensure_space(pdf, needed + 1.0)
    pdf.multi_cell(
        0,
        4,
        text,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )


def _aware(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment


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


def _format_axis_value(label: str, value: float) -> str:
    if label == "O2 %":
        return f"{value:.0f}%"
    return f"{value:.0f}"


def _draw_trace(
    pdf: _DipReportPDF,
    readings: list[OwletReading],
    *,
    start: datetime,
    end: datetime,
    movement_source: str,
    o2_warn: int,
    tz: tzinfo,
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
    left = pdf.l_margin + PDF_EVENT_AXIS_LEFT_MM
    usable = PDF_TRACE_WIDTH_MM - PDF_EVENT_AXIS_LEFT_MM
    samples = _overlay_samples(window, movement_source)
    start_label = format_clock(start, tz)
    end_label = format_clock(end, tz)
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
        pdf.set_fill_color(252, 250, 246)
        pdf.rect(left, top, usable, PDF_EVENT_TRACE_HEIGHT_MM, style="DF")
        _draw_sleep_state_bands(
            pdf,
            samples,
            t0=t0,
            t1=t1,
            left=left,
            width=usable,
            top=top,
            height=PDF_EVENT_TRACE_HEIGHT_MM,
        )
        lo = 0.0
        hi = 1.0
        if values:
            lo = min(values) if floor is None else min(floor, min(values))
            hi = max(values) if ceiling is None else max(ceiling, max(values))
            if hi <= lo:
                hi = lo + 1
        if len(points) >= 2:
            _draw_polyline(
                pdf,
                points,
                t0=t0,
                t1=t1,
                left=left,
                width=usable,
                top=top,
                height=PDF_EVENT_TRACE_HEIGHT_MM,
                lo=lo,
                hi=hi,
                color=color,
            )
            if label == "O2 %":
                warn_y = _y_of(o2_warn, lo, hi, top, PDF_EVENT_TRACE_HEIGHT_MM)
                if top <= warn_y <= top + PDF_EVENT_TRACE_HEIGHT_MM:
                    pdf.set_draw_color(*PDF_WARN_COLOR)
                    pdf.set_line_width(0.2)
                    pdf.set_dash_pattern(dash=1, gap=1)
                    pdf.line(left, warn_y, left + usable, warn_y)
                    pdf.set_dash_pattern()
        shown_hi = max(values) if values else hi
        shown_lo = min(values) if values else lo
        pdf.set_font("Helvetica", size=6.5)
        pdf.set_text_color(*color)
        hi_label = _format_axis_value(label, shown_hi if values else hi)
        lo_label = _format_axis_value(label, shown_lo if values else lo)
        pdf.text(pdf.l_margin, top + 3.2, hi_label)
        if lo_label != hi_label:
            pdf.text(
                pdf.l_margin,
                top + PDF_EVENT_TRACE_HEIGHT_MM - 0.4,
                lo_label,
            )
        axis_y = top + PDF_EVENT_TRACE_HEIGHT_MM + 3.4
        pdf.set_font("Helvetica", size=6.5)
        pdf.set_text_color(80, 80, 80)
        pdf.text(left, axis_y, start_label)
        end_width = pdf.get_string_width(end_label)
        pdf.text(left + usable - end_width, axis_y, end_label)
        pdf.set_y(top + PDF_EVENT_TRACE_HEIGHT_MM + PDF_EVENT_AXIS_BOTTOM_MM)


def choose_overlay_label_indexes(
    sample_count: int,
    nadir_index: int | None,
    *,
    min_count: int = PDF_INTERVAL_LABEL_MIN_COUNT,
    max_count: int = PDF_INTERVAL_LABEL_MAX_COUNT,
) -> list[int]:
    """Pick evenly spaced sample indexes, always keeping ends and the O2 nadir."""
    if sample_count <= 0:
        return []
    if sample_count <= max_count:
        indexes = list(range(sample_count))
    else:
        target = max(min_count, min(max_count, sample_count))
        indexes = sorted({
            round(step * (sample_count - 1) / (target - 1))
            for step in range(target)
        })
    if nadir_index is None or nadir_index < 0 or nadir_index >= sample_count:
        return indexes
    if nadir_index in indexes:
        return indexes
    interior = [index for index in indexes if index not in (0, sample_count - 1)]
    if len(indexes) >= max_count and interior:
        nearest = min(interior, key=lambda index: abs(index - nadir_index))
        indexes.remove(nearest)
    indexes.append(nadir_index)
    return sorted(set(indexes))


def thin_overlay_label_indexes(
    indexes: list[int],
    sample_times: list[float],
    *,
    t0: float,
    t1: float,
    width_mm: float,
    nadir_index: int | None,
    min_gap_mm: float = PDF_MIN_TICK_GAP_MM,
) -> list[int]:
    """Drop interior labels that would collide, while keeping ends and the nadir."""
    if len(indexes) <= 2:
        return indexes
    span = max(t1 - t0, 1)

    def x_of(index: int) -> float:
        return ((sample_times[index] - t0) / span) * width_mm

    kept = [indexes[0]]
    for index in indexes[1:-1]:
        if x_of(index) - x_of(kept[-1]) >= min_gap_mm:
            kept.append(index)
    last = indexes[-1]
    while len(kept) > 1 and x_of(last) - x_of(kept[-1]) < min_gap_mm:
        dropped = kept.pop()
        if nadir_index is not None and dropped == nadir_index:
            kept.append(dropped)
            break
    if nadir_index is not None and nadir_index not in kept and nadir_index not in (indexes[0], last):
        kept.append(nadir_index)
        kept.sort()
    kept.append(last)
    return kept


def _overlay_samples(
    window: list[OwletReading],
    movement_source: str,
) -> list[dict[str, float | str | None]]:
    samples: list[dict[str, float | str | None]] = []
    for row in window:
        oxygen = None if row.oxygen_saturation is None else float(row.oxygen_saturation)
        heart_rate = None if row.heart_rate is None else float(row.heart_rate)
        movement = movement_value(row, movement_source)
        if oxygen is not None and oxygen <= 0:
            oxygen = None
        if heart_rate is not None and heart_rate <= 0:
            heart_rate = None
        if oxygen is None and heart_rate is None and movement is None:
            continue
        state = normalized_sleep_state(row)
        samples.append({
            "t": _aware(row.recorded_at).timestamp(),
            "o2": oxygen,
            "hr": heart_rate,
            "mv": None if movement is None else float(movement),
            "sleep_state": state,
            "sleep_state_label": sleep_state_display_label(state),
        })
    return samples


def _draw_sleep_state_bands(
    pdf: _DipReportPDF,
    samples: list[dict[str, float | str | None]],
    *,
    t0: float,
    t1: float,
    left: float,
    width: float,
    top: float,
    height: float,
) -> None:
    if not samples:
        return
    span = max(t1 - t0, 1)

    def x_of(stamp: float) -> float:
        return left + ((stamp - t0) / span) * width

    for index, sample in enumerate(samples):
        state = sample.get("sleep_state")
        color = PDF_SLEEP_BAND_COLORS.get(str(state) if state is not None else "")
        if color is None:
            continue
        start_t = float(sample["t"])
        if index + 1 < len(samples):
            end_t = float(samples[index + 1]["t"])
        else:
            end_t = t1
        band_left = x_of(start_t)
        band_right = x_of(end_t)
        band_width = max(0.4, band_right - band_left)
        pdf.set_fill_color(*color)
        pdf.rect(band_left, top, band_width, height, style="F")


def _nadir_sample_index(
    samples: list[dict[str, float | None]],
    lowest_oxygen_at: datetime,
) -> int | None:
    if not samples:
        return None
    target = _aware(lowest_oxygen_at).timestamp()
    return min(range(len(samples)), key=lambda index: abs(float(samples[index]["t"]) - target))


def _format_overlay_o2(value: float | None) -> str:
    return "-" if value is None else f"{value:.1f}"


def _format_overlay_int(value: float | None) -> str:
    return "-" if value is None else f"{value:.0f}"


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


def _o2_axis_bounds(values: list[float]) -> tuple[float, float]:
    lo = min(values) if values else float(PDF_O2_AXIS_FLOOR)
    hi = max(values) if values else float(PDF_O2_AXIS_CEILING)
    major = float(O2_AXIS_MAJOR_STEP_PERCENT)
    snapped_lo = max(PDF_O2_AXIS_FLOOR, major * int(lo // major))
    snapped_hi = min(PDF_O2_AXIS_CEILING, major * int((hi + major - 0.001) // major))
    if snapped_hi <= snapped_lo:
        snapped_hi = min(PDF_O2_AXIS_CEILING, snapped_lo + major)
    return float(snapped_lo), float(snapped_hi)


def _choose_axis_step(span: float, steps: tuple[float, ...], max_labels: int) -> float:
    safe_span = max(span, steps[0])
    for step in steps:
        label_count = int(round(safe_span / step)) + 1
        if label_count <= max_labels:
            return float(step)
    return float(steps[-1])


def nice_hr_axis(values: list[float]) -> tuple[float, float, float]:
    """Pad heart rate to round bounds and pick a 5 or 10 bpm step."""
    samples = values or [0.0, 1.0]
    lo = min(samples)
    hi = max(samples)
    pad = max(float(PDF_HR_AXIS_PAD_BPM), (hi - lo) * PDF_SCALE_PAD_FRACTION)
    raw_lo = max(0.0, lo - pad)
    raw_hi = hi + pad
    steps = (
        float(PDF_HR_AXIS_STEP_BPM),
        float(PDF_HR_AXIS_WIDE_STEP_BPM),
        float(PDF_HR_AXIS_WIDER_STEP_BPM),
    )
    step = _choose_axis_step(raw_hi - raw_lo, steps, PDF_AXIS_TARGET_MAX_LABELS)
    axis_lo = step * math.floor(raw_lo / step)
    axis_hi = step * math.ceil(raw_hi / step)
    if axis_hi <= axis_lo:
        axis_hi = axis_lo + step
    return float(axis_lo), float(axis_hi), float(step)


def nice_movement_axis(values: list[float]) -> tuple[float, float, float]:
    """Movement axis starts at 0 and uses a whole-number step."""
    hi = max(values) if values else 0.0
    pad = max(float(PDF_MOVE_AXIS_PAD), hi * PDF_SCALE_PAD_FRACTION)
    raw_hi = max(hi + pad, float(PDF_MOVE_AXIS_STEPS[0]))
    step = _choose_axis_step(raw_hi, tuple(float(item) for item in PDF_MOVE_AXIS_STEPS), PDF_AXIS_TARGET_MAX_LABELS)
    axis_hi = step * math.ceil(raw_hi / step)
    if axis_hi <= 0:
        axis_hi = step
    return 0.0, float(axis_hi), float(step)


def _step_values(lo: float, hi: float, step: float) -> list[float]:
    if step <= 0 or hi < lo:
        return []
    start = step * int((lo + step - 1e-9) // step) if lo > 0 else 0.0
    if start < lo:
        start += step
    values: list[float] = []
    current = start
    while current <= hi + 1e-9:
        values.append(round(current, 6))
        current += step
    return values


def _draw_rotated_time_label(
    pdf: _DipReportPDF, x: float, y: float, label: str
) -> None:
    with pdf.rotation(PDF_TIME_SHORT_LABEL_ROTATION_DEG, x, y):
        pdf.text(x, y, label)


def _o2_axis_label_step(o2_lo: float, o2_hi: float, height: float) -> float:
    span = max(o2_hi - o2_lo, 1.0)
    one_percent_gap = height / span
    if one_percent_gap >= PDF_O2_LABEL_MIN_GAP_MM:
        return float(PDF_O2_LABEL_STEP_PERCENT)
    return float(PDF_O2_LABEL_CROWDED_STEP_PERCENT)


def _draw_legend_line(
    pdf: _DipReportPDF,
    x: float,
    y: float,
    color: tuple[int, int, int],
    *,
    dashed: bool = False,
) -> None:
    pdf.set_draw_color(*color)
    pdf.set_line_width(0.7)
    if dashed:
        pdf.set_dash_pattern(dash=1.0, gap=0.8)
    pdf.line(x, y, x + PDF_LEGEND_SWATCH_WIDTH_MM, y)
    pdf.set_dash_pattern()
    pdf.set_line_width(0.2)


def _overlay_legend_items(
    *,
    o2_warn: int,
    o2_critical: int,
    movement_source: str,
    move_lo: float,
    move_hi: float,
) -> tuple[tuple[tuple[int, int, int], bool, str], ...]:
    return (
        (PDF_O2_COLOR, False, "O2 %"),
        (PDF_HR_COLOR, False, "Heart rate"),
        (
            PDF_MOVE_COLOR,
            False,
            f"Movement {movement_source} {move_lo:.0f}-{move_hi:.0f}",
        ),
        (PDF_WARN_COLOR, True, f"{o2_warn}% warning"),
        (PDF_CRITICAL_COLOR, True, f"{o2_critical}% critical"),
        (PDF_MOVE_COLOR, True, f"movement {MOVEMENT_ARTIFACT_THRESHOLD}"),
    )


def _overlay_legend_row_count(
    pdf: _DipReportPDF,
    items: tuple[tuple[tuple[int, int, int], bool, str], ...],
) -> int:
    pdf.set_font("Helvetica", size=PDF_LEGEND_FONT_SIZE)
    rows = 1
    x = pdf.l_margin
    right = pdf.w - pdf.r_margin
    for _color, _dashed, label in items:
        label_width = pdf.get_string_width(label)
        item_width = PDF_LEGEND_SWATCH_WIDTH_MM + PDF_LEGEND_SWATCH_GAP_MM + label_width
        if x > pdf.l_margin and x + item_width > right:
            rows += 1
            x = pdf.l_margin
        x += item_width + PDF_LEGEND_ITEM_GAP_MM
    return rows


def _overlay_legend_height(
    pdf: _DipReportPDF,
    *,
    o2_warn: int,
    o2_critical: int,
    movement_source: str,
    move_lo: float,
    move_hi: float,
) -> float:
    items = _overlay_legend_items(
        o2_warn=o2_warn,
        o2_critical=o2_critical,
        movement_source=movement_source,
        move_lo=move_lo,
        move_hi=move_hi,
    )
    row_count = _overlay_legend_row_count(pdf, items)
    return (
        PDF_LEGEND_TOP_GAP_MM
        + (row_count - 1) * PDF_LEGEND_ROW_MM
        + PDF_LEGEND_AFTER_ROW_MM
        + PDF_SLEEP_LEGEND_AFTER_MM
    )


def _draw_overlay_legend(
    pdf: _DipReportPDF,
    *,
    o2_warn: int,
    o2_critical: int,
    movement_source: str,
    move_lo: float,
    move_hi: float,
) -> None:
    pdf.set_font("Helvetica", size=PDF_LEGEND_FONT_SIZE)
    pdf.set_text_color(*PDF_LEGEND_TEXT_COLOR)
    items = _overlay_legend_items(
        o2_warn=o2_warn,
        o2_critical=o2_critical,
        movement_source=movement_source,
        move_lo=move_lo,
        move_hi=move_hi,
    )
    row_y = pdf.get_y() + PDF_LEGEND_TOP_GAP_MM
    x = pdf.l_margin
    right = pdf.w - pdf.r_margin
    for color, dashed, label in items:
        label_width = pdf.get_string_width(label)
        item_width = PDF_LEGEND_SWATCH_WIDTH_MM + PDF_LEGEND_SWATCH_GAP_MM + label_width
        if x > pdf.l_margin and x + item_width > right:
            row_y += PDF_LEGEND_ROW_MM
            x = pdf.l_margin
        _draw_legend_line(pdf, x, row_y, color, dashed=dashed)
        pdf.set_text_color(*PDF_LEGEND_TEXT_COLOR)
        pdf.text(x + PDF_LEGEND_SWATCH_WIDTH_MM + PDF_LEGEND_SWATCH_GAP_MM, row_y + 0.8, label)
        x += item_width + PDF_LEGEND_ITEM_GAP_MM
    pdf.set_y(row_y + PDF_LEGEND_AFTER_ROW_MM)
    pdf.set_font("Helvetica", size=PDF_SLEEP_LEGEND_FONT_SIZE)
    pdf.set_text_color(*PDF_LEGEND_TEXT_COLOR)
    pdf.cell(PDF_SLEEP_LEGEND_LABEL_WIDTH_MM, PDF_SLEEP_LEGEND_ROW_MM, "Sleep:")
    for state, label in PDF_SLEEP_LEGEND:
        pdf.set_fill_color(*PDF_SLEEP_BAND_COLORS[state])
        pdf.rect(
            pdf.get_x(),
            pdf.get_y() + 0.6,
            PDF_SLEEP_LEGEND_SWATCH_MM,
            2.4,
            style="F",
        )
        pdf.set_x(pdf.get_x() + PDF_SLEEP_LEGEND_SWATCH_GAP_MM)
        pdf.cell(
            pdf.get_string_width(label) + PDF_SLEEP_LEGEND_TEXT_GAP_MM,
            PDF_SLEEP_LEGEND_ROW_MM,
            label,
        )
    pdf.ln(PDF_SLEEP_LEGEND_AFTER_MM)


def _draw_overlay_grid(
    pdf: _DipReportPDF,
    *,
    left: float,
    top: float,
    width: float,
    height: float,
    t0: float,
    t1: float,
    o2_lo: float,
    o2_hi: float,
    tz: tzinfo,
) -> None:
    span = max(t1 - t0, 1)
    start = datetime.fromtimestamp(t0, tz=UTC)
    end = datetime.fromtimestamp(t1, tz=UTC)
    for tick in iter_aligned_ticks(start, end, tz, EPISODE_GRAPH_GRID_SECONDS):
        stamp = tick.timestamp()
        x = left + ((stamp - t0) / span) * width
        major = is_full_clock_tick(tick, tz)
        pdf.set_line_width(PDF_GRID_MAJOR_LINE_WIDTH if major else PDF_GRID_MINOR_LINE_WIDTH)
        pdf.set_draw_color(*(PDF_GRID_MAJOR_COLOR if major else PDF_GRID_MINOR_COLOR))
        pdf.line(x, top, x, top + height)
    for value in _step_values(o2_lo, o2_hi, float(O2_AXIS_MINOR_STEP_PERCENT)):
        y = _y_of(value, o2_lo, o2_hi, top, height)
        major = abs(value % O2_AXIS_MAJOR_STEP_PERCENT) < 0.001
        pdf.set_line_width(PDF_GRID_MAJOR_LINE_WIDTH if major else PDF_GRID_MINOR_LINE_WIDTH)
        pdf.set_draw_color(*(PDF_GRID_MAJOR_COLOR if major else PDF_GRID_MINOR_COLOR))
        pdf.line(left, y, left + width, y)
    pdf.set_line_width(0.2)


def _overlay_window_readings(
    readings: list[OwletReading],
    dip: RawOxygenDip,
    tz: tzinfo,
) -> tuple[datetime, datetime, int, list[OwletReading]]:
    start, end, window_seconds = episode_graph_window(dip, tz)
    window = [
        row
        for row in readings
        if start <= _aware(row.recorded_at) <= end and not is_offline_reading(row)
    ]
    return start, end, window_seconds, window


def _overlay_plot_width_mm() -> float:
    return PDF_TRACE_WIDTH_MM - PDF_AXIS_LEFT_GUTTER_MM - PDF_AXIS_RIGHT_GUTTER_MM


def _multi_cell_height(
    pdf: _DipReportPDF,
    text: str,
    line_height_mm: float,
) -> float:
    cleaned = _pdf_safe(text).strip()
    if not cleaned:
        return 0.0
    pdf.set_x(pdf.l_margin)
    return float(
        pdf.multi_cell(
            0,
            line_height_mm,
            cleaned,
            dry_run=True,
            output="HEIGHT",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        or line_height_mm
    )


def _compact_overlay_height(
    pdf: _DipReportPDF,
    readings: list[OwletReading],
    dip: RawOxygenDip,
    *,
    tz: tzinfo,
    movement_source: str,
    o2_warn: int,
    o2_critical: int,
) -> float:
    start, end, window_seconds, window = _overlay_window_readings(readings, dip, tz)
    if len(window) < 2:
        return COMPACT_GRAPH_EMPTY_OVERLAY_LINE_MM
    _mv_pts, mv_vals = _collect_series(
        window, lambda row: movement_value(row, movement_source), allow_zero=True
    )
    left = pdf.l_margin + PDF_AXIS_LEFT_GUTTER_MM
    width = _overlay_plot_width_mm()
    pdf.set_font("Helvetica", size=PDF_TIME_SHORT_LABEL_FONT_SIZE)
    short_label_width = pdf.get_string_width(":05")
    pdf.set_font("Helvetica", "B", PDF_TIME_FULL_LABEL_FONT_SIZE)
    full_label_width = pdf.get_string_width("00:00:00")
    t0 = start.timestamp()
    t1 = max(end.timestamp(), t0 + 1)
    window_start = datetime.fromtimestamp(t0, tz=UTC)
    window_end = datetime.fromtimestamp(t1, tz=UTC)
    _label_step, rotate_short_labels, _time_labels = plan_episode_time_labels(
        window_start,
        window_end,
        tz,
        window_seconds=window_seconds,
        plot_left_mm=left,
        plot_width_mm=width,
        short_label_width_mm=short_label_width,
        full_label_width_mm=full_label_width,
    )
    label_row = (
        PDF_TIME_AXIS_ROTATED_LABEL_ROW_MM
        if rotate_short_labels
        else PDF_TIME_AXIS_LABEL_ROW_MM
    )
    move_lo = min(mv_vals) if mv_vals else 0
    move_hi = max(mv_vals) if mv_vals else 0
    return (
        PDF_OVERLAY_TOP_PAD_MM
        + COMPACT_CHART_HEIGHT_MM
        + COMPACT_GRAPH_AFTER_PLOT_GAP_MM
        + label_row
        + COMPACT_GRAPH_CAPTION_LINE_MM
        + _overlay_legend_height(
            pdf,
            o2_warn=o2_warn,
            o2_critical=o2_critical,
            movement_source=movement_source,
            move_lo=float(move_lo),
            move_hi=float(move_hi),
        )
        + COMPACT_GRAPH_STATS_LINE_MM
    )


def _compact_graph_block_height(
    pdf: _DipReportPDF,
    *,
    header: str,
    suspect_text: str,
    note_text: str,
    dip: RawOxygenDip,
    readings: list[OwletReading],
    tz: tzinfo,
    movement_source: str,
    o2_warn: int,
    o2_critical: int,
) -> float:
    pdf.set_font("Helvetica", "B", COMPACT_GRAPH_HEADER_FONT_SIZE)
    height = _multi_cell_height(pdf, header, COMPACT_GRAPH_HEADER_LINE_MM)
    if suspect_text.strip():
        pdf.set_font("Helvetica", "B", PDF_TABLE_FONT_SIZE)
        height += _multi_cell_height(
            pdf, suspect_text, COMPACT_GRAPH_NOTE_LINE_MM
        )
    if note_text.strip():
        pdf.set_font("Helvetica", "I", PDF_TABLE_FONT_SIZE)
        height += _multi_cell_height(
            pdf, PDF_NOTE_PREFIX + note_text, COMPACT_GRAPH_NOTE_LINE_MM
        )
    height += _compact_overlay_height(
        pdf,
        readings,
        dip,
        tz=tz,
        movement_source=movement_source,
        o2_warn=o2_warn,
        o2_critical=o2_critical,
    )
    height += COMPACT_GRAPH_BLOCK_GAP_MM + COMPACT_GRAPH_BLOCK_PAD_MM
    return height


def _compact_graph_header(
    heading_noun: str,
    index: int,
    dip: RawOxygenDip,
    tz: tzinfo,
    o2_warn: int,
) -> str:
    return (
        f"{heading_noun} {index}: {format_clock(dip.start_at, tz)}  "
        f"{format_stretch_length_label(dip, warn=o2_warn)}  "
        f"lowest O2 {dip.lowest_oxygen:.1f}%  "
        f"{_sleep_context(dip)}"
    )


def _overlay_dip_for_graph(dip: RawOxygenDip) -> RawOxygenDip:
    return overlay_dip_for_stretch(dip) if hasattr(dip, "member_dips") else dip


def draw_dip_overlay_chart(
    pdf: _DipReportPDF,
    readings: list[OwletReading],
    dip: RawOxygenDip,
    *,
    tz: tzinfo,
    movement_source: str,
    o2_warn: int,
    o2_critical: int,
    compact: bool = False,
    show_legend: bool = True,
) -> tuple[datetime, datetime]:
    """Draw one compact overlay of O2, HR, and movement for a single raw dip."""
    start, end, window_seconds, window = _overlay_window_readings(readings, dip, tz)
    if not compact:
        pdf.set_font("Helvetica", size=7.5)
        pdf.set_text_color(50, 50, 50)
        pdf.multi_cell(
            0,
            4,
            f"Trace window {format_clock(start, tz)} - {format_clock(end, tz)}  "
            f"({window_seconds // 60}-min window)",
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
    o2_lo, o2_hi = _o2_axis_bounds(o2_scale_values)
    hr_lo, hr_hi, hr_step = nice_hr_axis(hr_vals)
    mv_lo, mv_hi, mv_step = nice_movement_axis(mv_vals)

    samples = _overlay_samples(window, movement_source)
    nadir_index = _nadir_sample_index(samples, dip.lowest_oxygen_at)
    left = pdf.l_margin + PDF_AXIS_LEFT_GUTTER_MM
    width = _overlay_plot_width_mm()
    t0 = start.timestamp()
    t1 = max(end.timestamp(), t0 + 1)
    span = max(t1 - t0, 1)

    def x_of(stamp: float) -> float:
        return left + ((stamp - t0) / span) * width

    if compact:
        label_indexes = [0]
        if nadir_index is not None and nadir_index not in (0, len(samples) - 1):
            nadir_x = x_of(float(samples[nadir_index]["t"]))
            start_x = x_of(float(samples[0]["t"]))
            end_x = x_of(float(samples[-1]["t"]))
            if (
                abs(nadir_x - start_x) >= COMPACT_LABEL_MIN_GAP_MM
                and abs(nadir_x - end_x) >= COMPACT_LABEL_MIN_GAP_MM
            ):
                label_indexes.append(nadir_index)
        if len(samples) > 1:
            label_indexes.append(len(samples) - 1)
        label_indexes = sorted(set(label_indexes))
        pdf.ln(PDF_OVERLAY_TOP_PAD_MM)
    else:
        pdf.ln(PDF_OVERLAY_TOP_PAD_MM)
        label_indexes = thin_overlay_label_indexes(
            choose_overlay_label_indexes(len(samples), nadir_index),
            [float(sample["t"]) for sample in samples],
            t0=t0,
            t1=t1,
            width_mm=width,
            nadir_index=nadir_index,
        )
    top = pdf.get_y()
    height = COMPACT_CHART_HEIGHT_MM if compact else PDF_DIP_CHART_HEIGHT_MM
    pdf.set_draw_color(210, 210, 210)
    pdf.set_fill_color(252, 250, 246)
    pdf.rect(left, top, width, height, style="DF")
    _draw_sleep_state_bands(
        pdf, samples, t0=t0, t1=t1, left=left, width=width, top=top, height=height
    )

    _draw_overlay_grid(
        pdf,
        left=left,
        top=top,
        width=width,
        height=height,
        t0=t0,
        t1=t1,
        o2_lo=o2_lo,
        o2_hi=o2_hi,
        tz=tz,
    )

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
            pdf.set_font("Helvetica", size=6)
            pdf.set_text_color(*color)
            label = f"{threshold}%"
            label_width = pdf.get_string_width(label)
            below_line = threshold == o2_critical
            label_y = y + 2.6 if below_line else y - 0.6
            if label_y < top + 2.0:
                label_y = y + 2.6
            if label_y > top + height - 0.2:
                label_y = y - 0.6
            pdf.set_fill_color(252, 250, 246)
            pdf.rect(left + 0.6, label_y - 2.1, label_width + 1.2, 2.5, style="F")
            pdf.set_text_color(*color)
            pdf.text(left + 1.0, label_y, label)

    if mv_lo <= MOVEMENT_ARTIFACT_THRESHOLD <= mv_hi:
        motion_y = _y_of(float(MOVEMENT_ARTIFACT_THRESHOLD), mv_lo, mv_hi, top, height)
        pdf.set_draw_color(*PDF_MOVE_COLOR)
        pdf.set_line_width(0.2)
        pdf.set_dash_pattern(dash=0.8, gap=1.1)
        pdf.line(left, motion_y, left + width, motion_y)
        pdf.set_dash_pattern()

    for index in label_indexes:
        sample = samples[index]
        marker_x = x_of(float(sample["t"]))
        for key, lo, hi, color in (
            ("mv", mv_lo, mv_hi, PDF_MOVE_COLOR),
            ("hr", hr_lo, hr_hi, PDF_HR_COLOR),
            ("o2", o2_lo, o2_hi, PDF_O2_COLOR),
        ):
            value = sample[key]
            if value is None:
                continue
            pdf.set_fill_color(*color)
            pdf.circle(marker_x, _y_of(float(value), lo, hi, top, height), PDF_MARKER_RADIUS_MM, style="F")

    pdf.set_font("Helvetica", size=6)
    o2_title = "O2 %"
    o2_title_width = pdf.get_string_width(o2_title)
    pdf.set_text_color(*PDF_O2_LABEL_COLOR)
    pdf.text(
        left - PDF_AXIS_TICK_MARK_MM - PDF_AXIS_LABEL_GAP_MM - o2_title_width,
        top - PDF_AXIS_TITLE_ABOVE_MM,
        o2_title,
    )
    last_o2_label_y = -100.0
    o2_label_step = _o2_axis_label_step(o2_lo, o2_hi, height)
    o2_label_gap = 2.0 if o2_label_step <= 1.0 else 2.4
    pdf.set_draw_color(*PDF_O2_LABEL_COLOR)
    pdf.set_line_width(0.2)
    for value in _step_values(o2_lo, o2_hi, o2_label_step):
        tick_y = _y_of(value, o2_lo, o2_hi, top, height)
        pdf.line(left - PDF_AXIS_TICK_MARK_MM, tick_y, left, tick_y)
        label_y = tick_y + 1.1
        if abs(label_y - last_o2_label_y) < o2_label_gap:
            continue
        label = f"{value:.0f}"
        pdf.text(
            left - PDF_AXIS_TICK_MARK_MM - PDF_AXIS_LABEL_GAP_MM - pdf.get_string_width(label),
            label_y,
            label,
        )
        last_o2_label_y = label_y
    hr_ticks = _step_values(hr_lo, hr_hi, hr_step)
    if not hr_ticks:
        hr_ticks = [hr_lo, hr_hi]
    hr_label_x = left + width + PDF_AXIS_TICK_MARK_MM + PDF_AXIS_LABEL_GAP_MM
    pdf.set_text_color(*PDF_HR_LABEL_COLOR)
    pdf.text(hr_label_x, top - PDF_AXIS_TITLE_ABOVE_MM, "HR")
    last_hr_label_y = -100.0
    pdf.set_draw_color(*PDF_HR_LABEL_COLOR)
    for value in hr_ticks:
        tick_y = _y_of(value, hr_lo, hr_hi, top, height)
        pdf.line(left + width, tick_y, left + width + PDF_AXIS_TICK_MARK_MM, tick_y)
        label_y = tick_y + 1.1
        if abs(label_y - last_hr_label_y) < PDF_AXIS_LABEL_MIN_GAP_MM:
            continue
        pdf.text(hr_label_x, label_y, f"{value:.0f}")
        last_hr_label_y = label_y
    mv_ticks = _step_values(mv_lo, mv_hi, mv_step)
    if not mv_ticks:
        mv_ticks = [mv_lo, mv_hi]
    mv_tick_x = hr_label_x + PDF_RIGHT_HR_COLUMN_WIDTH_MM + PDF_RIGHT_COLUMN_GAP_MM
    mv_label_x = mv_tick_x + PDF_AXIS_TICK_MARK_MM + PDF_AXIS_LABEL_GAP_MM
    pdf.set_text_color(*PDF_MOVE_LABEL_COLOR)
    pdf.text(mv_label_x, top - PDF_AXIS_TITLE_ABOVE_MM, "Mv")
    last_mv_label_y = -100.0
    pdf.set_draw_color(*PDF_MOVE_LABEL_COLOR)
    for value in mv_ticks:
        tick_y = _y_of(value, mv_lo, mv_hi, top, height)
        pdf.line(mv_tick_x, tick_y, mv_tick_x + PDF_AXIS_TICK_MARK_MM, tick_y)
        label_y = tick_y + 1.1
        if abs(label_y - last_mv_label_y) < PDF_AXIS_LABEL_MIN_GAP_MM:
            continue
        pdf.text(mv_label_x, label_y, f"{value:.0f}")
        last_mv_label_y = label_y

    pdf.set_y(top + height + COMPACT_GRAPH_AFTER_PLOT_GAP_MM)
    tick_y = pdf.get_y()
    pdf.set_font("Helvetica", size=PDF_TIME_SHORT_LABEL_FONT_SIZE)
    short_label_width = pdf.get_string_width(":05")
    pdf.set_font("Helvetica", "B", PDF_TIME_FULL_LABEL_FONT_SIZE)
    full_label_width = pdf.get_string_width("00:00:00")
    window_start = datetime.fromtimestamp(t0, tz=UTC)
    window_end = datetime.fromtimestamp(t1, tz=UTC)
    label_step, rotate_short_labels, time_labels = plan_episode_time_labels(
        window_start,
        window_end,
        tz,
        window_seconds=window_seconds,
        plot_left_mm=left,
        plot_width_mm=width,
        short_label_width_mm=short_label_width,
        full_label_width_mm=full_label_width,
    )
    for tick in iter_aligned_ticks(window_start, window_end, tz, EPISODE_GRAPH_GRID_SECONDS):
        x = x_of(tick.timestamp())
        major = is_full_clock_tick(tick, tz)
        pdf.set_draw_color(*PDF_TICK_COLOR)
        pdf.line(x, top + height, x, top + height + (1.6 if major else 0.9))
    for item in time_labels:
        if item.full_clock:
            pdf.set_font("Helvetica", "B", PDF_TIME_FULL_LABEL_FONT_SIZE)
            pdf.set_text_color(35, 35, 35)
            pdf.text(item.x0_mm, tick_y + 3.2, item.label)
        else:
            pdf.set_font("Helvetica", size=PDF_TIME_SHORT_LABEL_FONT_SIZE)
            pdf.set_text_color(*PDF_TIME_SHORT_LABEL_COLOR)
            if item.rotated:
                _draw_rotated_time_label(pdf, item.x_mm, tick_y + 4.2, item.label)
            else:
                pdf.text(item.x0_mm, tick_y + 3.0, item.label)
    label_row = (
        PDF_TIME_AXIS_ROTATED_LABEL_ROW_MM
        if rotate_short_labels
        else PDF_TIME_AXIS_LABEL_ROW_MM
    )
    pdf.set_y(tick_y + label_row)
    pdf.set_font("Helvetica", size=COMPACT_GRAPH_CAPTION_FONT_SIZE)
    pdf.set_text_color(80, 80, 80)
    zone = "SAST" if getattr(tz, "key", "") == "Africa/Johannesburg" else timezone_label(tz)
    pdf.cell(
        0,
        COMPACT_GRAPH_CAPTION_LINE_MM,
        format_episode_time_caption(zone, window_seconds, label_step),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )

    if not compact:
        pdf.set_font("Helvetica", size=6.5)
        pdf.set_text_color(70, 70, 70)
        pdf.cell(0, 3.4, PDF_INTERVAL_VALUES_CAPTION, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        strip_top = pdf.get_y()
        value_rows = (
            ("O2", PDF_O2_COLOR, [_format_overlay_o2(samples[index]["o2"]) for index in label_indexes]),
            ("HR", PDF_HR_COLOR, [_format_overlay_int(samples[index]["hr"]) for index in label_indexes]),
            ("Mv", PDF_MOVE_COLOR, [_format_overlay_int(samples[index]["mv"]) for index in label_indexes]),
        )
        for row_offset, (row_label, color, values) in enumerate(value_rows):
            row_y = strip_top + row_offset * PDF_VALUE_STRIP_ROW_MM
            pdf.set_text_color(*color)
            pdf.text(pdf.l_margin, row_y + 2.6, row_label)
            for index, value in zip(label_indexes, values, strict=True):
                marker_x = x_of(float(samples[index]["t"]))
                text_width = pdf.get_string_width(value)
                text_x = min(max(marker_x - text_width / 2, left), left + width - text_width)
                pdf.text(text_x, row_y + 2.6, value)
        pdf.set_y(strip_top + PDF_VALUE_STRIP_ROW_MM * len(value_rows) + 0.6)

    if show_legend:
        move_lo = min(mv_vals) if mv_vals else 0
        move_hi = max(mv_vals) if mv_vals else 0
        _draw_overlay_legend(
            pdf,
            o2_warn=o2_warn,
            o2_critical=o2_critical,
            movement_source=movement_source,
            move_lo=float(move_lo),
            move_hi=float(move_hi),
        )

    lowest = (
        f"lowest O2 {dip.lowest_oxygen:.1f}% at {format_clock(dip.lowest_oxygen_at, tz)}"
    )
    hr_note = (
        f"heart rate {int(round(dip.heart_rate_at_lowest))} bpm at lowest O2"
        if dip.heart_rate_at_lowest is not None
        else "heart rate -"
    )
    move_note = (
        "movement -" if dip.peak_movement is None else f"peak movement {dip.peak_movement:.0f}"
    )
    pdf.set_text_color(40, 40, 40)
    pdf.cell(
        0,
        COMPACT_GRAPH_STATS_LINE_MM,
        f"{lowest}   {hr_note}   {move_note}",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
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
    motion_note = "  motion-trimmed" if dip.ended_at_motion else ""
    recovery_note = (
        f"  {LABEL_TIME_TO_RECOVER.lower()} {dip.recovery_seconds}s"
        if dip.recovery_seconds is not None
        else ""
    )
    return (
        f"{start}  recovered {recovery}  {format_stretch_length_label(dip, warn=o2_warn)}  "
        f"lowest {dip.lowest_oxygen:.1f}%  "
        f"{dip.seconds_below_critical}s below critical  "
        f"{LABEL_HEART_RATE_AT_LOWEST.lower()} {_hr_context(dip)}  "
        f"{LABEL_TIME_SINCE_PREVIOUS_DIP.lower()} {_gap_text(dip)}  "
        f"{_movement_context(dip)}  "
        f"{_sleep_context(dip)}{recovery_note}{motion_note}"
    )


def _wrap_cell_lines(pdf: _DipReportPDF, text: str, width: float) -> list[str]:
    usable = max(4.0, width - 2 * PDF_TABLE_CELL_PAD_MM)
    words = str(text).replace("\n", " ").split()
    if not words:
        return [""]
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        trial = f"{current} {word}"
        if pdf.get_string_width(trial) <= usable:
            current = trial
        else:
            lines.append(current)
            current = word
    lines.append(current)
    clipped: list[str] = []
    for line in lines:
        if pdf.get_string_width(line) <= usable:
            clipped.append(line)
            continue
        piece = ""
        for char in line:
            trial = piece + char
            if pdf.get_string_width(trial) <= usable:
                piece = trial
            else:
                if piece:
                    clipped.append(piece)
                piece = char
        if piece:
            clipped.append(piece)
    return clipped or [""]


def _pdf_safe(text: str) -> str:
    return str(text).encode("latin-1", "replace").decode("latin-1")


def _feed_moment(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return value if value.tzinfo is not None else value.replace(tzinfo=UTC)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else moment.replace(tzinfo=UTC)


def _feed_method_label(event: dict[str, Any]) -> str:
    method = str(event.get("method") or "").strip().lower()
    amount = format_feed_event_amount(event)
    if method == "nursing" and amount:
        return "nursing + bottle top-up"
    if method in {"nursing", "bottle", "solids"}:
        return method
    return method or "feed"


def _feed_session_groups(
    feeds: list[dict[str, Any]],
) -> list[list[dict[str, Any]]]:
    from app.feed_window import group_feed_sessions

    return group_feed_sessions(feeds)


def _logged_feed_table_rows(
    feeds: list[dict[str, Any]],
    tz: tzinfo,
) -> list[tuple[str, str, str, str, str]]:
    rows: list[tuple[str, str, str, str, str]] = []
    for group in _feed_session_groups(feeds):
        first = group[0]
        last = group[-1]
        if len(group) == 1:
            window_label = format_feed_window_label(first, tz) or "-"
        else:
            start_label = format_feed_window_label(first, tz) or "-"
            end_label = format_feed_window_label(last, tz) or "-"
            window_label = f"{start_label}; {PDF_FEED_SESSION_TOPUP_LABEL} {end_label}"
        methods = [_feed_method_label(event) for event in group]
        if len(methods) == 1:
            what = methods[0]
        elif methods[0].startswith("nursing"):
            what = methods[0] if "bottle top-up" in methods[0] else f"{methods[0]} + bottle top-up"
        else:
            what = f"{methods[0]} + {PDF_FEED_SESSION_TOPUP_LABEL}"
        amounts = [format_feed_event_amount(event) or "-" for event in group]
        thickeners = [format_thickener(event) or "-" for event in group]
        notes = [
            " ".join(str(event.get("note") or "").split()) or "-"
            for event in group
        ]
        rows.append(
            (
                window_label,
                what,
                " + ".join(amounts),
                " + ".join(dict.fromkeys(item for item in thickeners if item != "-"))
                or "-",
                "; ".join(note for note in notes if note != "-") or "-",
            )
        )
    return rows


def _draw_logged_feeds(pdf: _DipReportPDF, report: dict[str, Any], tz: tzinfo) -> None:
    feeds = []
    for event in report.get("care_events") or []:
        if str(event.get("kind") or "") != CARE_EVENT_FEED_KIND:
            continue
        feeds.append(event)
    feeds.sort(key=lambda event: str(event.get("at") or ""))
    _ensure_space(pdf, 7 + PDF_TABLE_MIN_START_MM)
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 7, PDF_LOGGED_FEEDS_TITLE, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", size=8)
    pdf.set_text_color(70, 70, 70)
    if not feeds:
        pdf.multi_cell(
            0,
            4,
            "No feeds were logged for this day.",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.ln(2)
        return
    rows = _logged_feed_table_rows(feeds, tz)
    headers = ("Feed", "What", PDF_FEED_AMOUNT_HEADER, "Thickener", "Note")
    _draw_wrapped_table(pdf, headers, rows, PDF_FEED_TABLE_WIDTHS)
    pdf.ln(3)
    _draw_feed_window_summaries(pdf, report, tz)


def _draw_feed_window_summaries(pdf: _DipReportPDF, report: dict[str, Any], tz: tzinfo) -> None:
    summaries = (report.get("executive_summary") or {}).get("feed_window_summaries") or []
    if not summaries:
        return
    warn = int(report.get("o2_warn") or 90)
    _ensure_space(pdf, 7 + 12 + PDF_TABLE_MIN_START_MM)
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 7, PDF_FEED_WINDOW_SUMMARY_TITLE, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", size=8)
    pdf.set_text_color(70, 70, 70)
    pdf.multi_cell(
        0,
        4,
        PDF_FEED_WINDOW_SUMMARY_NOTE,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    rows = []
    for summary in summaries:
        label = str(summary.get("label") or "Feed")
        rows.append((
            label,
            str((summary.get("during") or {}).get("label") or "During feed"),
            format_feed_window_stats_cell(summary.get("during"), warn=warn),
        ))
        for after in summary.get("after") or []:
            rows.append((
                label,
                str(after.get("label") or ""),
                format_feed_window_stats_cell(after, warn=warn),
            ))
    _draw_wrapped_table(pdf, ("Feed", "When", "O2 and movement"), rows, PDF_FEED_SUMMARY_WIDTHS)
    pdf.ln(3)


def _draw_unmatched_notes(pdf: _DipReportPDF, report: dict[str, Any], tz: tzinfo) -> None:
    unmatched = report.get("unmatched_notes") or []
    if not unmatched:
        return
    pdf.ln(2)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 6, "Other care notes", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    for note in unmatched:
        clock = ""
        stamp = note.get("at")
        if isinstance(stamp, str) and stamp:
            try:
                clock = format_clock(
                    datetime.fromisoformat(stamp.replace("Z", "+00:00")), tz
                )
            except ValueError:
                clock = ""
        text = format_note_text([note])
        if not text:
            continue
        line = f"{clock}  {text}".strip() if clock else text
        _draw_note_line(pdf, line)


def _draw_suspect_line(pdf: _DipReportPDF, text: str) -> None:
    cleaned = _pdf_safe(text).strip()
    if not cleaned:
        return
    pdf.set_font("Helvetica", "B", PDF_TABLE_FONT_SIZE)
    pdf.set_text_color(140, 70, 10)
    pdf.multi_cell(
        0,
        COMPACT_GRAPH_NOTE_LINE_MM,
        cleaned,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.set_text_color(20, 20, 20)
    pdf.set_font("Helvetica", size=PDF_TABLE_FONT_SIZE)
    pdf.set_x(pdf.l_margin)


def _draw_note_line(pdf: _DipReportPDF, text: str) -> None:
    cleaned = _pdf_safe(text).strip()
    if not cleaned:
        return
    pdf.set_font("Helvetica", "I", PDF_TABLE_FONT_SIZE)
    pdf.set_text_color(70, 70, 70)
    pdf.multi_cell(
        0,
        COMPACT_GRAPH_NOTE_LINE_MM,
        PDF_NOTE_PREFIX + cleaned,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.set_text_color(20, 20, 20)
    pdf.set_font("Helvetica", size=PDF_TABLE_FONT_SIZE)
    pdf.set_x(pdf.l_margin)


def _draw_wrapped_table(
    pdf: _DipReportPDF,
    headers: tuple[str, ...],
    rows: list[tuple[str, ...]],
    widths: tuple[float, ...],
    notes: list[str] | None = None,
) -> None:
    def draw_header() -> None:
        pdf.set_font("Helvetica", "B", 7)
        pdf.set_fill_color(240, 236, 228)
        pdf.set_text_color(20, 20, 20)
        wrapped_headers = [
            _wrap_cell_lines(pdf, header, width) for header, width in zip(headers, widths, strict=True)
        ]
        header_lines = max((len(lines) for lines in wrapped_headers), default=1)
        header_height = max(PDF_TABLE_HEADER_HEIGHT_MM, header_lines * 3.2 + 1.4)
        x = pdf.l_margin
        y0 = pdf.get_y()
        for lines, width in zip(wrapped_headers, widths, strict=True):
            pdf.rect(x, y0, width, header_height, style="DF")
            text_y = y0 + 1.0
            for line in lines:
                pdf.text(x + PDF_TABLE_CELL_PAD_MM, text_y + 2.2, line)
                text_y += 3.2
            x += width
        pdf.set_xy(pdf.l_margin, y0 + header_height)

    _ensure_space(pdf, PDF_TABLE_MIN_START_MM)
    draw_header()
    pdf.set_font("Helvetica", size=PDF_TABLE_FONT_SIZE)
    pdf.set_text_color(20, 20, 20)
    note_rows = notes or []
    for index, row in enumerate(rows):
        wrapped = [
            _wrap_cell_lines(pdf, value, width) for value, width in zip(row, widths, strict=True)
        ]
        line_count = max(len(lines) for lines in wrapped)
        row_height = max(
            PDF_TABLE_HEADER_HEIGHT_MM,
            line_count * PDF_TABLE_LINE_HEIGHT_MM + 1.2,
        )
        if pdf.get_y() + row_height > PDF_PAGE_BOTTOM_MM:
            pdf.add_page()
            draw_header()
            pdf.set_font("Helvetica", size=PDF_TABLE_FONT_SIZE)
        x0 = pdf.l_margin
        y0 = pdf.get_y()
        x = x0
        for lines, width in zip(wrapped, widths, strict=True):
            pdf.rect(x, y0, width, row_height)
            text_y = y0 + 1.0
            for line in lines:
                pdf.text(x + PDF_TABLE_CELL_PAD_MM, text_y + 2.4, line)
                text_y += PDF_TABLE_LINE_HEIGHT_MM
            x += width
        pdf.set_xy(pdf.l_margin, y0 + row_height)
        if index < len(note_rows) and note_rows[index]:
            if pdf.get_y() + 8 > PDF_PAGE_BOTTOM_MM:
                pdf.add_page()
            note_text = note_rows[index]
            if note_text.startswith("Suspect:"):
                suspect_text, _, remainder = note_text.partition("\n")
                _draw_suspect_line(pdf, suspect_text)
                if remainder.strip():
                    _draw_note_line(pdf, remainder.strip())
            else:
                _draw_note_line(pdf, note_text)


def _fmt_seconds(value: int | None) -> str:
    if value is None:
        return "-"
    return f"{int(value)}s"


def _fmt_optional_o2(value: float | None) -> str:
    if value is None:
        return "-"
    return f"{float(value):.1f}%"


def _resolved_findings(
    report: dict[str, Any],
    tz: tzinfo,
    *,
    partial_day: bool,
    day_start: datetime | None,
    day_end: datetime | None,
) -> dict[str, Any]:
    findings = report.get("key_findings") or build_key_findings(
        report=report,
        tz=tz,
        partial_day=partial_day,
        day_start=day_start,
        day_end=day_end,
    )
    if partial_day:
        findings = build_key_findings(
            report=report,
            tz=tz,
            partial_day=True,
            day_start=day_start,
            day_end=day_end,
        )
    return findings


def _draw_glance_metrics(pdf: _DipReportPDF, metrics: list[dict[str, Any]]) -> None:
    if not metrics:
        return
    pdf.set_font("Helvetica", size=PDF_FINDINGS_FONT_SIZE)
    for index, row in enumerate(metrics):
        label = _pdf_safe(str(row.get("label") or ""))
        value = _pdf_safe(str(row.get("value") or ""))
        label_lines = _wrap_cell_lines(pdf, label, PDF_GLANCE_LABEL_WIDTH_MM)
        pdf.set_font("Helvetica", "B", PDF_FINDINGS_FONT_SIZE)
        value_lines = _wrap_cell_lines(pdf, value, PDF_GLANCE_VALUE_WIDTH_MM)
        line_count = max(len(label_lines), len(value_lines), 1)
        row_height = max(5.2, line_count * PDF_FINDINGS_LINE_MM + 1.4)
        _ensure_space(pdf, row_height)
        y0 = pdf.get_y()
        fill = PDF_GLANCE_FILL if index % 2 == 0 else (255, 255, 255)
        pdf.set_fill_color(*fill)
        pdf.rect(
            pdf.l_margin,
            y0,
            PDF_GLANCE_LABEL_WIDTH_MM + PDF_GLANCE_VALUE_WIDTH_MM,
            row_height,
            style="F",
        )
        pdf.set_text_color(70, 70, 70)
        pdf.set_font("Helvetica", size=PDF_FINDINGS_FONT_SIZE)
        text_y = y0 + 1.1
        for line in label_lines:
            pdf.text(pdf.l_margin + 1.2, text_y + 2.3, line)
            text_y += PDF_FINDINGS_LINE_MM
        pdf.set_text_color(20, 20, 20)
        pdf.set_font("Helvetica", "B", PDF_FINDINGS_FONT_SIZE)
        text_y = y0 + 1.1
        value_x = pdf.l_margin + PDF_GLANCE_LABEL_WIDTH_MM
        for line in value_lines:
            pdf.text(value_x + 1.2, text_y + 2.3, line)
            text_y += PDF_FINDINGS_LINE_MM
        pdf.set_xy(pdf.l_margin, y0 + row_height)
    pdf.ln(1.5)


def _draw_key_findings_glance(
    pdf: _DipReportPDF,
    findings: dict[str, Any],
    report: dict[str, Any] | None = None,
    tz: tzinfo | None = None,
) -> None:
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 7, KEY_FINDINGS_TITLE, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", "B", 9)
    pdf.cell(0, 5, GLANCE_TITLE, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    glance = findings.get("glance") or {}
    _draw_glance_metrics(pdf, list(glance.get("metrics") or []))

    if report is not None and tz is not None:
        _draw_sleep_state_breakdown(pdf, report)
        _draw_logged_feeds(pdf, report, tz)

    credible_events = list(findings.get("credible_events") or [])
    pdf.set_font("Helvetica", "B", 9)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 5, CREDIBLE_EVENTS_TITLE, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    if credible_events:
        headers = (LABEL_TIME, LABEL_DURATION, LABEL_LOWEST_O2, LABEL_SLEEP_STATE, LABEL_NOTE, LABEL_FEED)
        rows = [
            (
                str(event.get("time") or ""),
                str(event.get("duration") or ""),
                str(event.get("lowest_o2") or ""),
                str(event.get("sleep_state") or ""),
                str(event.get("note") or "-") or "-",
                str(event.get("feed") or "-") or "-",
            )
            for event in credible_events
        ]
        _draw_wrapped_table(pdf, headers, rows, PDF_CREDIBLE_WIDTHS)
        overflow = str(findings.get("credible_overflow") or "").strip()
        if overflow:
            pdf.set_font("Helvetica", size=PDF_FINDINGS_FONT_SIZE)
            pdf.set_text_color(70, 70, 70)
            pdf.multi_cell(0, 4, _pdf_safe(overflow), new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font("Helvetica", size=PDF_FINDINGS_FONT_SIZE)
        pdf.set_text_color(70, 70, 70)
        pdf.multi_cell(
            0,
            4,
            LABEL_LAST_FEED_FROM_END,
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
    else:
        pdf.set_font("Helvetica", size=PDF_FINDINGS_FONT_SIZE)
        pdf.set_text_color(70, 70, 70)
        pdf.multi_cell(
            0,
            4,
            "No unflagged listed dips.",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
    pdf.ln(1)
    suspect_line = _pdf_safe(str(findings.get("suspect_line") or "Suspect: 0"))
    pdf.set_font("Helvetica", "B", 8)
    pdf.set_text_color(140, 70, 10)
    pdf.multi_cell(0, 4, suspect_line, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    caveats = list(findings.get("caveats") or [])
    if caveats:
        pdf.ln(1.4)
        pdf.set_font("Helvetica", "B", PDF_FINDINGS_FONT_SIZE)
        pdf.set_text_color(40, 40, 40)
        pdf.cell(0, 4, "Coverage notes", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_font("Helvetica", size=PDF_FINDINGS_FONT_SIZE)
        for caveat in caveats:
            pdf.multi_cell(
                0,
                3.8,
                _pdf_safe(f"- {caveat}"),
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )
    pdf.ln(0.6)
    pdf.set_font("Helvetica", "I", 8)
    pdf.set_text_color(70, 70, 70)
    pdf.multi_cell(
        0,
        3.8,
        _pdf_safe(str(findings.get("disclaimer") or "")),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(1.5)
    glossary_lines = 2
    for entry in findings.get("glossary") or []:
        glossary_lines += 2
    _ensure_space(pdf, glossary_lines * 4.2 + 8)
    pdf.set_font("Helvetica", "B", 10)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 5.5, GLOSSARY_TITLE, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.set_font("Helvetica", size=8)
    pdf.set_text_color(40, 40, 40)
    for entry in findings.get("glossary") or []:
        term = str(entry.get("term") or "").strip()
        meaning = str(entry.get("meaning") or "").strip()
        if term and meaning:
            line = meaning if meaning.lower().startswith(term.lower()) else f"{term}: {meaning}"
        elif term:
            line = term
        else:
            continue
        pdf.multi_cell(
            0,
            3.8,
            _pdf_safe(line),
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
    pdf.set_font("Helvetica", size=8)
    pdf.set_text_color(70, 70, 70)
    pdf.multi_cell(
        0,
        3.8,
        _pdf_safe(PDF_SUMMARY_RANKING_NOTE),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    pdf.ln(2)


def _draw_sleep_state_breakdown(pdf: _DipReportPDF, report: dict[str, Any]) -> None:
    summary = report.get("executive_summary") or {}
    warn = int(report.get("o2_warn") or 90)
    _ensure_space(pdf, 42)
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 7, "Sleep-state breakdown", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    sleep_headers = (
        LABEL_STATE,
        LABEL_MINUTES_MONITORED,
        seconds_below_warn_per_hour_label(warn),
        LABEL_STRETCHES,
        LABEL_LONGEST,
        LABEL_LOWEST_O2,
    )
    sleep_widths = (28, 28, 40, 24, 28, 38)
    sleep_rows = []
    clean_sleep = {
        row.get("sleep_state"): row
        for row in summary.get("sleep_states_excluding_suspect") or []
    }
    for row in summary.get("sleep_states") or []:
        sleep_low = _fmt_optional_o2(row.get("lowest_oxygen"))
        clean_row = clean_sleep.get(row.get("sleep_state"))
        if clean_row is not None and row.get("lowest_oxygen") is not None:
            clean_low = clean_row.get("lowest_oxygen")
            if clean_low is None or float(clean_low) > float(row["lowest_oxygen"]):
                sleep_low = f"{_fmt_optional_o2(clean_low)} ({sleep_low} suspect)"
        sleep_rows.append((
            str(row.get("label") or "Unknown"),
            f"{float(row.get('monitored_minutes') or 0):.1f}",
            f"{float(row.get('seconds_below_warn_per_monitored_hour') or 0):.1f}",
            str(int(row.get("stretch_count") or 0)),
            _fmt_seconds(row.get("longest_stretch_seconds")),
            sleep_low,
        ))
    _draw_wrapped_table(pdf, sleep_headers, sleep_rows, sleep_widths)
    excluding_sleep = summary.get("sleep_states_excluding_suspect") or []
    if excluding_sleep and int(summary.get("suspect_stretch_count") or 0):
        pdf.set_font("Helvetica", size=8)
        pdf.set_text_color(70, 70, 70)
        bits = []
        for row in excluding_sleep:
            bits.append(
                f"{row.get('label')}: longest {_fmt_seconds(row.get('longest_stretch_seconds'))}, "
                f"{float(row.get('seconds_below_warn_per_monitored_hour') or 0):.1f} "
                f"{seconds_below_warn_per_hour_label(warn).lower()}"
            )
        _draw_kept_together_note(
            pdf,
            "Excluding suspect stretches: " + "; ".join(bits) + ".",
        )
    pdf.ln(2)


def _draw_executive_summary(
    pdf: _DipReportPDF,
    report: dict[str, Any],
    tz: tzinfo,
    *,
    day_iso: str,
    window_start: datetime | None,
    window_end: datetime | None,
) -> None:
    summary = report.get("executive_summary") or {}
    pdf.set_x(pdf.l_margin)
    if report.get("contains_backfill"):
        pdf.set_text_color(140, 70, 10)
        pdf.multi_cell(0, 4.5, PDF_IMPORTED_STATS_NOTE, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        pdf.set_text_color(40, 40, 40)
        pdf.ln(2)

    _ensure_space(pdf, 42)
    pdf.set_font("Helvetica", "B", 12)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(0, 7, "Feed-cycle breakdown", new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    source = str(summary.get("feed_anchor_source") or "")
    pdf.set_font("Helvetica", size=8)
    pdf.set_text_color(70, 70, 70)
    if source != "logged":
        pdf.multi_cell(
            0,
            4,
            "No feeds were logged for this day, so the feed-cycle table is omitted. "
            "Estimated 3-hour anchors are not used as a substitute.",
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )
        pdf.ln(2)
        return
    pdf.multi_cell(
        0,
        4,
        format_feed_cycle_source_note(
            source=source,
            care_events=report.get("care_events") or [],
            tz=tz,
            day_iso=day_iso,
            window_start=window_start,
            window_end=window_end,
        ),
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    warn = int(report.get("o2_warn") or 90)
    critical = int(report.get("o2_critical") or 86)
    feed_headers = (
        "When",
        LABEL_MINUTES_MONITORED,
        seconds_below_warn_per_hour_label(warn),
        LABEL_PERCENT_TIME,
        seconds_below_critical_label(critical),
        LABEL_STRETCHES,
    )
    feed_widths = (32, 28, 40, 28, 32, 26)
    feed_rows = []
    for bucket in summary.get("feed_cycle") or []:
        feed_rows.append((
            str(bucket.get("label") or ""),
            f"{float(bucket.get('monitored_minutes') or 0):.1f}",
            f"{float(bucket.get('seconds_below_warn_per_monitored_hour') or 0):.1f}",
            f"{float(bucket.get('percent_monitored_below_warn') or 0):.2f}%",
            str(int(bucket.get("seconds_below_critical") or 0)),
            str(int(bucket.get("stretch_count") or 0)),
        ))
    _draw_wrapped_table(pdf, feed_headers, feed_rows, feed_widths)
    excluding_feed = summary.get("feed_cycle_excluding_suspect") or []
    if excluding_feed and int(summary.get("suspect_stretch_count") or 0):
        pdf.set_font("Helvetica", size=8)
        pdf.set_text_color(70, 70, 70)
        bits = []
        for bucket in excluding_feed:
            stretch_count = int(bucket.get("stretch_count") or 0)
            bits.append(
                f"{bucket.get('label')}: {count_noun(stretch_count, 'stretch')}, "
                f"{float(bucket.get('seconds_below_warn_per_monitored_hour') or 0):.1f} "
                f"{seconds_below_warn_per_hour_label(warn).lower()}"
            )
        _draw_kept_together_note(
            pdf,
            "Excluding suspect stretches: " + "; ".join(bits) + ".",
        )
    pdf.ln(2)


def _notes_text(notes: list[dict[str, Any]], tz: tzinfo) -> str:
    parts = [format_related_note(note, tz) for note in notes]
    return "; ".join(part for part in parts if part)


def _nearby_care_text(
    *,
    start: datetime,
    notes: list[dict[str, Any]],
    care_events: list[dict[str, Any]],
    tz: tzinfo,
    assessment_tag: str = "",
) -> str:
    bits: list[str] = []
    if assessment_tag:
        bits.append(assessment_tag)
    note_text = _notes_text(notes, tz)
    if note_text:
        bits.append(note_text)
    bits.append(format_feed_before_label(start, care_events, tz))
    return " | ".join(bits)


def _episode_is_notable(
    episode,
    *,
    notes: list[dict[str, Any]],
    o2_critical: int,
) -> bool:
    if episode.seconds_below_warn >= NOTABLE_EPISODE_MIN_SECONDS:
        return True
    if episode.lowest_oxygen < o2_critical:
        return True
    if notes:
        return True
    return False


def _draw_graph_legend(
    pdf: _DipReportPDF,
    *,
    o2_warn: int,
    o2_critical: int,
    movement_source: str,
    move_lo: float,
    move_hi: float,
) -> None:
    _draw_overlay_legend(
        pdf,
        o2_warn=o2_warn,
        o2_critical=o2_critical,
        movement_source=movement_source,
        move_lo=move_lo,
        move_hi=move_hi,
    )


def _draw_compact_dip_graphs(
    pdf: _DipReportPDF,
    *,
    dips: list[RawOxygenDip],
    notes_by_index: list[list[dict[str, Any]]],
    assessments: list[Any],
    readings: list[OwletReading],
    tz: tzinfo,
    movement_source: str,
    o2_warn: int,
    o2_critical: int,
    graphs_per_page: int,
    heading_noun: str = "Stretch",
) -> None:
    if not dips:
        return

    def graph_notes(index: int) -> str:
        if index - 1 < len(notes_by_index) and notes_by_index[index - 1]:
            return _notes_text(notes_by_index[index - 1], tz)
        return ""

    def graph_suspect(dip: RawOxygenDip) -> str:
        assessment = assessment_for_dip(dip, assessments)
        if assessment is not None and assessment.suspect:
            return assessment.tag
        return ""

    def graph_block_height(index: int, dip: RawOxygenDip) -> float:
        return _compact_graph_block_height(
            pdf,
            header=_compact_graph_header(heading_noun, index, dip, tz, o2_warn),
            suspect_text=graph_suspect(dip),
            note_text=graph_notes(index),
            dip=_overlay_dip_for_graph(dip),
            readings=readings,
            tz=tz,
            movement_source=movement_source,
            o2_warn=o2_warn,
            o2_critical=o2_critical,
        )

    def draw_section_title() -> None:
        pdf.set_font("Helvetica", "B", GRAPH_SECTION_TITLE_FONT_SIZE)
        pdf.set_text_color(20, 20, 20)
        pdf.cell(
            0,
            GRAPH_SECTION_TITLE_LINE_MM,
            PDF_GRAPH_SECTION_TITLE,
            new_x=XPos.LMARGIN,
            new_y=YPos.NEXT,
        )

    first_block_height = graph_block_height(1, dips[0])
    section_needed = (
        GRAPH_SECTION_LEADING_GAP_MM
        + GRAPH_SECTION_TITLE_LINE_MM
        + first_block_height
    )
    if pdf.get_y() + section_needed > PDF_PAGE_BOTTOM_MM:
        pdf.add_page()
    else:
        pdf.ln(GRAPH_SECTION_LEADING_GAP_MM)
    draw_section_title()
    drawn_on_page = 0
    for index, dip in enumerate(dips, start=1):
        block_height = graph_block_height(index, dip)
        needs_new_page = (
            drawn_on_page >= graphs_per_page
            or pdf.get_y() + block_height > PDF_PAGE_BOTTOM_MM
        )
        if needs_new_page:
            pdf.add_page()
            draw_section_title()
            drawn_on_page = 0
        pdf.set_auto_page_break(auto=False)
        try:
            pdf.set_font("Helvetica", "B", COMPACT_GRAPH_HEADER_FONT_SIZE)
            pdf.set_text_color(20, 20, 20)
            pdf.multi_cell(
                0,
                COMPACT_GRAPH_HEADER_LINE_MM,
                _compact_graph_header(heading_noun, index, dip, tz, o2_warn),
                new_x=XPos.LMARGIN,
                new_y=YPos.NEXT,
            )
            suspect_text = graph_suspect(dip)
            if suspect_text:
                _draw_suspect_line(pdf, suspect_text)
            note_text = graph_notes(index)
            if note_text:
                _draw_note_line(pdf, note_text)
            draw_dip_overlay_chart(
                pdf,
                readings,
                _overlay_dip_for_graph(dip),
                tz=tz,
                movement_source=movement_source,
                o2_warn=o2_warn,
                o2_critical=o2_critical,
                compact=True,
                show_legend=True,
            )
            pdf.ln(COMPACT_GRAPH_BLOCK_GAP_MM)
        finally:
            pdf.set_auto_page_break(
                auto=True, margin=PDF_AUTO_PAGE_BREAK_MARGIN_MM
            )
        drawn_on_page += 1


def _interleave_unmatched_notes(
    rows: list[tuple[datetime, tuple[str, ...], str]],
    unmatched: list[dict[str, Any]],
    tz: tzinfo,
    column_count: int,
) -> tuple[list[tuple[str, ...]], list[str]]:
    events: list[tuple[datetime, tuple[str, ...] | None, str]] = []
    for stamp, row, note in rows:
        events.append((stamp, row, note))
    for note in unmatched:
        stamp = parse_note_time(note.get("at"))
        if stamp is None:
            continue
        clock = format_clock(stamp, tz)
        text = format_related_note(note, tz) or str(note.get("note") or "")
        filler = tuple([clock] + [""] * (column_count - 2) + [f"Care note: {text}"])
        events.append((stamp, filler, ""))
    events.sort(key=lambda item: item[0])
    table_rows: list[tuple[str, ...]] = []
    notes: list[str] = []
    for _stamp, row, note in events:
        if row is None:
            continue
        table_rows.append(row)
        notes.append(note)
    return table_rows, notes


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
    pdf.set_auto_page_break(auto=True, margin=PDF_AUTO_PAGE_BREAK_MARGIN_MM)
    pdf.set_margins(PDF_MARGIN_MM, PDF_MARGIN_MM, PDF_MARGIN_MM)
    pdf.add_page()

    min_duration_seconds = int(report.get("min_duration_seconds") or 0)
    summary_report = min_duration_seconds >= SUMMARY_MIN_DURATION_SECONDS
    pdf.set_font("Helvetica", "B", 16)
    pdf.set_text_color(20, 20, 20)
    pdf.cell(
        0,
        8,
        PDF_SUMMARY_TITLE if summary_report else PDF_TITLE,
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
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
    from app.oxygen_dip_metrics import format_lowest_o2_value, parse_metric_time

    lowest = report["lowest_oxygen"]
    lowest_text = format_lowest_o2_value(
        None if lowest is None else float(lowest),
        parse_metric_time(report.get("lowest_oxygen_at")),
        tz,
        list(report.get("lowest_oxygen_reasons") or []),
    )
    if report.get("lowest_excluding_suspect_differs"):
        reliable_text = format_lowest_o2_value(
            None
            if report.get("lowest_oxygen_excluding_suspect") is None
            else float(report["lowest_oxygen_excluding_suspect"]),
            parse_metric_time(report.get("lowest_oxygen_at_excluding_suspect")),
            tz,
        )
        lowest_text = f"{reliable_text}; suspect recorded reading {lowest_text}"
    filtered_count = int(
        report["filtered_dip_count"]
        if report.get("filtered_dip_count") is not None
        else report["raw_dip_count"]
    )
    if summary_report:
        counts = (
            f"Raw dips: {report['raw_dip_count']}    "
            f"{PDF_SUMMARY_STRETCH_COUNT_LABEL.format(seconds=min_duration_seconds)}: {filtered_count}"
        )
    else:
        counts = (
            f"Events: {report['event_count']}    "
            f"Individual raw dips: {report['raw_dip_count']}"
        )
    pdf.cell(0, 6, counts, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
    pdf.multi_cell(
        0,
        6,
        f"Lowest O2: {lowest_text}",
        new_x=XPos.LMARGIN,
        new_y=YPos.NEXT,
    )
    if summary_report:
        pdf.set_font("Helvetica", size=9)
        pdf.set_text_color(70, 70, 70)
        pdf.multi_cell(0, 4.5, PDF_SUMMARY_FILTER_NOTE)
        pdf.set_font("Helvetica", size=11)
        pdf.set_text_color(20, 20, 20)
    pdf.ln(2)
    pdf.set_font("Helvetica", size=9)
    pdf.set_text_color(70, 70, 70)
    pdf.multi_cell(0, 4.5, PDF_DISCLAIMER)
    if report["contains_backfill"]:
        pdf.ln(1)
        pdf.set_text_color(140, 70, 10)
        pdf.multi_cell(0, 4.5, PDF_BACKFILL_NOTICE)
    pdf.ln(3)
    findings = _resolved_findings(
        report,
        tz,
        partial_day=partial_day,
        day_start=window_start,
        day_end=window_end,
    )
    _draw_key_findings_glance(pdf, findings, report, tz)

    dips: list[RawOxygenDip] = report["dips"]
    readings: list[OwletReading] = report["readings"]
    care_events = report.get("care_events") or []
    matched_notes = report.get("dip_notes") or []
    listed_assessments = report.get("listed_suspect_assessments") or []
    movement_source = str(report["movement_source"])
    o2_warn = int(report["o2_warn"])
    o2_critical = int(report["o2_critical"])

    if not dips:
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(20, 20, 20)
        empty_message = (
            PDF_ZERO_SUMMARY_DIP_MESSAGE
            if summary_report and int(report.get("raw_dip_count") or 0) > 0
            else PDF_ZERO_DIP_MESSAGE
            if not summary_report
            else PDF_ZERO_SUMMARY_DIP_MESSAGE
        )
        pdf.multi_cell(0, 6, empty_message)
        _draw_unmatched_notes(pdf, report, tz)
        _draw_executive_summary(
            pdf,
            report,
            tz,
            day_iso=day_iso,
            window_start=window_start,
            window_end=window_end,
        )
        return bytes(pdf.output())

    if summary_report:
        if pdf.get_y() + 42 > PDF_PAGE_BOTTOM_MM:
            pdf.add_page()
        pdf.set_font("Helvetica", "B", 12)
        pdf.set_text_color(20, 20, 20)
        pdf.cell(0, 7, PDF_LONG_DIP_TABLE_TITLE, new_x=XPos.LMARGIN, new_y=YPos.NEXT)
        headers = (
            LABEL_START,
            LABEL_DURATION,
            LABEL_LOWEST_O2,
            LABEL_SLEEP_STATE,
            LABEL_STATUS,
            LABEL_NEARBY_CARE,
        )
        prepared: list[tuple[datetime, tuple[str, ...], str]] = []
        for index, dip in enumerate(dips):
            start = format_clock(dip.start_at, tz)
            if dip.from_backfill:
                start += "*"
            assessment = assessment_for_dip(dip, listed_assessments)
            status = "Credible" if assessment is None or not assessment.suspect else "Suspect"
            notes = matched_notes[index] if index < len(matched_notes) else []
            care = _nearby_care_text(
                start=dip.start_at,
                notes=notes,
                care_events=care_events,
                tz=tz,
                assessment_tag="" if assessment is None else assessment.tag,
            )
            prepared.append(
                (
                    _aware(dip.start_at),
                    (
                        start,
                        format_stretch_length_label(dip, warn=o2_warn),
                        f"{dip.lowest_oxygen:.1f}%",
                        _sleep_context(dip),
                        status,
                        care,
                    ),
                    "",
                )
            )
        table_rows = [row for _stamp, row, _note in prepared]
        table_notes = [note for _stamp, _row, note in prepared]
        _draw_wrapped_table(pdf, headers, table_rows, PDF_LONG_DIP_WIDTHS, notes=table_notes)
        _draw_unmatched_notes(pdf, report, tz)
        _draw_executive_summary(
            pdf,
            report,
            tz,
            day_iso=day_iso,
            window_start=window_start,
            window_end=window_end,
        )
        _draw_compact_dip_graphs(
            pdf,
            dips=dips,
            notes_by_index=matched_notes,
            assessments=listed_assessments,
            readings=readings,
            tz=tz,
            movement_source=movement_source,
            o2_warn=o2_warn,
            o2_critical=o2_critical,
            graphs_per_page=SUMMARY_GRAPHS_PER_PAGE,
        )
    else:
        episodes = group_stretches_into_episodes(dips)
        episode_windows = [
            (_aware(episode.start_at), _aware(episode.end_at)) for episode in episodes
        ]
        from app.dip_notes import dip_notes_only

        episode_notes, _unmatched_episode_notes = relate_notes_to_windows(
            dip_notes_only(care_events), episode_windows
        )
        notable_dips: list[RawOxygenDip] = []
        notable_notes: list[list[dict[str, Any]]] = []
        dip_index = {
            _aware(dip.start_at).isoformat(): index for index, dip in enumerate(dips)
        }
        for index, episode in enumerate(episodes):
            notes = episode_notes[index] if index < len(episode_notes) else []
            if _episode_is_notable(episode, notes=notes, o2_critical=o2_critical):
                representative = min(episode.dips, key=lambda dip: dip.lowest_oxygen)
                notable_dips.append(representative)
                match_index = dip_index.get(_aware(representative.start_at).isoformat())
                notable_notes.append(
                    matched_notes[match_index]
                    if match_index is not None and match_index < len(matched_notes)
                    else notes
                )
        _draw_unmatched_notes(pdf, report, tz)
        _draw_executive_summary(
            pdf,
            report,
            tz,
            day_iso=day_iso,
            window_start=window_start,
            window_end=window_end,
        )
        _draw_compact_dip_graphs(
            pdf,
            dips=notable_dips,
            notes_by_index=notable_notes,
            assessments=listed_assessments,
            readings=readings,
            tz=tz,
            movement_source=movement_source,
            o2_warn=o2_warn,
            o2_critical=o2_critical,
            graphs_per_page=DAILY_GRAPHS_PER_PAGE,
            heading_noun="Episode",
        )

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

    return bytes(pdf.output())
