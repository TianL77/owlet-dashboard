from datetime import UTC, datetime, timedelta

from app.models import OwletReading
from app.oxygen_dip_flags import (
    SUSPECT_RULE_FLAT_MOTION,
    SUSPECT_RULE_FROZEN,
    SUSPECT_RULE_HANDLING,
    SUSPECT_RULE_HR_JUMP,
    SUSPECT_RULE_POST_GAP,
    assess_dip_suspect_flags,
    assess_dips_suspect_flags,
    flag_flat_low_with_movement,
    flag_frozen_vitals,
    flag_handling_overlap,
    flag_implausible_hr_jump,
    flag_post_return_from_gap,
    suspect_start_keys,
)
from app.oxygen_dip_summary import build_episode_summary, build_executive_summary
from app.oxygen_dips import build_dip_report, find_raw_oxygen_dips

START = datetime(2026, 7, 2, 1, 0, tzinfo=UTC)


def _reading(
    offset_seconds: int,
    *,
    oxygen: float | None = 97,
    heart_rate: float | None = 140,
    movement: float | None = 2,
    sleep_state: str | None = "8",
    charging: bool = False,
    offline: bool = False,
    start: datetime | None = None,
) -> OwletReading:
    recorded = (start or START) + timedelta(seconds=offset_seconds)
    return OwletReading(
        device_serial="SOCK1",
        recorded_at=recorded,
        heart_rate=0 if offline else heart_rate,
        oxygen_saturation=0 if offline else oxygen,
        movement=0 if offline else movement,
        sleep_state=None if offline else sleep_state,
        charging=charging,
        sock_disconnected=offline,
        raw={"sock_disconnected": True} if offline else {},
    )


def test_frozen_rule_flags_unchanged_oxygen_and_heart_rate():
    rows = [_reading(0, oxygen=97, heart_rate=140)]
    for offset in range(5, 55, 5):
        rows.append(_reading(offset, oxygen=88, heart_rate=147, movement=4, sleep_state="0"))
    rows.append(_reading(55, oxygen=95, heart_rate=146))
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    samples = [row for row in rows if dip.start_at <= row.recorded_at <= dip.last_low_at]
    flag = flag_frozen_vitals(dip, samples)
    assert dip.duration_seconds >= 45
    assert flag is not None
    assert flag.rule == SUSPECT_RULE_FROZEN


def test_frozen_rule_does_not_flag_changing_oxygen():
    rows = [_reading(0, oxygen=97)]
    oxygen_values = [88, 86, 84, 85, 86, 87, 88, 89, 88, 87]
    for index, oxygen in enumerate(oxygen_values):
        rows.append(_reading(5 + index * 5, oxygen=oxygen, heart_rate=140 + index))
    rows.append(_reading(55, oxygen=95, heart_rate=138))
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    samples = [row for row in rows if dip.start_at <= row.recorded_at <= dip.last_low_at]
    assert flag_frozen_vitals(dip, samples) is None


def test_post_gap_rule_flags_dip_soon_after_charging_return():
    rows = [
        _reading(0, oxygen=97, heart_rate=140),
        _reading(5, charging=True, oxygen=None, heart_rate=None, sleep_state="0"),
        _reading(10, charging=True, oxygen=None, heart_rate=None, sleep_state="0"),
        _reading(20, oxygen=96, heart_rate=142),
        _reading(25, oxygen=88, heart_rate=147, sleep_state="0"),
        _reading(30, oxygen=88, heart_rate=147, sleep_state="0"),
        _reading(35, oxygen=88, heart_rate=147, sleep_state="0"),
        _reading(40, oxygen=95, heart_rate=145),
    ]
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    flag = flag_post_return_from_gap(dip, rows)
    assert flag is not None
    assert flag.rule == SUSPECT_RULE_POST_GAP


def test_post_gap_rule_ignores_dip_long_after_return():
    rows = [_reading(0, charging=True, oxygen=None, heart_rate=None)]
    for offset in range(10, 200, 5):
        rows.append(_reading(offset, oxygen=97, heart_rate=140))
    rows.extend(
        [
            _reading(200, oxygen=88, heart_rate=150),
            _reading(205, oxygen=87, heart_rate=152),
            _reading(210, oxygen=94, heart_rate=148),
        ]
    )
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    assert flag_post_return_from_gap(dip, rows) is None


def test_flat_motion_rule_flags_long_flat_low_stretch():
    rows = [_reading(0, oxygen=97, movement=2)]
    rows.append(_reading(5, oxygen=89, heart_rate=164, movement=4, sleep_state="0"))
    for offset in range(10, 125, 5):
        rows.append(
            _reading(offset, oxygen=89, heart_rate=164, movement=40, sleep_state="0")
        )
    rows.append(_reading(125, oxygen=94, movement=4))
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    samples = [row for row in rows if dip.start_at <= row.recorded_at <= dip.last_low_at]
    flag = flag_flat_low_with_movement(dip, samples, movement_source="raw")
    assert dip.duration_seconds >= 90
    assert flag is not None
    assert flag.rule == SUSPECT_RULE_FLAT_MOTION


def test_flat_motion_rule_does_not_flag_short_or_changing_dips():
    rows = [
        _reading(0, oxygen=97),
        _reading(5, oxygen=88, movement=4),
        _reading(10, oxygen=84, movement=42),
        _reading(15, oxygen=86, movement=38),
        _reading(20, oxygen=95, movement=3),
    ]
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    samples = [row for row in rows if dip.start_at <= row.recorded_at <= dip.last_low_at]
    assert flag_flat_low_with_movement(dip, samples, movement_source="raw") is None


def test_hr_jump_rule_flags_implausible_step():
    rows = [
        _reading(0, oxygen=97, heart_rate=160),
        _reading(5, oxygen=87, heart_rate=171),
        _reading(10, oxygen=87, heart_rate=77),
        _reading(15, oxygen=87, heart_rate=154),
        _reading(20, oxygen=94, heart_rate=155),
    ]
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    samples = [row for row in rows if dip.start_at <= row.recorded_at <= dip.last_low_at]
    flag = flag_implausible_hr_jump(samples)
    assert flag is not None
    assert flag.rule == SUSPECT_RULE_HR_JUMP


def test_hr_jump_rule_allows_ordinary_variation():
    rows = [
        _reading(0, oxygen=97, heart_rate=140),
        _reading(5, oxygen=88, heart_rate=142),
        _reading(10, oxygen=86, heart_rate=148),
        _reading(15, oxygen=94, heart_rate=144),
    ]
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    samples = [row for row in rows if dip.start_at <= row.recorded_at <= dip.last_low_at]
    assert flag_implausible_hr_jump(samples) is None


def test_handling_rule_flags_nappy_note_and_keeps_unrelated_notes_clear():
    rows = [
        _reading(0, oxygen=97, sleep_state="15"),
        _reading(5, oxygen=86, heart_rate=137, sleep_state="15"),
        _reading(10, oxygen=83, heart_rate=135, sleep_state="15"),
        _reading(15, oxygen=89, heart_rate=141, sleep_state="15"),
        _reading(20, oxygen=94, sleep_state="15"),
    ]
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    handling = flag_handling_overlap(
        dip,
        [{"kind": "Dip note", "at": dip.start_at.isoformat(), "note": "Changed diaper and clothes to refit the sock"}],
        matched_notes=[{"note": "Changed diaper and clothes to refit the sock"}],
    )
    quiet = flag_handling_overlap(
        dip,
        [{"kind": "Dip note", "at": dip.start_at.isoformat(), "note": "Settled after a startle"}],
        matched_notes=[{"note": "Settled after a startle"}],
    )
    feeding = flag_handling_overlap(
        dip,
        [{"kind": "Dip note", "at": dip.start_at.isoformat(), "note": "Burping after feed"}],
        matched_notes=[{"note": "Burping after feed"}],
    )
    bottle = flag_handling_overlap(
        dip,
        [{"kind": "Feeding", "at": dip.start_at.isoformat(), "note": "bottle 60 ml"}],
        matched_notes=[],
    )
    power = flag_handling_overlap(
        dip,
        [{"kind": "Dip note", "at": dip.start_at.isoformat(), "note": "electricity came back on so reading might not be accurate"}],
        matched_notes=[{"note": "electricity came back on so reading might not be accurate"}],
    )
    assert handling is not None
    assert handling.rule == SUSPECT_RULE_HANDLING
    assert quiet is None
    assert feeding is None
    assert bottle is None
    assert power is not None
    assert power.reason == "parent note says the reading may be distorted"
    power_only = flag_handling_overlap(
        dip,
        [{"kind": "Dip note", "at": dip.start_at.isoformat(), "note": "electricity came back on"}],
    )
    assert power_only is None
    wifi = flag_handling_overlap(
        dip,
        [{"kind": "Dip note", "at": dip.start_at.isoformat(), "note": "wifi dropped and the base station rebooted"}],
        matched_notes=[{"note": "wifi dropped and the base station rebooted"}],
    )
    picked_up = flag_handling_overlap(
        dip,
        [{"kind": "Dip note", "at": dip.start_at.isoformat(), "note": "picked up to settle"}],
        matched_notes=[{"note": "picked up to settle"}],
    )
    assert wifi is None
    assert picked_up is not None
    assert picked_up.rule == SUSPECT_RULE_HANDLING


def test_flags_never_drop_the_stretch_from_the_report():
    rows = [_reading(0, oxygen=97)]
    for offset in range(5, 55, 5):
        rows.append(_reading(offset, oxygen=88, heart_rate=147))
    rows.append(_reading(55, oxygen=95))
    report = build_dip_report(rows, o2_warn=90, care_events=[], tz=UTC)
    assert report["raw_dip_count"] == 1
    assert report["listed_suspect_assessments"][0].suspect
    assert report["dips"][0].duration_seconds >= 45


def test_headline_metrics_as_is_and_excluding_suspect():
    rows = [_reading(0, oxygen=97, heart_rate=140)]
    # Credible dip: changing oxygen, 50s.
    oxygen_values = [88, 86, 84, 85, 86, 87, 88, 89, 88, 87]
    for index, oxygen in enumerate(oxygen_values):
        rows.append(_reading(10 + index * 5, oxygen=oxygen, heart_rate=150 + index, movement=8))
    rows.append(_reading(60, oxygen=96, heart_rate=145))
    # Suspect frozen stretch, longer than the credible dip.
    for offset in range(120, 200, 5):
        rows.append(_reading(offset, oxygen=89, heart_rate=166, movement=3, sleep_state="0"))
    rows.append(_reading(200, oxygen=95, heart_rate=160))
    dips = find_raw_oxygen_dips(rows, o2_warn=90)
    assessments = assess_dips_suspect_flags(
        dips, readings=rows, care_events=[], movement_source="raw"
    )
    keys = suspect_start_keys(assessments)
    as_is = build_episode_summary(dips)
    excluding = build_episode_summary(dips, suspect_keys=keys)
    assert as_is["longest_stretch_seconds"] > excluding["longest_stretch_seconds"]
    assert excluding["stretch_count"] == as_is["stretch_count"] - len(keys)
    summary = build_executive_summary(
        readings=rows,
        dips=dips,
        listed_dips=dips,
        o2_warn=90,
        o2_critical=86,
        care_events=[],
        tz=UTC,
        day_start=START,
        day_end=START + timedelta(hours=2),
        movement_source="raw",
        suspect_keys=keys,
    )
    assert summary["episode_summary"]["longest_stretch_seconds"] == as_is["longest_stretch_seconds"]
    assert (
        summary["episode_summary_excluding_suspect"]["longest_stretch_seconds"]
        == excluding["longest_stretch_seconds"]
    )


def test_assessment_can_carry_more_than_one_reason():
    rows = [
        _reading(0, charging=True, oxygen=None, heart_rate=None),
        _reading(10, oxygen=96, heart_rate=140),
    ]
    for offset in range(15, 70, 5):
        rows.append(_reading(offset, oxygen=88, heart_rate=147, movement=3, sleep_state="0"))
    rows.append(_reading(70, oxygen=95, heart_rate=144))
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    assessment = assess_dip_suspect_flags(
        dip, readings=rows, care_events=[], movement_source="raw"
    )
    rules = {flag.rule for flag in assessment.flags}
    assert SUSPECT_RULE_FROZEN in rules
    assert SUSPECT_RULE_POST_GAP in rules
    assert assessment.tag.startswith("Suspect:")
