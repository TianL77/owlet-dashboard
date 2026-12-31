"""Fixed time windows and tick labels for oxygen-dip episode graphs.

Every short episode uses the same seconds-per-width scale. Longer episodes
step up to the next standard window so the scale stays comparable.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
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
PDF_TIME_AXIS_ROTATED_LABEL_ROW_MM = 5.6
PDF_TIME_SHORT_LABEL_COLOR = (55, 55, 55)
PDF_POINT_TO_MM = 25.4 / 72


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
    episode_start = min(_as_utc(dip.start_at), _as_utc(dip.lowest_oxygen_at))
    episode_end = max(_as_utc(dip_close_at(dip)), _as_utc(dip.lowest_oxygen_at))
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


def rotated_label_width_mm(label_width_mm: float, label_height_mm: float) -> float:
    """Horizontal span of a short seconds label after the axis rotation."""
    angle = math.radians(PDF_TIME_SHORT_LABEL_ROTATION_DEG)
    return abs(label_width_mm * math.cos(angle)) + abs(label_height_mm * math.sin(angle))


def short_label_height_mm() -> float:
    return PDF_TIME_SHORT_LABEL_FONT_SIZE * PDF_POINT_TO_MM


@dataclass(frozen=True)
class EpisodeTimeLabel:
    """One drawn time-axis label and its horizontal extent."""

    tick: datetime
    label: str
    full_clock: bool
    rotated: bool
    x_mm: float
    x0_mm: float
    x1_mm: float


def _label_extent(
    x_mm: float, width_mm: float, *, rotated: bool
) -> tuple[float, float]:
    half = width_mm / 2
    return x_mm - half, x_mm + half


def _boxes_overlap(left: EpisodeTimeLabel, right: EpisodeTimeLabel) -> bool:
    return left.x0_mm < right.x1_mm + PDF_TIME_LABEL_GAP_MM and right.x0_mm < left.x1_mm + PDF_TIME_LABEL_GAP_MM


def choose_episode_label_step_seconds(
    window_seconds: int,
    plot_width_mm: float,
    *,
    short_label_width_mm: float,
    full_label_width_mm: float,
) -> tuple[int, bool]:
    """Return the label step and whether short labels should be rotated.

    Short labels are always rotated so they stay narrower than the gap beside a
    full clock. Longer windows keep 5-second gridlines and label only as often
    as neighbouring clock and seconds labels both fit.
    """
    width = max(float(plot_width_mm), 1.0)
    span = max(int(window_seconds), 1)
    rotated_short = rotated_label_width_mm(short_label_width_mm, short_label_height_mm())
    short_needed = rotated_short + PDF_TIME_LABEL_GAP_MM
    neighbour_needed = (full_label_width_mm / 2) + (rotated_short / 2) + PDF_TIME_LABEL_GAP_MM
    full_needed = full_label_width_mm + PDF_TIME_LABEL_GAP_MM

    def millimetres_for(step_seconds: int) -> float:
        return width * step_seconds / span

    if span <= EPISODE_GRAPH_SHORT_WINDOW_SECONDS:
        return EPISODE_GRAPH_GRID_SECONDS, True

    for step in EPISODE_GRAPH_LABEL_STEPS_SECONDS:
        clock_step = step if step >= EPISODE_GRAPH_FULL_CLOCK_SECONDS else EPISODE_GRAPH_FULL_CLOCK_SECONDS
        short_fits = millimetres_for(step) >= short_needed
        clocks_fit = millimetres_for(clock_step) >= full_needed
        neighbours_fit = step >= clock_step or millimetres_for(step) >= neighbour_needed
        if short_fits and clocks_fit and neighbours_fit:
            return step, True
    return EPISODE_GRAPH_LABEL_STEPS_SECONDS[-1], True


def plan_episode_time_labels(
    start: datetime,
    end: datetime,
    tz: tzinfo,
    *,
    window_seconds: int,
    plot_left_mm: float,
    plot_width_mm: float,
    short_label_width_mm: float,
    full_label_width_mm: float,
) -> tuple[int, bool, list[EpisodeTimeLabel]]:
    """Place clock and seconds labels, dropping any seconds label that would overlap a clock."""
    label_step, rotate_short = choose_episode_label_step_seconds(
        window_seconds,
        plot_width_mm,
        short_label_width_mm=short_label_width_mm,
        full_label_width_mm=full_label_width_mm,
    )
    span = max((end - start).total_seconds(), 1.0)
    rotated_short = rotated_label_width_mm(short_label_width_mm, short_label_height_mm())

    def x_of(tick: datetime) -> float:
        return plot_left_mm + ((tick - start).total_seconds() / span) * plot_width_mm

    clocks: list[EpisodeTimeLabel] = []
    shorts: list[EpisodeTimeLabel] = []
    for tick in iter_aligned_ticks(start, end, tz, label_step):
        full_clock = is_full_clock_tick(tick, tz)
        label = format_episode_tick_label(tick, tz, full_clock=full_clock)
        x_mm = x_of(tick)
        width_mm = full_label_width_mm if full_clock else (
            rotated_short if rotate_short else short_label_width_mm
        )
        x0_mm, x1_mm = _label_extent(x_mm, width_mm, rotated=rotate_short and not full_clock)
        placed = EpisodeTimeLabel(
            tick=tick,
            label=label,
            full_clock=full_clock,
            rotated=rotate_short and not full_clock,
            x_mm=x_mm,
            x0_mm=x0_mm,
            x1_mm=x1_mm,
        )
        if full_clock:
            clocks.append(placed)
        else:
            shorts.append(placed)

    kept = list(clocks)
    for short in shorts:
        if any(_boxes_overlap(short, clock) for clock in clocks):
            continue
        if any(_boxes_overlap(short, other) for other in kept if not other.full_clock):
            continue
        kept.append(short)
    kept.sort(key=lambda item: item.x_mm)
    return label_step, rotate_short, kept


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
