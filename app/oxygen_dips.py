"""Individual raw oxygen dip-and-recovery detection.

Dashboard event lists still merge neighbouring 5-minute rollup buckets. This
module walks the stored readings themselves so a parent or doctor can see each
contiguous dip, the second it recovered, and whether a sensor gap or imported
Owlet history (10-minute averages) makes the timing approximate.

High-movement samples (raw ``movement >= 15``) cannot start a dip on their own,
so a stretch made only of motion artifacts is excluded. Once a quiet low-O2
sample has opened a stretch, later motion samples stay inside that stretch
whenever oxygen is still below the warning threshold, so a brief wriggle does
not chop a prolonged desaturation into short pieces. Each stretch records
duration, nadir, seconds below the critical threshold, recovery time from
nadir, and how many seconds had elevated movement. Awake dips stay included,
and each dip records which sleep states were present.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta, tzinfo
from typing import Any, Literal

from app.analytics import (
    DEFAULT_O2_CRITICAL,
    DEFAULT_O2_WARN,
    MOVEMENT_AWAKE_THRESHOLD,
    sleep_state_label,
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
# Raw accelerometer scale is 0-185; bucket is Owlet's normalized 0-100 level.
MOVEMENT_ARTIFACT_THRESHOLD = 15
MOVEMENT_RAW_FULL_SCALE = 185
MOVEMENT_BUCKET_FULL_SCALE = 100
MOVEMENT_ARTIFACT_BUCKET_THRESHOLD = round(
    MOVEMENT_ARTIFACT_THRESHOLD * MOVEMENT_BUCKET_FULL_SCALE / MOVEMENT_RAW_FULL_SCALE
)
SUMMARY_MIN_DURATION_SECONDS = 45
MIN_DURATION_SECONDS_MAX = 3600
# Stretches whose recovery-to-next-start gap is at most this long form one episode.
EPISODE_RECOVERY_GAP_SECONDS = 60
# Post-feed analysis uses six 30-minute buckets covering three hours after a feed.
FEED_CYCLE_BUCKET_MINUTES = 30
FEED_CYCLE_BUCKET_COUNT = 6
FEED_CYCLE_WINDOW_MINUTES = FEED_CYCLE_BUCKET_MINUTES * FEED_CYCLE_BUCKET_COUNT
# When no feeds are logged, estimate cycles from these local clock hours.
ESTIMATED_FEED_ANCHOR_HOURS = (0, 3, 6, 9, 12, 15, 18, 21)
SECONDS_PER_HOUR = 3600
SECONDS_PER_MINUTE = 60
CARE_EVENT_FEED_KIND = "Feeding"
SLEEP_STATE_DISPLAY_ORDER = ("1", "8", "15", "0")
SLEEP_STATE_DISPLAY_LABELS = {
    "0": "Inactive",
    "1": "Awake",
    "8": "Light sleep",
    "15": "Deep sleep",
}

DipStatus = Literal[
    "recovered",
    "unresolved",
    "interrupted_offline",
    "interrupted_gap",
    "interrupted_motion",
]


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


def is_motion_artifact(reading: OwletReading) -> bool:
    """True when the sample is too motion-affected to time a clean O2 dip.

    Prefer the raw 0-185 ``movement`` value. Fall back to the 0-100 bucket only
    when raw movement is missing, using the scaled equivalent of the raw cutoff.
    """
    if reading.movement is not None:
        return float(reading.movement) >= MOVEMENT_ARTIFACT_THRESHOLD
    if reading.movement_bucket is not None:
        return float(reading.movement_bucket) >= MOVEMENT_ARTIFACT_BUCKET_THRESHOLD
    return False


def sample_interval_seconds(reading: OwletReading) -> int:
    return BACKFILL_SAMPLE_SECONDS if is_backfill_reading(reading) else LIVE_POLL_INTERVAL_SECONDS


def _oxygen_is_low(reading: OwletReading, o2_warn: int) -> bool:
    return (
        reading.oxygen_saturation is not None
        and float(reading.oxygen_saturation) < o2_warn
        and not is_offline_reading(reading)
    )


def normalized_sleep_state(reading: OwletReading) -> str | None:
    if reading.sleep_state is None:
        return None
    return str(reading.sleep_state)


def sleep_state_display_label(value: str | int | float | None) -> str:
    if value is None:
        return "Unknown"
    key = str(value)
    if key in SLEEP_STATE_DISPLAY_LABELS:
        return SLEEP_STATE_DISPLAY_LABELS[key]
    raw = sleep_state_label(value)
    return raw[:1].upper() + raw[1:] if raw else "Unknown"


def format_sleep_state_summary(seconds_by_state: dict[str, int]) -> str:
    present = [
        (SLEEP_STATE_DISPLAY_LABELS.get(key, sleep_state_display_label(key)), seconds)
        for key in SLEEP_STATE_DISPLAY_ORDER
        if (seconds := int(seconds_by_state.get(key) or 0)) > 0
    ]
    extra = [
        (sleep_state_display_label(key), int(seconds))
        for key, seconds in seconds_by_state.items()
        if key not in SLEEP_STATE_DISPLAY_LABELS and int(seconds) > 0
    ]
    present.extend(extra)
    if not present:
        return "Unknown"
    if len(present) == 1:
        return present[0][0]
    return ", ".join(f"{label} {seconds}s" for label, seconds in present)


def resolve_report_timezone(name: str | None, prefs: dict | None = None) -> tzinfo:
    """Honor a browser IANA zone; otherwise use the dashboard display timezone."""
    from app.config import display_timezone, zoneinfo_from_name

    requested = zoneinfo_from_name(name)
    if requested is not None:
        return requested
    return display_timezone(prefs)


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
    ended_at_motion: bool = False
    motion_at: datetime | None = None
    sleep_state_seconds: dict[str, int] = field(default_factory=dict)
    sleep_state_summary: str = "Unknown"
    seconds_below_critical: int = 0
    recovery_seconds: int | None = None
    elevated_movement_seconds: int = 0
    quiet_low_seconds: int = 0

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
            "ended_at_motion": self.ended_at_motion,
            "motion_trimmed": self.ended_at_motion,
            "motion_at": None if self.motion_at is None else _as_utc(self.motion_at).isoformat(),
            "sleep_state_seconds": dict(self.sleep_state_seconds),
            "sleep_state_summary": self.sleep_state_summary,
            "seconds_below_critical": self.seconds_below_critical,
            "recovery_seconds": self.recovery_seconds,
            "elevated_movement_seconds": self.elevated_movement_seconds,
            "quiet_low_seconds": self.quiet_low_seconds,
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
    sleep_state_seconds: dict[str, int] = field(default_factory=dict)
    seconds_below_critical: int = 0
    elevated_movement_seconds: int = 0
    quiet_low_seconds: int = 0
    o2_critical: int = DEFAULT_O2_CRITICAL


def _add_sleep_seconds(open_dip: _OpenDip, reading: OwletReading) -> None:
    state = normalized_sleep_state(reading)
    if state is None:
        return
    open_dip.sleep_state_seconds[state] = (
        open_dip.sleep_state_seconds.get(state, 0) + sample_interval_seconds(reading)
    )


def _record_stretch_sample_stats(open_dip: _OpenDip, reading: OwletReading) -> None:
    interval = sample_interval_seconds(reading)
    oxygen = float(reading.oxygen_saturation)  # type: ignore[arg-type]
    if oxygen < open_dip.o2_critical:
        open_dip.seconds_below_critical += interval
    if is_motion_artifact(reading):
        open_dip.elevated_movement_seconds += interval
    else:
        open_dip.quiet_low_seconds += interval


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
    _add_sleep_seconds(open_dip, reading)
    _record_stretch_sample_stats(open_dip, reading)


def _close_dip(
    open_dip: _OpenDip,
    *,
    status: DipStatus,
    recovery_at: datetime | None,
    end_at: datetime,
    ended_at_motion: bool = False,
    motion_at: datetime | None = None,
) -> RawOxygenDip:
    duration = int(max(0, (_as_utc(end_at) - _as_utc(open_dip.start_at)).total_seconds()))
    if duration == 0:
        duration = open_dip.last_interval_seconds
    peak = open_dip.peak_movement
    sleep_seconds = dict(open_dip.sleep_state_seconds)
    recovery_seconds = None
    if recovery_at is not None:
        recovery_seconds = int(
            max(0, (_as_utc(recovery_at) - _as_utc(open_dip.lowest_oxygen_at)).total_seconds())
        )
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
        ended_at_motion=ended_at_motion,
        motion_at=motion_at,
        sleep_state_seconds=sleep_seconds,
        sleep_state_summary=format_sleep_state_summary(sleep_seconds),
        seconds_below_critical=open_dip.seconds_below_critical,
        recovery_seconds=recovery_seconds,
        elevated_movement_seconds=open_dip.elevated_movement_seconds,
        quiet_low_seconds=open_dip.quiet_low_seconds,
    )


def _new_open_dip(
    reading: OwletReading,
    *,
    o2_critical: int,
    movement_source: str,
) -> _OpenDip:
    recorded_at = _as_utc(reading.recorded_at)
    oxygen = float(reading.oxygen_saturation)  # type: ignore[arg-type]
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
        o2_critical=o2_critical,
    )
    _add_sleep_seconds(open_dip, reading)
    _record_stretch_sample_stats(open_dip, reading)
    return open_dip


def _motion_lows_lead_into(
    pending: list[OwletReading],
    reading: OwletReading,
) -> bool:
    if not pending:
        return False
    previous_at = _as_utc(pending[-1].recorded_at)
    gap = (_as_utc(reading.recorded_at) - previous_at).total_seconds()
    return 0 < gap <= READING_GAP_SECONDS


def find_raw_oxygen_dips(
    readings: list[OwletReading],
    *,
    o2_warn: int = DEFAULT_O2_WARN,
    o2_critical: int = DEFAULT_O2_CRITICAL,
    movement_source: str = MOVEMENT_SOURCE_RAW,
) -> list[RawOxygenDip]:
    """Walk readings in time order and emit each contiguous below-threshold run.

    Offline rows and gaps longer than READING_GAP_SECONDS close an open dip as
    interrupted so a disconnect is never counted as continuous low oxygen.
    A motion-artifact sample cannot start a stretch. Once a quiet low-O2 sample
    has opened a stretch, later motion samples stay inside it while oxygen is
    still below the warning threshold. A motion sample at or above the warning
    threshold ends the open stretch. Contiguous motion lows immediately before
    that quiet opener stay with the stretch, so the event lowest and graph
    window still include the lowest reading of the run.
    """
    ordered = sorted(readings, key=lambda row: _as_utc(row.recorded_at))
    dips: list[RawOxygenDip] = []
    open_dip: _OpenDip | None = None
    previous: OwletReading | None = None
    pending_motion_lows: list[OwletReading] = []

    def close(
        status: DipStatus,
        recovery_at: datetime | None,
        end_at: datetime,
        *,
        ended_at_motion: bool = False,
        motion_at: datetime | None = None,
    ) -> None:
        nonlocal open_dip
        if open_dip is None:
            return
        dips.append(
            _close_dip(
                open_dip,
                status=status,
                recovery_at=recovery_at,
                end_at=end_at,
                ended_at_motion=ended_at_motion,
                motion_at=motion_at,
            )
        )
        open_dip = None

    for reading in ordered:
        recorded_at = _as_utc(reading.recorded_at)
        if previous is not None:
            gap = (recorded_at - _as_utc(previous.recorded_at)).total_seconds()
            if gap > READING_GAP_SECONDS:
                close("interrupted_gap", None, _as_utc(previous.recorded_at) + timedelta(
                    seconds=sample_interval_seconds(previous)
                ))
                pending_motion_lows.clear()
        previous = reading

        if is_offline_reading(reading) or reading.oxygen_saturation is None:
            close("interrupted_offline", None, recorded_at)
            pending_motion_lows.clear()
            continue

        oxygen_is_low = _oxygen_is_low(reading, o2_warn)
        motion_artifact = is_motion_artifact(reading)

        if oxygen_is_low:
            if open_dip is None:
                if motion_artifact:
                    # Pure motion artifacts cannot start a stretch.
                    if pending_motion_lows and not _motion_lows_lead_into(
                        pending_motion_lows, reading
                    ):
                        pending_motion_lows.clear()
                    pending_motion_lows.append(reading)
                    continue
                if _motion_lows_lead_into(pending_motion_lows, reading):
                    open_dip = _new_open_dip(
                        pending_motion_lows[0],
                        o2_critical=o2_critical,
                        movement_source=movement_source,
                    )
                    for pending in pending_motion_lows[1:]:
                        _update_open_dip(open_dip, pending, movement_source)
                    _update_open_dip(open_dip, reading, movement_source)
                else:
                    open_dip = _new_open_dip(
                        reading,
                        o2_critical=o2_critical,
                        movement_source=movement_source,
                    )
                pending_motion_lows.clear()
            else:
                # Keep brief motion inside an already-open low-O2 stretch.
                _update_open_dip(open_dip, reading, movement_source)
            continue

        pending_motion_lows.clear()
        if motion_artifact and open_dip is not None:
            close(
                "interrupted_motion",
                None,
                recorded_at,
                ended_at_motion=True,
                motion_at=recorded_at,
            )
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
        anchor = dip.recovery_at or dip.motion_at or dip.last_low_at
        dip.gap_before_next_seconds = int(
            max(0, (_as_utc(nxt.start_at) - _as_utc(anchor)).total_seconds())
        )
    return dips


def group_dips_into_events(dips: list[RawOxygenDip]) -> list[OxygenDipEvent]:
    """Merge raw dips whose recovery-to-next-start gap is under one 5-minute bucket."""
    events: list[OxygenDipEvent] = []
    for dip in dips:
        dip_end = dip.recovery_at or dip.motion_at or dip.last_low_at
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
        dip_end = dip.recovery_at or dip.motion_at or dip.last_low_at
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


def dip_close_at(dip: RawOxygenDip) -> datetime:
    if dip.recovery_at is not None:
        return dip.recovery_at
    if dip.motion_at is not None:
        return dip.motion_at
    return dip.last_low_at


def dip_trace_window(dip: RawOxygenDip) -> tuple[datetime, datetime]:
    """Inclusive chart window: 5s before dip start through 5s after recovery or close."""
    start_at = min(_as_utc(dip.start_at), _as_utc(dip.lowest_oxygen_at))
    end_at = max(_as_utc(dip_close_at(dip)), _as_utc(dip.lowest_oxygen_at))
    start = start_at - timedelta(seconds=DIP_TRACE_PAD_SECONDS)
    end = end_at + timedelta(seconds=DIP_TRACE_PAD_SECONDS)
    return start, end


def trace_sample_payload(reading: OwletReading, movement_source: str) -> dict[str, Any]:
    state = normalized_sleep_state(reading)
    return {
        "recorded_at": _as_utc(reading.recorded_at).isoformat(),
        "oxygen_saturation": None if reading.oxygen_saturation is None else float(reading.oxygen_saturation),
        "heart_rate": None if reading.heart_rate is None else float(reading.heart_rate),
        "movement": None if reading.movement is None else float(reading.movement),
        "movement_bucket": None if reading.movement_bucket is None else float(reading.movement_bucket),
        "movement_value": movement_value(reading, movement_source),
        "sleep_state": state,
        "sleep_state_label": sleep_state_display_label(state),
        "motion_artifact": is_motion_artifact(reading),
    }


def dip_trace_samples(
    dip: RawOxygenDip,
    readings: list[OwletReading],
    *,
    movement_source: str = MOVEMENT_SOURCE_RAW,
) -> list[dict[str, Any]]:
    start, end = dip_trace_window(dip)
    samples: list[dict[str, Any]] = []
    for reading in readings:
        recorded_at = _as_utc(reading.recorded_at)
        if start <= recorded_at <= end and not is_offline_reading(reading):
            samples.append(trace_sample_payload(reading, movement_source))
    return samples


def format_clock(moment: datetime | None, tz: tzinfo) -> str:
    if moment is None:
        return "—"
    local = _as_utc(moment).astimezone(tz)
    return local.strftime("%H:%M:%S")


def timezone_label(tz: tzinfo) -> str:
    key = getattr(tz, "key", None)
    offset = datetime.now(tz).utcoffset() or timedelta(0)
    total = int(offset.total_seconds())
    sign = "+" if total >= 0 else "-"
    total = abs(total)
    hours, remainder = divmod(total, 3600)
    minutes = remainder // 60
    offset_label = f"UTC{sign}{hours:02d}:{minutes:02d}"
    if isinstance(key, str) and key:
        return f"{key} / {offset_label}"
    return offset_label


def filter_dips_by_clean_duration(
    dips: list[RawOxygenDip], min_duration_seconds: int
) -> list[RawOxygenDip]:
    if min_duration_seconds <= 0:
        return list(dips)
    from app.oxygen_dip_clusters import stretch_meets_min_duration

    return [dip for dip in dips if stretch_meets_min_duration(dip, min_duration_seconds)]


def live_second_level_dips(dips: list[RawOxygenDip]) -> list[RawOxygenDip]:
    """Imported 10-minute averages cannot contribute second-level duration stats."""
    return [dip for dip in dips if not dip.from_backfill]


def build_dip_report(
    readings: list[OwletReading],
    *,
    o2_warn: int = DEFAULT_O2_WARN,
    o2_critical: int = DEFAULT_O2_CRITICAL,
    movement_source: str = MOVEMENT_SOURCE_RAW,
    day_start: datetime | None = None,
    day_end: datetime | None = None,
    min_duration_seconds: int = 0,
    care_events: list[dict[str, Any]] | None = None,
    tz: tzinfo | None = None,
) -> dict[str, Any]:
    dips = find_raw_oxygen_dips(
        readings,
        o2_warn=o2_warn,
        o2_critical=o2_critical,
        movement_source=movement_source,
    )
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
                anchor = dip.recovery_at or dip.motion_at or dip.last_low_at
                dip.gap_before_next_seconds = int(
                    max(0, (_as_utc(nxt.start_at) - _as_utc(anchor)).total_seconds())
                )
    raw_dip_count = len(dips)
    raw_dips = list(dips)
    from app.oxygen_dip_clusters import group_dips_into_stretches

    stretches = group_dips_into_stretches(raw_dips)
    unfiltered_stretches = list(stretches)
    if min_duration_seconds >= SUMMARY_MIN_DURATION_SECONDS:
        stretches = [stretch for stretch in stretches if not stretch.from_backfill]
    stretches = [
        stretch
        for stretch in stretches
        if filter_dips_by_clean_duration([stretch], min_duration_seconds)
    ]
    dips = stretches
    events = group_dips_into_events(raw_dips)
    day_readings = readings
    if day_start is not None and day_end is not None:
        day_readings = [
            row for row in readings if day_start <= _as_utc(row.recorded_at) < day_end
        ]
    contains_backfill = any(is_backfill_reading(row) for row in day_readings)
    from app.oxygen_dip_findings import build_key_findings
    from app.oxygen_dip_flags import assess_dips_suspect_flags, suspect_start_keys
    from app.oxygen_dip_summary import build_executive_summary

    flag_readings = day_readings if day_start is not None else readings
    suspect_assessments = assess_dips_suspect_flags(
        raw_dips,
        readings=readings,
        care_events=care_events or [],
        movement_source=movement_source,
    )
    listed_assessments = _stretch_assessments(dips, suspect_assessments)
    executive_summary = build_executive_summary(
        readings=flag_readings,
        feed_readings=readings,
        dips=unfiltered_stretches,
        listed_dips=dips,
        o2_warn=o2_warn,
        o2_critical=o2_critical,
        care_events=care_events or [],
        tz=tz or UTC,
        day_start=day_start,
        day_end=day_end,
        movement_source=movement_source,
        suspect_keys=suspect_start_keys(
            _stretch_assessments(unfiltered_stretches, suspect_assessments)
        ),
    )
    from app.oxygen_dip_metrics import build_day_oxygen_metrics
    from app.oxygen_dip_notes import care_events_for_report_day

    report_events = care_events_for_report_day(
        care_events or [],
        day_start=day_start,
        day_end=day_end,
        dips=raw_dips,
    )
    window_seconds = 0
    if day_start is not None and day_end is not None:
        window_seconds = max(0, int((_as_utc(day_end) - _as_utc(day_start)).total_seconds()))
    day_metrics = build_day_oxygen_metrics(
        readings=flag_readings,
        dips=unfiltered_stretches,
        suspect_keys=suspect_start_keys(
            _stretch_assessments(unfiltered_stretches, suspect_assessments)
        ),
        o2_warn=o2_warn,
        o2_critical=o2_critical,
        window_seconds=window_seconds,
        care_events=care_events or [],
    )
    report = {
        "o2_warn": o2_warn,
        "o2_critical": o2_critical,
        "movement_source": movement_source,
        "event_count": len(events),
        "raw_dip_count": raw_dip_count,
        "filtered_dip_count": len(dips),
        "min_duration_seconds": min_duration_seconds,
        "lowest_oxygen": day_metrics["lowest_oxygen"],
        "lowest_oxygen_at": day_metrics["lowest_oxygen_at"],
        "lowest_oxygen_excluding_suspect": day_metrics["lowest_oxygen_excluding_suspect"],
        "lowest_oxygen_at_excluding_suspect": day_metrics[
            "lowest_oxygen_at_excluding_suspect"
        ],
        "lowest_excluding_suspect_differs": day_metrics["lowest_excluding_suspect_differs"],
        "lowest_oxygen_reasons": day_metrics.get("lowest_oxygen_reasons") or [],
        "coverage_label": day_metrics.get("coverage_label"),
        "day_metrics": day_metrics,
        "contains_backfill": contains_backfill,
        "events": events,
        "dips": dips,
        "raw_dips": raw_dips,
        "readings": readings,
        "day_readings": day_readings,
        "movement_artifact_threshold": MOVEMENT_ARTIFACT_THRESHOLD,
        "executive_summary": executive_summary,
        "care_events": report_events,
        "dip_notes": _matched_dip_notes(dips, report_events),
        "unmatched_notes": _unmatched_dip_notes(dips, report_events),
        "raw_dip_notes": _matched_dip_notes(raw_dips, report_events),
        "suspect_assessments": suspect_assessments,
        "listed_suspect_assessments": listed_assessments,
        "suspect_flags": [item.to_dict() for item in listed_assessments],
    }
    report["key_findings"] = build_key_findings(
        report=report,
        tz=tz or UTC,
        day_start=day_start,
        day_end=day_end,
    )
    return report


def _stretch_assessments(stretches, raw_assessments):
    from app.oxygen_dip_flags import DipSuspectAssessment, assessment_for_dip

    listed = []
    for stretch in stretches:
        flags = []
        seen_rules: set[str] = set()
        members = getattr(stretch, "member_dips", None) or [stretch]
        for member in members:
            item = assessment_for_dip(member, raw_assessments)
            if item is None:
                continue
            for flag in item.flags:
                if flag.rule in seen_rules:
                    continue
                seen_rules.add(flag.rule)
                flags.append(flag)
        listed.append(DipSuspectAssessment(start_at=stretch.start_at, flags=flags))
    return listed


def _matched_dip_notes(
    dips: list[RawOxygenDip], care_events: list[dict[str, Any]]
) -> list[list[dict[str, Any]]]:
    from app.dip_notes import dip_notes_only, relate_notes_to_dips

    attached, _unmatched = relate_notes_to_dips(dip_notes_only(care_events), dips)
    return [notes_payload_with_offset(notes) for notes in attached]


def _unmatched_dip_notes(
    dips: list[RawOxygenDip], care_events: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    from app.dip_notes import dip_notes_only, relate_notes_to_dips

    _attached, unmatched = relate_notes_to_dips(dip_notes_only(care_events), dips)
    return notes_payload_with_offset(unmatched)


def notes_payload_with_offset(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    from app.dip_notes import notes_payload

    payload = notes_payload(notes)
    for item, note in zip(payload, notes, strict=True):
        if note.get("offset_label"):
            item["offset_label"] = note.get("offset_label")
        if note.get("offset_seconds") is not None:
            item["offset_seconds"] = note.get("offset_seconds")
    return payload
