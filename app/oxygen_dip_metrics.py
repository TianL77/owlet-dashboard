"""Shared daily oxygen metrics used by every section of the dip reports.

Lowest O2, time below threshold, coverage, and suspect-window membership are
computed once from live second-level readings so the daily, summary, and
weekly reports cannot disagree.
"""

from __future__ import annotations

from datetime import datetime, timedelta, tzinfo
from typing import Any

from app.dip_notes import NOTE_MATCH_TOLERANCE_SECONDS, parse_note_time
from app.models import OwletReading
from app.oxygen_dip_summary import _live_monitored_samples
from app.oxygen_dips import (
    BACKFILL_SAMPLE_SECONDS,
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
SECONDS_PER_HOUR = 3600
COVERAGE_PERCENT_DECIMALS = 1
AVERAGED_HOURS_DECIMALS = 1
LOWEST_O2_DECIMALS = 1
SOCK_RECONNECT_SUSPECT_SECONDS = 60
HANDLING_READING_PAD_SECONDS = NOTE_MATCH_TOLERANCE_SECONDS
LOWEST_REASON_RECONNECT = "just after the sock reconnected"
LOWEST_REASON_HANDLING = "while being handled"
LOWEST_REASON_DISTORTED = "note says the reading may be distorted"
LOWEST_REASON_SUSPECT_STRETCH = "inside a suspect stretch"
WEEKLY_COVERAGE_PERCENT_DECIMALS = 0
WEEKLY_COVERAGE_AVERAGED_HOURS_DECIMALS = 0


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
        start = min(_as_utc(dip.start_at), _as_utc(dip.lowest_oxygen_at))
        end = max(_as_utc(dip_close_at(dip)), _as_utc(dip.lowest_oxygen_at))
        windows.append((start, end))
        for member in getattr(dip, "member_dips", None) or []:
            member_start = min(_as_utc(member.start_at), _as_utc(member.lowest_oxygen_at))
            member_end = max(_as_utc(dip_close_at(member)), _as_utc(member.lowest_oxygen_at))
            windows.append((member_start, member_end))
    return windows


def reading_in_windows(
    reading: OwletReading,
    windows: list[tuple[datetime, datetime]],
) -> bool:
    stamp = _as_utc(reading.recorded_at)
    return any(start <= stamp <= end for start, end in windows)


def reconnect_suspect_windows(
    readings: list[OwletReading],
) -> list[tuple[datetime, datetime]]:
    from app.oxygen_dip_flags import _return_to_live_moments

    window = timedelta(seconds=SOCK_RECONNECT_SUSPECT_SECONDS)
    return [(moment, moment + window) for moment in _return_to_live_moments(readings)]


def handling_suspect_windows(
    care_events: list[dict[str, Any]] | None,
) -> list[tuple[datetime, datetime]]:
    from app.oxygen_dip_flags import _handling_events

    pad = timedelta(seconds=HANDLING_READING_PAD_SECONDS)
    windows: list[tuple[datetime, datetime]] = []
    for event in _handling_events(care_events or []):
        moment = parse_note_time(event.get("at"))
        if moment is None:
            continue
        stamp = _as_utc(moment)
        windows.append((stamp - pad, stamp + pad))
    return windows


def suspect_reading_windows(
    *,
    readings: list[OwletReading],
    dips: list[RawOxygenDip],
    suspect_keys: set[str] | None,
    care_events: list[dict[str, Any]] | None = None,
) -> list[tuple[datetime, datetime]]:
    return (
        suspect_stretch_windows(dips, suspect_keys)
        + reconnect_suspect_windows(readings)
        + handling_suspect_windows(care_events)
    )


def lowest_reading_reasons(
    recorded_at: datetime | None,
    *,
    readings: list[OwletReading],
    care_events: list[dict[str, Any]] | None = None,
    suspect_windows: list[tuple[datetime, datetime]] | None = None,
) -> list[str]:
    if recorded_at is None:
        return []
    stamp = _as_utc(recorded_at)
    reasons: list[str] = []
    if any(start <= stamp <= end for start, end in reconnect_suspect_windows(readings)):
        reasons.append(LOWEST_REASON_RECONNECT)
    if any(start <= stamp <= end for start, end in handling_suspect_windows(care_events)):
        from app.oxygen_dip_flags import _handling_events, note_indicates_distorted_reading

        distorted = False
        for event in _handling_events(care_events or []):
            if not note_indicates_distorted_reading(str(event.get("note") or "")):
                continue
            moment = parse_note_time(event.get("at"))
            if moment is None:
                continue
            note_stamp = _as_utc(moment)
            pad = timedelta(seconds=HANDLING_READING_PAD_SECONDS)
            if note_stamp - pad <= stamp <= note_stamp + pad:
                distorted = True
                break
        reasons.append(LOWEST_REASON_DISTORTED if distorted else LOWEST_REASON_HANDLING)
    if any(start <= stamp <= end for start, end in (suspect_windows or [])):
        reasons.append(LOWEST_REASON_SUSPECT_STRETCH)
    return reasons


def averaged_coverage_seconds(readings: list[OwletReading]) -> int:
    ordered = sorted(
        (
            row
            for row in readings
            if is_backfill_reading(row) and not is_offline_reading(row)
        ),
        key=lambda row: _as_utc(row.recorded_at),
    )
    total = 0
    for index, reading in enumerate(ordered):
        nxt = ordered[index + 1] if index + 1 < len(ordered) else None
        span = BACKFILL_SAMPLE_SECONDS
        if nxt is not None:
            gap = int(
                (_as_utc(nxt.recorded_at) - _as_utc(reading.recorded_at)).total_seconds()
            )
            if 0 < gap < span:
                span = gap
        total += span
    return total


def format_coverage_value(
    live_percent: float,
    averaged_seconds: int,
) -> str:
    if averaged_seconds <= 0:
        return f"{live_percent:.{COVERAGE_PERCENT_DECIMALS}f}%"
    hours = round(averaged_seconds / SECONDS_PER_HOUR, AVERAGED_HOURS_DECIMALS)
    return (
        f"{live_percent:.{COVERAGE_PERCENT_DECIMALS}f}% live, "
        f"plus {hours:.{AVERAGED_HOURS_DECIMALS}f} h averaged"
    )


def format_coverage_value_short(
    live_percent: float,
    averaged_seconds: int,
) -> str:
    if averaged_seconds <= 0:
        return f"{live_percent:.{WEEKLY_COVERAGE_PERCENT_DECIMALS}f}%"
    hours = round(averaged_seconds / SECONDS_PER_HOUR, WEEKLY_COVERAGE_AVERAGED_HOURS_DECIMALS)
    return (
        f"{live_percent:.{WEEKLY_COVERAGE_PERCENT_DECIMALS}f}% live "
        f"+{hours:.{WEEKLY_COVERAGE_AVERAGED_HOURS_DECIMALS}f}h avg"
    )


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
    reasons: list[str] | None = None,
) -> str:
    if oxygen is None:
        return "-"
    text = f"{oxygen:.{LOWEST_O2_DECIMALS}f}%"
    if recorded_at is not None and tz is not None:
        text += f" at {format_clock(recorded_at, tz)}"
    if reasons:
        text += " (" + ", ".join(reasons) + ")"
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


def lowest_excluding_suspect_should_show(
    *,
    lowest: float | None,
    excluding: float | None,
    reasons: list[str] | None,
) -> bool:
    if excluding is None:
        return False
    if reasons:
        return True
    return lowest_o2_differs(lowest, excluding)


def build_day_oxygen_metrics(
    *,
    readings: list[OwletReading],
    dips: list[RawOxygenDip],
    suspect_keys: set[str] | None,
    o2_warn: int,
    o2_critical: int,
    window_seconds: int,
    care_events: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    windows = suspect_reading_windows(
        readings=readings,
        dips=dips,
        suspect_keys=suspect_keys,
        care_events=care_events,
    )
    stretch_windows = suspect_stretch_windows(dips, suspect_keys)
    lowest, lowest_at = lowest_oxygen_reading(readings)
    excluding_lowest, excluding_at = lowest_oxygen_reading(
        readings, exclude_windows=windows
    )
    reasons = lowest_reading_reasons(
        lowest_at,
        readings=readings,
        care_events=care_events,
        suspect_windows=stretch_windows,
    )
    averaged_seconds = averaged_coverage_seconds(readings)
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
        "lowest_excluding_suspect_differs": lowest_excluding_suspect_should_show(
            lowest=lowest,
            excluding=excluding_lowest,
            reasons=reasons,
        ),
        "lowest_oxygen_reasons": reasons,
        "suspect_windows": [
            (start.isoformat(), end.isoformat()) for start, end in windows
        ],
        "monitored_seconds": monitored_seconds,
        "monitored_minutes": round(monitored_seconds / SECONDS_PER_MINUTE, 1),
        "averaged_seconds": averaged_seconds,
        "coverage_percent": coverage_percent(monitored_seconds, window_seconds),
        "coverage_label": format_coverage_value(
            coverage_percent(monitored_seconds, window_seconds),
            averaged_seconds,
        ),
        "coverage_label_short": format_coverage_value_short(
            coverage_percent(monitored_seconds, window_seconds),
            averaged_seconds,
        ),
        "seconds_below_warn": int(recorded["seconds_below_warn"]),
        "seconds_below_critical": int(recorded["seconds_below_critical"]),
        "seconds_below_warn_excluding_suspect": int(excluding["seconds_below_warn"]),
        "seconds_below_critical_excluding_suspect": int(
            excluding["seconds_below_critical"]
        ),
        "window_seconds": window_seconds,
    }


def parse_suspect_windows(
    windows: list[tuple[datetime, datetime]] | list[tuple[str, str]] | None,
) -> list[tuple[datetime, datetime]]:
    parsed: list[tuple[datetime, datetime]] = []
    for item in windows or []:
        start = parse_metric_time(item[0])
        end = parse_metric_time(item[1])
        if start is None or end is None:
            continue
        parsed.append((start, end))
    return parsed


def parse_metric_time(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return _as_utc(value)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        return _as_utc(datetime.fromisoformat(value.replace("Z", "+00:00")))
    except ValueError:
        return None
