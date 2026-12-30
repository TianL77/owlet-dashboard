from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.models import HISTORY_SOURCE, OwletReading
from app.oxygen_dips import (
    DIP_TRACE_PAD_SECONDS,
    LIVE_POLL_INTERVAL_SECONDS,
    MOVEMENT_ARTIFACT_THRESHOLD,
    MOVEMENT_AWAKE_THRESHOLD,
    SUMMARY_MIN_DURATION_SECONDS,
    build_dip_report,
    dip_trace_samples,
    dip_trace_window,
    filter_dips_by_clean_duration,
    find_raw_oxygen_dips,
    format_clock,
    local_day_bounds,
    movement_value,
    resolve_report_timezone,
    timezone_label,
)


def _reading(
    offset_seconds: int,
    *,
    oxygen: float | None = 97,
    heart_rate: float | None = 120,
    movement: float | None = 0,
    movement_bucket: float | None = None,
    sleep_state: str | None = "8",
    start: datetime | None = None,
    offline: bool = False,
    backfill: bool = False,
    serial: str = "SOCK1",
) -> OwletReading:
    recorded = (start or datetime(2026, 7, 2, 1, 0, tzinfo=UTC)) + timedelta(seconds=offset_seconds)
    raw = {"source": HISTORY_SOURCE} if backfill else {}
    if offline:
        raw["sock_disconnected"] = True
    return OwletReading(
        device_serial=serial,
        recorded_at=recorded,
        heart_rate=0 if offline else heart_rate,
        oxygen_saturation=0 if offline else oxygen,
        movement=0 if offline else movement,
        movement_bucket=movement_bucket,
        sleep_state=None if offline else sleep_state,
        sock_disconnected=offline,
        raw=raw,
    )


def test_zero_movement_is_still_not_missing():
    still = _reading(0, movement=0)
    missing = _reading(5, movement=None)
    assert movement_value(still, "raw") == 0
    assert movement_value(missing, "raw") is None
    bucketed = _reading(10, movement=4, movement_bucket=0)
    assert movement_value(bucketed, "bucket") == 0


def test_contiguous_raw_dip_recovers_in_poll_increments():
    rows = [
        _reading(0, oxygen=97),
        _reading(5, oxygen=89, heart_rate=140, movement=2),
        _reading(10, oxygen=87, heart_rate=148, movement=3),
        _reading(15, oxygen=88, heart_rate=144, movement=1),
        _reading(20, oxygen=93, heart_rate=130, movement=0),
    ]
    dips = find_raw_oxygen_dips(rows, o2_warn=90)
    assert len(dips) == 1
    dip = dips[0]
    assert dip.start_at == rows[1].recorded_at
    assert dip.recovery_at == rows[4].recorded_at
    assert dip.status == "recovered"
    assert dip.duration_seconds == 15
    assert dip.lowest_oxygen == 87
    assert dip.heart_rate_at_lowest == 148
    assert dip.sample_count == 3


def test_two_dips_keep_the_recovery_gap_in_seconds():
    rows = [
        _reading(0, oxygen=88),
        _reading(5, oxygen=87),
        _reading(10, oxygen=94),
        _reading(15, oxygen=96),
        _reading(20, oxygen=95),
        _reading(25, oxygen=89),
        _reading(30, oxygen=92),
    ]
    dips = find_raw_oxygen_dips(rows, o2_warn=90)
    assert len(dips) == 2
    assert dips[0].duration_seconds == 10
    assert dips[0].gap_before_next_seconds == 15
    assert dips[1].duration_seconds == LIVE_POLL_INTERVAL_SECONDS
    assert dips[1].recovery_at == rows[6].recorded_at


def test_offline_gap_does_not_merge_into_one_continuous_dip():
    rows = [
        _reading(0, oxygen=88),
        _reading(5, oxygen=86),
        _reading(10, offline=True),
        _reading(15, offline=True),
        _reading(20, oxygen=85),
        _reading(25, oxygen=93),
    ]
    dips = find_raw_oxygen_dips(rows, o2_warn=90)
    assert len(dips) == 2
    assert dips[0].status == "interrupted_offline"
    assert dips[0].recovery_at is None
    assert dips[1].status == "recovered"
    assert dips[1].lowest_oxygen == 85


def test_missing_data_gap_interrupts_a_dip():
    rows = [
        _reading(0, oxygen=88),
        _reading(5, oxygen=87),
        _reading(200, oxygen=86),
        _reading(205, oxygen=94),
    ]
    dips = find_raw_oxygen_dips(rows, o2_warn=90)
    assert dips[0].status == "interrupted_gap"
    assert dips[1].status == "recovered"


def test_elevated_movement_is_flagged_from_peak():
    rows = [
        _reading(0, oxygen=88, movement=2),
        _reading(5, oxygen=86, movement=MOVEMENT_AWAKE_THRESHOLD),
        _reading(10, oxygen=93, movement=1),
    ]
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    assert dip.peak_movement == MOVEMENT_AWAKE_THRESHOLD
    assert dip.movement_elevated is True


def test_quiet_zero_movement_is_not_treated_as_missing():
    rows = [
        _reading(0, oxygen=88, movement=0),
        _reading(5, oxygen=87, movement=0),
        _reading(10, oxygen=94, movement=0),
    ]
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    assert dip.peak_movement == 0
    assert dip.movement_elevated is False


def test_backfilled_history_is_flagged_and_uses_minute_samples():
    start = datetime(2026, 7, 2, 3, 0, tzinfo=UTC)
    rows = [
        _reading(0, oxygen=88, backfill=True, start=start, movement=1),
        _reading(60, oxygen=87, backfill=True, start=start, movement=1),
        _reading(120, oxygen=93, backfill=True, start=start, movement=1),
    ]
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    assert dip.from_backfill is True
    assert dip.status == "recovered"
    assert dip.duration_seconds == 120
    report = build_dip_report(rows, o2_warn=90)
    assert report["contains_backfill"] is True
    assert report["raw_dip_count"] == 1


def test_dip_trace_window_pads_five_seconds_around_recovery():
    rows = [
        _reading(0, oxygen=97, movement=0),
        _reading(5, oxygen=88, movement=0),
        _reading(10, oxygen=87, movement=0),
        _reading(15, oxygen=94, movement=0),
    ]
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    start, end = dip_trace_window(dip)
    assert (dip.start_at - start).total_seconds() == DIP_TRACE_PAD_SECONDS
    assert (end - dip.recovery_at).total_seconds() == DIP_TRACE_PAD_SECONDS
    assert dip.peak_movement == 0


def test_unresolved_dip_trace_window_uses_last_low_plus_pad():
    rows = [
        _reading(0, oxygen=97),
        _reading(5, oxygen=88),
        _reading(10, oxygen=86),
    ]
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    start, end = dip_trace_window(dip)
    assert dip.status == "unresolved"
    assert (end - dip.last_low_at).total_seconds() == DIP_TRACE_PAD_SECONDS
    assert (dip.start_at - start).total_seconds() == DIP_TRACE_PAD_SECONDS


def test_unresolved_dip_at_end_of_series():
    rows = [
        _reading(0, oxygen=97),
        _reading(5, oxygen=88),
        _reading(10, oxygen=86),
    ]
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    assert dip.status == "unresolved"
    assert dip.recovery_at is None
    assert dip.duration_seconds == 10


def test_motion_artifact_does_not_start_or_extend_a_dip():
    rows = [
        _reading(0, oxygen=97, movement=1),
        _reading(5, oxygen=88, movement=MOVEMENT_ARTIFACT_THRESHOLD),
        _reading(10, oxygen=86, movement=22),
        _reading(15, oxygen=94, movement=1),
    ]
    assert find_raw_oxygen_dips(rows, o2_warn=90) == []


def test_brief_motion_does_not_split_a_continuous_low_o2_stretch():
    rows = [
        _reading(0, oxygen=97, movement=1, sleep_state="8"),
        _reading(5, oxygen=88, movement=2, sleep_state="8"),
        _reading(10, oxygen=87, movement=3, sleep_state="15"),
        _reading(15, oxygen=86, movement=18, sleep_state="1"),
        _reading(20, oxygen=85, movement=24, sleep_state="1"),
        _reading(25, oxygen=84, movement=4, sleep_state="1"),
        _reading(30, oxygen=94, movement=1, sleep_state="1"),
    ]
    dips = find_raw_oxygen_dips(rows, o2_warn=90, o2_critical=86)
    assert len(dips) == 1
    stretch = dips[0]
    assert stretch.status == "recovered"
    assert stretch.ended_at_motion is False
    assert stretch.start_at == rows[1].recorded_at
    assert stretch.recovery_at == rows[6].recorded_at
    assert stretch.duration_seconds == 25
    assert stretch.lowest_oxygen == 84
    assert stretch.elevated_movement_seconds == 10
    assert stretch.seconds_below_critical == 10
    assert stretch.recovery_seconds == 5
    assert stretch.quiet_low_seconds == 15


def test_motion_sample_at_or_above_warn_ends_an_open_stretch():
    rows = [
        _reading(0, oxygen=88, movement=2),
        _reading(5, oxygen=87, movement=3),
        _reading(10, oxygen=93, movement=22),
        _reading(15, oxygen=96, movement=1),
    ]
    dips = find_raw_oxygen_dips(rows, o2_warn=90)
    assert len(dips) == 1
    assert dips[0].status == "interrupted_motion"
    assert dips[0].ended_at_motion is True
    assert dips[0].duration_seconds == 10
    assert dips[0].recovery_at is None


def test_prolonged_desaturation_survives_brief_motion_for_summary_filter():
    rows = [_reading(0, oxygen=97, movement=1)]
    offset = 5
    for index in range(33):
        oxygen = 85 if index == 16 else 88
        movement = 22 if index in {8, 9} else 2
        rows.append(_reading(offset, oxygen=oxygen, movement=movement))
        offset += 5
    rows.append(_reading(offset, oxygen=94, movement=1))
    dips = find_raw_oxygen_dips(rows, o2_warn=90)
    assert len(dips) == 1
    assert dips[0].duration_seconds >= 45
    report = build_dip_report(rows, o2_warn=90, min_duration_seconds=SUMMARY_MIN_DURATION_SECONDS)
    assert report["filtered_dip_count"] == 1
    assert report["dips"][0].lowest_oxygen == 85


def test_awake_dip_with_quiet_movement_is_kept_and_labelled():
    rows = [
        _reading(0, oxygen=97, movement=1, sleep_state="1"),
        _reading(5, oxygen=88, movement=4, sleep_state="1"),
        _reading(10, oxygen=87, movement=6, sleep_state="1"),
        _reading(15, oxygen=94, movement=2, sleep_state="1"),
    ]
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    assert dip.status == "recovered"
    assert dip.duration_seconds == 10
    assert dip.sleep_state_summary == "Awake"
    assert dip.ended_at_motion is False


def test_mixed_sleep_states_are_summarised_with_seconds():
    rows = [
        _reading(0, oxygen=97, sleep_state="8"),
        _reading(5, oxygen=88, sleep_state="1"),
        _reading(10, oxygen=87, sleep_state="1"),
        _reading(15, oxygen=86, sleep_state="8"),
        _reading(20, oxygen=85, sleep_state="15"),
        _reading(25, oxygen=94, sleep_state="8"),
    ]
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    assert dip.sleep_state_summary == "Awake 10s, Light sleep 5s, Deep sleep 5s"
    samples = dip_trace_samples(dip, rows)
    assert samples
    assert all("sleep_state" in sample and "sleep_state_label" in sample for sample in samples)
    assert {sample["sleep_state"] for sample in samples} >= {"1", "8", "15"}


def test_johannesburg_day_bounds_and_clock_stay_on_sast():
    tz = resolve_report_timezone("Africa/Johannesburg")
    start, end = local_day_bounds(datetime(2026, 7, 2).date(), tz)
    assert start == datetime(2026, 7, 1, 22, 0, tzinfo=UTC)
    assert end == datetime(2026, 7, 2, 22, 0, tzinfo=UTC)
    stamp = datetime(2026, 7, 1, 22, 30, tzinfo=UTC)
    assert format_clock(stamp, tz) == "00:30:00"
    assert "Africa/Johannesburg" in timezone_label(tz)
    assert "UTC+02:00" in timezone_label(tz)
    fallback = resolve_report_timezone(
        "Not/A_Zone", {"timezone": "Africa/Johannesburg"}
    )
    assert fallback == ZoneInfo("Africa/Johannesburg")
    assert resolve_report_timezone(
        None, {"timezone": "Africa/Johannesburg"}
    ) == ZoneInfo("Africa/Johannesburg")
    johannesburg = ZoneInfo("Africa/Johannesburg")
    assert timezone_label(johannesburg).startswith("Africa/Johannesburg")


def test_summary_filter_keeps_clean_dips_at_least_45_seconds():
    short = [
        _reading(0, oxygen=97),
        _reading(5, oxygen=88),
        _reading(10, oxygen=94),
    ]
    long = [_reading(offset, oxygen=86) for offset in range(20, 70, 5)] + [_reading(70, oxygen=95)]
    report = build_dip_report(short + long, o2_warn=90, min_duration_seconds=SUMMARY_MIN_DURATION_SECONDS)
    assert report["raw_dip_count"] == 2
    assert report["filtered_dip_count"] == 1
    kept = filter_dips_by_clean_duration(
        find_raw_oxygen_dips(short + long, o2_warn=90),
        SUMMARY_MIN_DURATION_SECONDS,
    )
    assert len(kept) == 1
    assert kept[0].duration_seconds >= SUMMARY_MIN_DURATION_SECONDS
