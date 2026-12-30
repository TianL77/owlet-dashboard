"""Fixed time windows and tick labels for oxygen-dip episode graphs.

Every short episode uses the same seconds-per-width scale. Longer episodes
step up to the next standard window so the scale stays comparable.
"""

from __future__ import annotations

import math
from datetime import UTC, datetime, timedelta, tzinfo

from app.oxygen_dips import RawOxygenDip, _as_utc, dip_close_at

# Standard graph windows, in seconds. Most episodes fit the 2-minute window.
EPISODE_GRAPH_WINDOW_SECONDS = (120, 300, 600, 900, 1200)
EPISODE_GRAPH_WINDOW_FALLBACK_STEP_SECONDS = 300
EPISODE_GRAPH_LEAD_IN_SECONDS = 15
EPISODE_GRAPH_LEAD_OUT_SECONDS = 15
EPISODE_GRAPH_ALIGN_SECONDS = 30
EPISODE_GRAPH_GRID_SECONDS = 5
EPISODE_GRAPH_MAJOR_GRID_SECONDS = 30
EPISODE_GRAPH_FULL_CLOCK_SECONDS = 30
EPISODE_GRAPH_LABEL_STEPS_SECONDS = (5, 10, 15, 30, 60)
EPISODE_GRAPH_SHORT_WINDOW_SECONDS = 120

PDF_TIME_FULL_LABEL_FONT_SIZE = 6
PDF_TIME_SHORT_LABEL_FONT_SIZE = 4.5
PDF_TIME_LABEL_GAP_MM = 0.8
PDF_TIME_SHORT_LABEL_ROTATION_DEG = 60
PDF_TIME_AXIS_LABEL_ROW_MM = 4.2
PDF_TIME_AXIS_ROTATED_LABEL_ROW_MM = 7.4


def _local_midnight(moment: datetime, tz: tzinfo) -> datetime:
    local = _as_utc(moment).astimezone(tz)
    return local.replace(hour=0, minute=0, second=0, microsecond=0)


def floor_local_to_step(moment: datetime, tz: tzinfo, step_seconds: int) -> datetime:
    """Snap a moment down to a round local clock step such as :00 or :30."""
    local = _as_utc(moment).astimezone(tz)
    midnight = _local_midnight(local, tz)
    elapsed = (local - midnight).total_seconds()
    floored = math.floor(elapsed / step_seconds) * step_seconds
    return (midnight + timedelta(seconds=floored)).astimezone(UTC)


def ceil_local_to_step(moment: datetime, tz: tzinfo, step_seconds: int) -> datetime:
    floored = floor_local_to_step(moment, tz, step_seconds)
    if floored >= _as_utc(moment):
        return floored
    return floored + timedelta(seconds=step_seconds)


def choose_episode_window_seconds(required_span_seconds: float) -> int:
    """Pick the smallest standard window that can hold the episode and lead-in."""
    needed = max(float(required_span_seconds), 1.0)
    for window_seconds in EPISODE_GRAPH_WINDOW_SECONDS:
        if needed <= window_seconds:
            return window_seconds
    step = EPISODE_GRAPH_WINDOW_FALLBACK_STEP_SECONDS
    return int(math.ceil(needed / step) * step)


def episode_graph_window(
    dip: RawOxygenDip, tz: tzinfo
) -> tuple[datetime, datetime, int]:
    """Return a round, fixed-length window centred on the episode with lead-in."""
    episode_start = _as_utc(dip.start_at)
    episode_end = _as_utc(dip_close_at(dip))
    required_start = episode_start - timedelta(seconds=EPISODE_GRAPH_LEAD_IN_SECONDS)
    required_end = episode_end + timedelta(seconds=EPISODE_GRAPH_LEAD_OUT_SECONDS)
    required_span = (required_end - required_start).total_seconds()
    window_seconds = choose_episode_window_seconds(required_span)
    align = EPISODE_GRAPH_ALIGN_SECONDS
    centre = required_start + (required_end - required_start) / 2
    ideal_start = centre - timedelta(seconds=window_seconds / 2)
    start = floor_local_to_step(ideal_start, tz, align)
    end = start + timedelta(seconds=window_seconds)
    while end < required_end:
        start += timedelta(seconds=align)
        end = start + timedelta(seconds=window_seconds)
    while start > required_start:
        previous = start - timedelta(seconds=align)
        previous_end = previous + timedelta(seconds=window_seconds)
        if previous_end < required_end:
            break
        start = previous
        end = previous_end
    if start > required_start or end < required_end:
        window_seconds = choose_episode_window_seconds(
            max(required_span, (required_end - start).total_seconds())
        )
        start = floor_local_to_step(required_start, tz, align)
        end = start + timedelta(seconds=window_seconds)
        while end < required_end:
            window_seconds = choose_episode_window_seconds(window_seconds + align)
            end = start + timedelta(seconds=window_seconds)
    return start, end, window_seconds


def iter_aligned_ticks(
    start: datetime, end: datetime, tz: tzinfo, step_seconds: int
) -> list[datetime]:
    """Local-clock ticks from the first aligned stamp at or after start through end."""
    tick = ceil_local_to_step(start, tz, step_seconds)
    ticks: list[datetime] = []
    last = _as_utc(end)
    while tick <= last:
        ticks.append(tick)
        tick += timedelta(seconds=step_seconds)
    return ticks


def local_second(moment: datetime, tz: tzinfo) -> int:
    return _as_utc(moment).astimezone(tz).second


def is_full_clock_tick(moment: datetime, tz: tzinfo) -> bool:
    second = local_second(moment, tz)
    return second % EPISODE_GRAPH_FULL_CLOCK_SECONDS == 0


def format_episode_tick_label(moment: datetime, tz: tzinfo, *, full_clock: bool) -> str:
    local = _as_utc(moment).astimezone(tz)
    if full_clock:
        return local.strftime("%H:%M:%S")
    return f":{local.second:02d}"


def choose_episode_label_step_seconds(
    window_seconds: int,
    plot_width_mm: float,
    *,
    short_label_width_mm: float,
    full_label_width_mm: float,
) -> tuple[int, bool]:
    """Return the label step and whether short labels should be rotated.

    The standard 2-minute window labels every 5 seconds. Longer windows keep
    5-second gridlines and label only as often as the labels fit.
    """
    width = max(float(plot_width_mm), 1.0)
    span = max(int(window_seconds), 1)
    short_needed = short_label_width_mm + PDF_TIME_LABEL_GAP_MM
    full_needed = full_label_width_mm + PDF_TIME_LABEL_GAP_MM

    def millimetres_for(step_seconds: int) -> float:
        return width * step_seconds / span

    if span <= EPISODE_GRAPH_SHORT_WINDOW_SECONDS:
        # Full HH:MM:SS labels are wider than one 5-second gap, so the short
        # seconds labels sit on a rotated row and stay clear of the clocks.
        return EPISODE_GRAPH_GRID_SECONDS, True

    for step in EPISODE_GRAPH_LABEL_STEPS_SECONDS:
        short_fits = millimetres_for(step) >= short_needed
        full_step = max(step, EPISODE_GRAPH_FULL_CLOCK_SECONDS)
        full_fits = millimetres_for(full_step) >= full_needed
        if short_fits and full_fits:
            return step, False
    return EPISODE_GRAPH_LABEL_STEPS_SECONDS[-1], False


def format_episode_time_caption(
    zone: str, window_seconds: int, label_step_seconds: int
) -> str:
    minutes = window_seconds // 60
    caption = f"Time ({zone}), {minutes}-min window"
    if label_step_seconds > EPISODE_GRAPH_GRID_SECONDS:
        caption += (
            f", {EPISODE_GRAPH_GRID_SECONDS} s gridlines, "
            f"labels every {label_step_seconds} s"
        )
    return caption
