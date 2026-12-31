"""Per-feed oxygen and movement summaries for the daily PDF.

Each logged feed is summarised during the feed window, then in the 0-30 and
30-60 minutes after the feed ends. When only a start time exists, the after-feed
windows start at that start and the row is labelled estimated.
"""

from __future__ import annotations

from datetime import datetime, timedelta, tzinfo
from typing import Any

from app.analytics import DEFAULT_O2_WARN
from app.feed_window import (
    FEED_DURING_BUCKET_LABEL,
    FEED_END_ESTIMATED_LABEL,
    FEED_IN_PROGRESS_LABEL,
    FEED_MOVEMENT_PRESENT_THRESHOLD,
    FEED_POST_SUMMARY_BUCKETS,
    FeedWindow,
    feed_window_end_for_overlap,
    format_feed_window_label,
    group_feed_sessions,
    resolve_feed_window,
)
from app.models import OwletReading
from app.oxygen_dips import SECONDS_PER_MINUTE, _as_utc, is_backfill_reading
from app.quality import is_offline_reading

FEED_SUMMARY_DURING_LABEL = FEED_DURING_BUCKET_LABEL
FEED_SUMMARY_AFTER_LABEL = "{start}-{end} min after"
PDF_FEED_WINDOW_SUMMARY_TITLE = "Around each feed"
PDF_FEED_WINDOW_SUMMARY_NOTE = (
    "During the feed uses the logged start and end. After-feed rows are 0-30 and "
    "30-60 minutes from the feed end. If only a start was logged, the end is "
    "estimated from that start."
)
# monitored_seconds counts live, on-sock samples only. Zero means the sock was
# off, charging, or otherwise not reporting. A window with samples and no time
# below the warning level still prints the stats line, including 0s below.
FEED_WINDOW_NO_SOCK_DATA = "No sock data"


def _live_samples(
    readings: list[OwletReading],
) -> list[tuple[OwletReading, int]]:
    from app.oxygen_dip_summary import _live_monitored_samples

    return _live_monitored_samples(readings)


def _empty_window_stats(label: str) -> dict[str, Any]:
    return {
        "label": label,
        "monitored_seconds": 0,
        "seconds_below_warn": 0,
        "lowest_oxygen": None,
        "average_movement": None,
        "movement_share_percent": None,
        "movement_seconds": 0,
        "movement_sum": 0.0,
        "movement_samples_seconds": 0,
    }


def _accumulate_sample(
    stats: dict[str, Any],
    reading: OwletReading,
    span: int,
    *,
    o2_warn: int,
    movement_threshold: float,
) -> None:
    stats["monitored_seconds"] += span
    oxygen = reading.oxygen_saturation
    if oxygen is not None:
        oxygen_value = float(oxygen)
        if oxygen_value < o2_warn:
            stats["seconds_below_warn"] += span
        current_low = stats["lowest_oxygen"]
        stats["lowest_oxygen"] = (
            oxygen_value if current_low is None else min(float(current_low), oxygen_value)
        )
    if reading.movement is not None:
        movement = float(reading.movement)
        stats["movement_sum"] += movement * span
        stats["movement_samples_seconds"] += span
        if movement >= movement_threshold:
            stats["movement_seconds"] += span


def _finalize_window_stats(stats: dict[str, Any]) -> dict[str, Any]:
    movement_seconds = int(stats["movement_samples_seconds"])
    monitored = int(stats["monitored_seconds"])
    stats["average_movement"] = (
        None
        if movement_seconds <= 0
        else round(float(stats["movement_sum"]) / movement_seconds, 1)
    )
    stats["movement_share_percent"] = (
        None
        if monitored <= 0
        else round(100.0 * int(stats["movement_seconds"]) / monitored, 1)
    )
    if stats["lowest_oxygen"] is not None:
        stats["lowest_oxygen"] = round(float(stats["lowest_oxygen"]), 1)
    return stats


def _window_stats_for_range(
    samples: list[tuple[OwletReading, int]],
    start_at: datetime,
    end_at: datetime,
    *,
    label: str,
    o2_warn: int,
    movement_threshold: float,
) -> dict[str, Any]:
    stats = _empty_window_stats(label)
    window_start = _as_utc(start_at)
    window_end = _as_utc(end_at)
    if window_end <= window_start:
        return _finalize_window_stats(stats)
    for reading, span in samples:
        stamp = _as_utc(reading.recorded_at)
        if stamp < window_start or stamp >= window_end:
            continue
        _accumulate_sample(
            stats,
            reading,
            span,
            o2_warn=o2_warn,
            movement_threshold=movement_threshold,
        )
    return _finalize_window_stats(stats)


def _during_range(
    window: FeedWindow,
    *,
    now: datetime | None,
) -> tuple[datetime, datetime] | None:
    end_at = feed_window_end_for_overlap(window, now=now)
    if window.in_progress:
        if end_at <= window.start_at:
            return None
        return window.start_at, end_at
    if window.end_at is None:
        return None
    return window.start_at, window.end_at


def build_feed_window_summaries(
    *,
    readings: list[OwletReading],
    care_events: list[dict[str, Any]],
    o2_warn: int = DEFAULT_O2_WARN,
    tz: tzinfo | None = None,
    now: datetime | None = None,
    movement_threshold: float = FEED_MOVEMENT_PRESENT_THRESHOLD,
) -> list[dict[str, Any]]:
    samples = [
        (reading, span)
        for reading, span in _live_samples(readings)
        if not is_backfill_reading(reading) and not is_offline_reading(reading)
    ]
    summaries: list[dict[str, Any]] = []
    feeds = [
        event
        for event in care_events
        if str(event.get("kind") or "") == "Feeding" and resolve_feed_window(event, now=now)
    ]
    for group in group_feed_sessions(feeds, now=now):
        first = group[0]
        last = group[-1]
        first_window = resolve_feed_window(first, now=now)
        last_window = resolve_feed_window(last, now=now)
        if first_window is None or last_window is None:
            continue
        during_start = first_window.start_at
        during_end_range = _during_range(last_window, now=now)
        during_range = (
            None
            if during_end_range is None
            else (during_start, during_end_range[1])
        )
        during = (
            _window_stats_for_range(
                samples,
                during_range[0],
                during_range[1],
                label=FEED_SUMMARY_DURING_LABEL,
                o2_warn=o2_warn,
                movement_threshold=movement_threshold,
            )
            if during_range is not None
            else _finalize_window_stats(_empty_window_stats(FEED_SUMMARY_DURING_LABEL))
        )
        after_rows = []
        anchor = last_window.post_feed_anchor
        for start_minutes, end_minutes in FEED_POST_SUMMARY_BUCKETS:
            after_rows.append(
                _window_stats_for_range(
                    samples,
                    anchor + timedelta(minutes=start_minutes),
                    anchor + timedelta(minutes=end_minutes),
                    label=FEED_SUMMARY_AFTER_LABEL.format(
                        start=start_minutes, end=end_minutes
                    ),
                    o2_warn=o2_warn,
                    movement_threshold=movement_threshold,
                )
            )
        status = ""
        if last_window.in_progress:
            status = FEED_IN_PROGRESS_LABEL
        elif last_window.end_estimated:
            status = FEED_END_ESTIMATED_LABEL
        if len(group) == 1:
            label = format_feed_window_label(first, tz, now=now)
        else:
            from app.feed_units import PDF_FEED_SESSION_TOPUP_LABEL

            label = (
                f"{format_feed_window_label(first, tz, now=now)}; "
                f"{PDF_FEED_SESSION_TOPUP_LABEL} "
                f"{format_feed_window_label(last, tz, now=now)}"
            )
        summaries.append(
            {
                "event_id": first.get("id"),
                "label": label,
                "status": status,
                "end_estimated": last_window.end_estimated,
                "in_progress": last_window.in_progress,
                "during": during,
                "after": after_rows,
            }
        )
    return summaries


def format_feed_window_stats_cell(stats: dict[str, Any] | None, *, warn: int) -> str:
    if not stats or int(stats.get("monitored_seconds") or 0) <= 0:
        return FEED_WINDOW_NO_SOCK_DATA
    lowest = stats.get("lowest_oxygen")
    lowest_text = "—" if lowest is None else f"{float(lowest):.0f}%"
    movement = stats.get("average_movement")
    movement_text = "—" if movement is None else f"{float(movement):.0f}"
    share = stats.get("movement_share_percent")
    share_text = "—" if share is None else f"{float(share):.0f}% of time"
    return (
        f"{int(stats.get('seconds_below_warn') or 0)}s below {warn}%, "
        f"lowest O2 {lowest_text}, "
        f"avg movement {movement_text}, "
        f"movement {share_text}"
    )


def feed_summary_minutes_label(stats: dict[str, Any]) -> str:
    monitored = int(stats.get("monitored_seconds") or 0)
    if monitored <= 0:
        return "0"
    return f"{monitored / SECONDS_PER_MINUTE:.1f}"
