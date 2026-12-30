"""Shared daily oxygen metrics used by every section of the dip reports.

Lowest O2, time below threshold, coverage, and suspect-window membership are
computed once from live second-level readings so the daily, summary, and
weekly reports cannot disagree.
"""

from __future__ import annotations

from datetime import datetime, tzinfo
from typing import Any

from app.models import OwletReading
from app.oxygen_dip_summary import _live_monitored_samples
from app.oxygen_dips import (
    RawOxygenDip,
    _as_utc,
    dip_close_at,
    format_clock,
    is_backfill_reading,
    live_second_level_dips,
)
from app.quality import is_offline_reading

PERCENT_SCALE = 100.0
SECONDS_PER_MINUTE = 60
COVERAGE_PERCENT_DECIMALS = 1
LOWEST_O2_DECIMALS = 1


def live_day_readings(readings: list[OwletReading]) -> list[OwletReading]:
    live: list[OwletReading] = []
    for reading in readings:
        if is_backfill_reading(reading) or is_offline_reading(reading):
            continue
        if reading.oxygen_saturation is None:
            continue
        oxygen = float(reading.oxygen_saturation)
        if oxygen <= 0:
            continue
        live.append(reading)
    return live


def suspect_stretch_windows(
    dips: list[RawOxygenDip],
    suspect_keys: set[str] | None,
) -> list[tuple[datetime, datetime]]:
    if not suspect_keys:
        return []
    windows: list[tuple[datetime, datetime]] = []
    for dip in live_second_level_dips(dips):
        if _as_utc(dip.start_at).isoformat() not in suspect_keys:
            continue
        windows.append((_as_utc(dip.start_at), _as_utc(dip_close_at(dip))))
    return windows


def reading_in_windows(
    reading: OwletReading,
    windows: list[tuple[datetime, datetime]],
) -> bool:
    stamp = _as_utc(reading.recorded_at)
    return any(start <= stamp <= end for start, end in windows)


def lowest_oxygen_reading(
    readings: list[OwletReading],
    *,
    exclude_windows: list[tuple[datetime, datetime]] | None = None,
) -> tuple[float | None, datetime | None]:
    lowest: float | None = None
    lowest_at: datetime | None = None
    windows = exclude_windows or []
    for reading in live_day_readings(readings):
        if windows and reading_in_windows(reading, windows):
            continue
        oxygen = float(reading.oxygen_saturation)  # type: ignore[arg-type]
        recorded_at = _as_utc(reading.recorded_at)
        if lowest is None or oxygen < lowest or (
            oxygen == lowest and lowest_at is not None and recorded_at < lowest_at
        ):
            lowest = oxygen
            lowest_at = recorded_at
    return lowest, lowest_at


def reading_threshold_seconds(
    readings: list[OwletReading],
    *,
    o2_warn: int,
    o2_critical: int,
    exclude_windows: list[tuple[datetime, datetime]] | None = None,
) -> dict[str, int]:
    warn_seconds = 0
    critical_seconds = 0
    monitored_seconds = 0
    windows = exclude_windows or []
    for reading, span in _live_monitored_samples(readings):
        if windows and reading_in_windows(reading, windows):
            continue
        monitored_seconds += span
        oxygen = float(reading.oxygen_saturation)  # type: ignore[arg-type]
        if oxygen < o2_warn:
            warn_seconds += span
        if oxygen < o2_critical:
            critical_seconds += span
    return {
        "monitored_seconds": monitored_seconds,
        "seconds_below_warn": warn_seconds,
        "seconds_below_critical": critical_seconds,
    }


def coverage_percent(monitored_seconds: int, window_seconds: int) -> float:
    if window_seconds <= 0:
        return 0.0
    return round(PERCENT_SCALE * monitored_seconds / window_seconds, COVERAGE_PERCENT_DECIMALS)


def format_lowest_o2_value(
    oxygen: float | None,
    recorded_at: datetime | None,
    tz: tzinfo | None,
) -> str:
    if oxygen is None:
        return "-"
    text = f"{oxygen:.{LOWEST_O2_DECIMALS}f}%"
    if recorded_at is not None and tz is not None:
        text += f" at {format_clock(recorded_at, tz)}"
    return text


def lowest_o2_differs(
    overall: float | None,
    excluding: float | None,
) -> bool:
    if overall is None or excluding is None:
        return overall != excluding
    return round(float(overall), LOWEST_O2_DECIMALS) != round(
        float(excluding), LOWEST_O2_DECIMALS
    )


def build_day_oxygen_metrics(
    *,
    readings: list[OwletReading],
    dips: list[RawOxygenDip],
    suspect_keys: set[str] | None,
    o2_warn: int,
    o2_critical: int,
    window_seconds: int,
) -> dict[str, Any]:
    windows = suspect_stretch_windows(dips, suspect_keys)
    lowest, lowest_at = lowest_oxygen_reading(readings)
    excluding_lowest, excluding_at = lowest_oxygen_reading(
        readings, exclude_windows=windows
    )
    recorded = reading_threshold_seconds(
        readings, o2_warn=o2_warn, o2_critical=o2_critical
    )
    excluding = reading_threshold_seconds(
        readings,
        o2_warn=o2_warn,
        o2_critical=o2_critical,
        exclude_windows=windows,
    )
    monitored_seconds = int(recorded["monitored_seconds"])
    return {
        "lowest_oxygen": lowest,
        "lowest_oxygen_at": None if lowest_at is None else lowest_at.isoformat(),
        "lowest_oxygen_excluding_suspect": excluding_lowest,
        "lowest_oxygen_at_excluding_suspect": (
            None if excluding_at is None else excluding_at.isoformat()
        ),
        "lowest_excluding_suspect_differs": lowest_o2_differs(lowest, excluding_lowest),
        "monitored_seconds": monitored_seconds,
        "monitored_minutes": round(monitored_seconds / SECONDS_PER_MINUTE, 1),
        "coverage_percent": coverage_percent(monitored_seconds, window_seconds),
        "seconds_below_warn": int(recorded["seconds_below_warn"]),
        "seconds_below_critical": int(recorded["seconds_below_critical"]),
        "seconds_below_warn_excluding_suspect": int(excluding["seconds_below_warn"]),
        "seconds_below_critical_excluding_suspect": int(
            excluding["seconds_below_critical"]
        ),
        "window_seconds": window_seconds,
    }


def parse_metric_time(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return _as_utc(value)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return _as_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return None
