"""Individual raw oxygen dip-and-recovery detection.

Dashboard event lists still merge neighbouring 5-minute rollup buckets. This
module walks the stored readings themselves so a parent or doctor can see each
contiguous dip, the second it recovered, and whether a sensor gap or imported
Owlet history (10-minute averages) makes the timing approximate.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any, Literal

from app.analytics import (
    DEFAULT_O2_CRITICAL,
    DEFAULT_O2_WARN,
    MOVEMENT_AWAKE_THRESHOLD,
)
from app.models import HISTORY_SOURCE, OwletReading
from app.quality import is_offline_reading

# Live collector cadence; matches Settings.poll_interval_seconds default.
LIVE_POLL_INTERVAL_SECONDS = 5
# Backfilled Owlet history is stored as one reading per minute of a 10-minute average.
BACKFILL_SAMPLE_SECONDS = 60
BACKFILL_AVERAGE_WINDOW_SECONDS = 10 * 60
# Charts already break traces at this gap; a longer silence is missing data, not a dip.
READING_GAP_SECONDS = 90
# Neighbouring 5-minute rollup buckets merge into one dashboard "event".
EVENT_MERGE_GAP_SECONDS = 5 * 60
# Extra history loaded around a calendar day so a dip that starts before midnight
# or recovers after it still has recovery / gap context.
DAY_CONTEXT_PADDING = timedelta(minutes=30)
# Per-dip PDF traces include this much time before start and after recovery.
DIP_TRACE_PAD_SECONDS = LIVE_POLL_INTERVAL_SECONDS
TODAY_DATE_TOKEN = "today"
# Query end is exclusive; include the extraction second in today's partial window.
EXTRACTION_END_SLACK = timedelta(seconds=1)
MOVEMENT_SOURCE_RAW = "raw"
MOVEMENT_SOURCE_BUCKET = "bucket"

DipStatus = Literal["recovered", "unresolved", "interrupted_offline", "interrupted_gap"]


def _as_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def is_backfill_reading(reading: OwletReading) -> bool:
    return reading.raw.get("source") == HISTORY_SOURCE


def movement_source_from_prefs(prefs: dict[str, Any] | None) -> str:
    source = (prefs or {}).get("movement_source")
    return MOVEMENT_SOURCE_BUCKET if source == MOVEMENT_SOURCE_BUCKET else MOVEMENT_SOURCE_RAW


def movement_value(reading: OwletReading, movement_source: str) -> float | None:
    """Displayed movement, honouring the account preference. Zero is still, not missing."""
    if movement_source == MOVEMENT_SOURCE_BUCKET and reading.movement_bucket is not None:
        return float(reading.movement_bucket)
    if reading.movement is not None:
        return float(reading.movement)
    if reading.movement_bucket is not None:
        return float(reading.movement_bucket)
    return None


def sample_interval_seconds(reading: OwletReading) -> int:
    return BACKFILL_SAMPLE_SECONDS if is_backfill_reading(reading) else LIVE_POLL_INTERVAL_SECONDS


def _oxygen_is_low(reading: OwletReading, o2_warn: int) -> bool:
    return (
        reading.oxygen_saturation is not None
        and float(reading.oxygen_saturation) < o2_warn
        and not is_offline_reading(reading)
    )


@dataclass
class RawOxygenDip:
    start_at: datetime
    last_low_at: datetime
    recovery_at: datetime | None
    status: DipStatus
    duration_seconds: int
    lowest_oxygen: float
    lowest_oxygen_at: datetime
    heart_rate_at_lowest: float | None
    min_heart_rate: float | None
    max_heart_rate: float | None
    peak_movement: float | None
    movement_elevated: bool
    from_backfill: bool
    sample_count: int
    gap_before_next_seconds: int | None = None
    device_serial: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "start_at": _as_utc(self.start_at).isoformat(),
            "last_low_at": _as_utc(self.last_low_at).isoformat(),
            "recovery_at": None if self.recovery_at is None else _as_utc(self.recovery_at).isoformat(),
            "status": self.status,
            "duration_seconds": self.duration_seconds,
            "lowest_oxygen": self.lowest_oxygen,
            "lowest_oxygen_at": _as_utc(self.lowest_oxygen_at).isoformat(),
            "heart_rate_at_lowest": self.heart_rate_at_lowest,
            "min_heart_rate": self.min_heart_rate,
            "max_heart_rate": self.max_heart_rate,
            "peak_movement": self.peak_movement,
            "movement_elevated": self.movement_elevated,
            "from_backfill": self.from_backfill,
            "sample_count": self.sample_count,
            "gap_before_next_seconds": self.gap_before_next_seconds,
            "device_serial": self.device_serial,
        }


@dataclass
class OxygenDipEvent:
    start_at: datetime
    end_at: datetime
    lowest_oxygen: float
    dips: list[RawOxygenDip] = field(default_factory=list)
    from_backfill: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "start_at": _as_utc(self.start_at).isoformat(),
            "end_at": _as_utc(self.end_at).isoformat(),
            "lowest_oxygen": self.lowest_oxygen,
            "from_backfill": self.from_backfill,
            "dip_count": len(self.dips),
            "dips": [dip.to_dict() for dip in self.dips],
        }


@dataclass
class _OpenDip:
    start_at: datetime
    last_low_at: datetime
    lowest_oxygen: float
    lowest_oxygen_at: datetime
    heart_rate_at_lowest: float | None
    min_heart_rate: float | None
    max_heart_rate: float | None
    peak_movement: float | None
    from_backfill: bool
    sample_count: int
    device_serial: str
    last_interval_seconds: int


def _update_open_dip(open_dip: _OpenDip, reading: OwletReading, movement_source: str) -> None:
    oxygen = float(reading.oxygen_saturation)  # type: ignore[arg-type]
    recorded_at = _as_utc(reading.recorded_at)
    open_dip.last_low_at = recorded_at
    open_dip.sample_count += 1
    open_dip.last_interval_seconds = sample_interval_seconds(reading)
    if is_backfill_reading(reading):
        open_dip.from_backfill = True
    if oxygen < open_dip.lowest_oxygen:
        open_dip.lowest_oxygen = oxygen
        open_dip.lowest_oxygen_at = recorded_at
        open_dip.heart_rate_at_lowest = (
            None if reading.heart_rate is None else float(reading.heart_rate)
        )
    if reading.heart_rate is not None and float(reading.heart_rate) > 0:
        heart_rate = float(reading.heart_rate)
        open_dip.min_heart_rate = (
            heart_rate if open_dip.min_heart_rate is None else min(open_dip.min_heart_rate, heart_rate)
        )
        open_dip.max_heart_rate = (
            heart_rate if open_dip.max_heart_rate is None else max(open_dip.max_heart_rate, heart_rate)
        )
    move = movement_value(reading, movement_source)
    if move is not None:
        open_dip.peak_movement = move if open_dip.peak_movement is None else max(open_dip.peak_movement, move)


def _close_dip(
    open_dip: _OpenDip,
    *,
    status: DipStatus,
    recovery_at: datetime | None,
    end_at: datetime,
) -> RawOxygenDip:
    duration = int(max(0, (_as_utc(end_at) - _as_utc(open_dip.start_at)).total_seconds()))
    if duration == 0:
        duration = open_dip.last_interval_seconds
    peak = open_dip.peak_movement
    return RawOxygenDip(
        start_at=open_dip.start_at,
        last_low_at=open_dip.last_low_at,
        recovery_at=recovery_at,
        status=status,
        duration_seconds=duration,
        lowest_oxygen=open_dip.lowest_oxygen,
        lowest_oxygen_at=open_dip.lowest_oxygen_at,
        heart_rate_at_lowest=open_dip.heart_rate_at_lowest,
        min_heart_rate=open_dip.min_heart_rate,
        max_heart_rate=open_dip.max_heart_rate,
        peak_movement=peak,
        movement_elevated=peak is not None and peak >= MOVEMENT_AWAKE_THRESHOLD,
        from_backfill=open_dip.from_backfill,
        sample_count=open_dip.sample_count,
        device_serial=open_dip.device_serial,
    )


def find_raw_oxygen_dips(
    readings: list[OwletReading],
    *,
    o2_warn: int = DEFAULT_O2_WARN,
    movement_source: str = MOVEMENT_SOURCE_RAW,
) -> list[RawOxygenDip]:
    """Walk readings in time order and emit each contiguous below-threshold run.

    Offline rows and gaps longer than READING_GAP_SECONDS close an open dip as
    interrupted so a disconnect is never counted as continuous low oxygen.
    """
    ordered = sorted(readings, key=lambda row: _as_utc(row.recorded_at))
    dips: list[RawOxygenDip] = []
    open_dip: _OpenDip | None = None
    previous: OwletReading | None = None

    def close(status: DipStatus, recovery_at: datetime | None, end_at: datetime) -> None:
        nonlocal open_dip
        if open_dip is None:
            return
        dips.append(_close_dip(open_dip, status=status, recovery_at=recovery_at, end_at=end_at))
        open_dip = None

    for reading in ordered:
        recorded_at = _as_utc(reading.recorded_at)
        if previous is not None:
            gap = (recorded_at - _as_utc(previous.recorded_at)).total_seconds()
            if gap > READING_GAP_SECONDS:
                close("interrupted_gap", None, _as_utc(previous.recorded_at) + timedelta(
                    seconds=sample_interval_seconds(previous)
                ))
        previous = reading

        if is_offline_reading(reading) or reading.oxygen_saturation is None:
            close("interrupted_offline", None, recorded_at)
            continue

        if _oxygen_is_low(reading, o2_warn):
            if open_dip is None:
                oxygen = float(reading.oxygen_saturation)
                heart = None if reading.heart_rate is None else float(reading.heart_rate)
                move = movement_value(reading, movement_source)
                open_dip = _OpenDip(
                    start_at=recorded_at,
                    last_low_at=recorded_at,
                    lowest_oxygen=oxygen,
                    lowest_oxygen_at=recorded_at,
                    heart_rate_at_lowest=heart,
                    min_heart_rate=heart if heart is not None and heart > 0 else None,
                    max_heart_rate=heart if heart is not None and heart > 0 else None,
                    peak_movement=move,
                    from_backfill=is_backfill_reading(reading),
                    sample_count=1,
                    device_serial=reading.device_serial,
                    last_interval_seconds=sample_interval_seconds(reading),
                )
            else:
                _update_open_dip(open_dip, reading, movement_source)
            continue

        close("recovered", recorded_at, recorded_at)

    if open_dip is not None:
        close(
            "unresolved",
            None,
            open_dip.last_low_at + timedelta(seconds=open_dip.last_interval_seconds),
        )

    for index, dip in enumerate(dips[:-1]):
        nxt = dips[index + 1]
        if dip.recovery_at is not None:
            dip.gap_before_next_seconds = int(
                max(0, (_as_utc(nxt.start_at) - _as_utc(dip.recovery_at)).total_seconds())
            )
        else:
            dip.gap_before_next_seconds = int(
                max(0, (_as_utc(nxt.start_at) - _as_utc(dip.last_low_at)).total_seconds())
            )
    return dips


def group_dips_into_events(dips: list[RawOxygenDip]) -> list[OxygenDipEvent]:
    """Merge raw dips whose recovery-to-next-start gap is under one 5-minute bucket."""
    events: list[OxygenDipEvent] = []
    for dip in dips:
        dip_end = dip.recovery_at or dip.last_low_at
        if events:
            previous = events[-1]
            gap = (_as_utc(dip.start_at) - _as_utc(previous.end_at)).total_seconds()
            if gap < EVENT_MERGE_GAP_SECONDS:
                previous.dips.append(dip)
                previous.end_at = dip_end
                previous.lowest_oxygen = min(previous.lowest_oxygen, dip.lowest_oxygen)
                previous.from_backfill = previous.from_backfill or dip.from_backfill
                continue
        events.append(
            OxygenDipEvent(
                start_at=dip.start_at,
                end_at=dip_end,
                lowest_oxygen=dip.lowest_oxygen,
                dips=[dip],
                from_backfill=dip.from_backfill,
            )
        )
    return events


def dips_overlapping_window(
    dips: list[RawOxygenDip], start: datetime, end: datetime
) -> list[RawOxygenDip]:
    window_start = _as_utc(start)
    window_end = _as_utc(end)
    kept: list[RawOxygenDip] = []
    for dip in dips:
        dip_end = dip.recovery_at or dip.last_low_at
        if _as_utc(dip.start_at) < window_end and _as_utc(dip_end) >= window_start:
            kept.append(dip)
    return kept


def local_day_bounds(day: date | datetime, tz: tzinfo) -> tuple[datetime, datetime]:
    """Inclusive start and exclusive end of a local calendar day, as UTC."""
    if isinstance(day, datetime):
        local_date = day.astimezone(tz).date() if day.tzinfo else day.date()
    else:
        local_date = day
    start_local = datetime(local_date.year, local_date.month, local_date.day, tzinfo=tz)
    end_local = start_local + timedelta(days=1)
    return start_local.astimezone(UTC), end_local.astimezone(UTC)


def dip_trace_window(dip: RawOxygenDip) -> tuple[datetime, datetime]:
    """Inclusive chart window: 5s before dip start through 5s after recovery or close."""
    start = _as_utc(dip.start_at) - timedelta(seconds=DIP_TRACE_PAD_SECONDS)
    close_at = dip.recovery_at if dip.recovery_at is not None else dip.last_low_at
    end = _as_utc(close_at) + timedelta(seconds=DIP_TRACE_PAD_SECONDS)
    return start, end


def format_clock(moment: datetime | None, tz: tzinfo) -> str:
    if moment is None:
        return "—"
    local = _as_utc(moment).astimezone(tz)
    return local.strftime("%H:%M:%S")


def timezone_label(tz: tzinfo) -> str:
    key = getattr(tz, "key", None)
    if isinstance(key, str) and key:
        return key
    offset = datetime.now(tz).utcoffset() or timedelta(0)
    total = int(offset.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    hours, remainder = divmod(total, 3600)
    minutes = remainder // 60
    return f"UTC{sign}{hours:02d}:{minutes:02d}"


def build_dip_report(
    readings: list[OwletReading],
    *,
    o2_warn: int = DEFAULT_O2_WARN,
    o2_critical: int = DEFAULT_O2_CRITICAL,
    movement_source: str = MOVEMENT_SOURCE_RAW,
    day_start: datetime | None = None,
    day_end: datetime | None = None,
) -> dict[str, Any]:
    dips = find_raw_oxygen_dips(readings, o2_warn=o2_warn, movement_source=movement_source)
    if day_start is not None and day_end is not None:
        dips = [
            dip
            for dip in dips
            if day_start <= _as_utc(dip.start_at) < day_end
        ]
        # Recompute gaps among the day's dips only.
        for index, dip in enumerate(dips):
            if index == len(dips) - 1:
                dip.gap_before_next_seconds = None
            else:
                nxt = dips[index + 1]
                anchor = dip.recovery_at or dip.last_low_at
                dip.gap_before_next_seconds = int(
                    max(0, (_as_utc(nxt.start_at) - _as_utc(anchor)).total_seconds())
                )
    events = group_dips_into_events(dips)
    lowest = min((dip.lowest_oxygen for dip in dips), default=None)
    day_readings = readings
    if day_start is not None and day_end is not None:
        day_readings = [
            row for row in readings if day_start <= _as_utc(row.recorded_at) < day_end
        ]
    contains_backfill = any(is_backfill_reading(row) for row in day_readings)
    return {
        "o2_warn": o2_warn,
        "o2_critical": o2_critical,
        "movement_source": movement_source,
        "event_count": len(events),
        "raw_dip_count": len(dips),
        "lowest_oxygen": lowest,
        "contains_backfill": contains_backfill,
        "events": events,
        "dips": dips,
        "readings": readings,
        "day_readings": day_readings,
    }
