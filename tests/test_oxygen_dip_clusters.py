"""Cluster vs single-dip stretch labels, ranking, and PDF wording."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.models import OwletReading
from app.oxygen_dip_clusters import (
    CLUSTER_NEARBY_GAP_SECONDS,
    format_stretch_length_label,
    group_dips_into_stretches,
    stretch_ranking_key,
)
from app.oxygen_dip_labels import GLOSSARY_CLUSTER_MEANING, GLOSSARY_CLUSTER_TERM
from app.oxygen_dip_report import render_oxygen_dip_pdf
from app.oxygen_dips import (
    SUMMARY_MIN_DURATION_SECONDS,
    build_dip_report,
    find_raw_oxygen_dips,
)

TZ = ZoneInfo("Africa/Johannesburg")
# 03:52 SAST on 29 Dec 2026.
CLUSTER_START = datetime(2026, 12, 29, 1, 52, tzinfo=UTC)
DAY_START = datetime(2026, 12, 28, 22, 0, tzinfo=UTC)


def _reading(
    stamp: datetime,
    *,
    oxygen: float = 97,
    heart_rate: float = 140,
    movement: float = 2,
    sleep_state: str = "8",
) -> OwletReading:
    return OwletReading(
        device_serial="SOCK1",
        recorded_at=stamp,
        heart_rate=heart_rate,
        oxygen_saturation=oxygen,
        movement=movement,
        sleep_state=sleep_state,
    )


def _append_dip(
    rows: list[OwletReading],
    start: datetime,
    *,
    duration_seconds: int,
    lowest: float,
) -> datetime:
    rows.append(_reading(start - timedelta(seconds=5), oxygen=97))
    for offset in range(0, duration_seconds, 5):
        oxygen = lowest if offset == duration_seconds // 2 else min(89.0, lowest + 2)
        rows.append(
            _reading(
                start + timedelta(seconds=offset),
                oxygen=oxygen,
                heart_rate=142 + (offset % 15),
            )
        )
    recovery = start + timedelta(seconds=duration_seconds)
    rows.append(_reading(recovery, oxygen=95))
    return recovery


def _cluster_rows() -> list[OwletReading]:
    """Nine short dips spanning 144 s, 68 s below 90%, longest single dip 11 s.

    Dip lengths: 11, 6, 6, 6, 6, 6, 11, 6, 10 = 68 s.
    Gaps after recovery are 10 s, 10 s, 10 s, 10 s, 10 s, 10 s, 5 s, 11 s.
    """
    rows = [
        _reading(CLUSTER_START - timedelta(seconds=offset), oxygen=97)
        for offset in range(180, 0, -5)
    ]
    lengths = (11, 6, 6, 6, 6, 6, 11, 6, 10)
    gaps = (10, 10, 10, 10, 10, 10, 5, 11)
    start = CLUSTER_START
    for index, length in enumerate(lengths):
        recovery = _append_dip(rows, start, duration_seconds=length, lowest=87.0)
        if index < len(gaps):
            start = recovery + timedelta(seconds=gaps[index])
    rows.append(_reading(start + timedelta(seconds=20), oxygen=97))
    return rows


def _single_dip_rows() -> list[OwletReading]:
    rows = [
        _reading(CLUSTER_START - timedelta(seconds=offset), oxygen=97)
        for offset in range(180, 0, -5)
    ]
    _append_dip(rows, CLUSTER_START, duration_seconds=144, lowest=84.0)
    rows.append(_reading(CLUSTER_START + timedelta(seconds=160), oxygen=97))
    return rows


def test_nearby_short_dips_form_one_cluster_with_plain_label():
    dips = find_raw_oxygen_dips(_cluster_rows(), o2_warn=90)
    assert len(dips) == 9
    stretches = group_dips_into_stretches(dips)
    assert len(stretches) == 1
    cluster = stretches[0]
    assert cluster.is_cluster
    assert cluster.dip_count == 9
    assert cluster.span_seconds == 144
    assert cluster.longest_single_dip_seconds == 11
    assert cluster.seconds_below_warn == 68
    assert format_stretch_length_label(cluster, warn=90) == (
        "Cluster of 9 short dips over 144 s "
        "(longest single dip 11 s, 68 s below 90% in total)"
    )


def test_continuous_low_oxygen_is_labelled_as_a_single_dip():
    dips = find_raw_oxygen_dips(_single_dip_rows(), o2_warn=90)
    stretches = group_dips_into_stretches(dips)
    assert len(stretches) == 1
    assert not stretches[0].is_cluster
    assert format_stretch_length_label(stretches[0], warn=90) == "Single dip, 144 s"


def test_cluster_ranks_by_time_below_threshold_not_span():
    cluster = group_dips_into_stretches(
        find_raw_oxygen_dips(_cluster_rows(), o2_warn=90)
    )[0]
    single = group_dips_into_stretches(
        find_raw_oxygen_dips(_single_dip_rows(), o2_warn=90)
    )[0]
    assert cluster.span_seconds == single.span_seconds == 144
    assert stretch_ranking_key(single) < stretch_ranking_key(cluster)


def test_dips_farther_apart_than_the_nearby_gap_stay_separate():
    rows = [
        _reading(CLUSTER_START - timedelta(seconds=offset), oxygen=97)
        for offset in range(180, 0, -5)
    ]
    first_recovery = _append_dip(
        rows, CLUSTER_START, duration_seconds=10, lowest=88.0
    )
    later = first_recovery + timedelta(seconds=CLUSTER_NEARBY_GAP_SECONDS + 5)
    _append_dip(rows, later, duration_seconds=10, lowest=88.0)
    stretches = group_dips_into_stretches(find_raw_oxygen_dips(rows, o2_warn=90))
    assert len(stretches) == 2
    assert all(not stretch.is_cluster for stretch in stretches)


def test_summary_report_lists_cluster_and_explains_the_word():
    report = build_dip_report(
        _cluster_rows(),
        o2_warn=90,
        o2_critical=86,
        care_events=[],
        tz=TZ,
        day_start=DAY_START,
        day_end=DAY_START + timedelta(days=1),
        min_duration_seconds=SUMMARY_MIN_DURATION_SECONDS,
    )
    assert report["raw_dip_count"] == 9
    assert report["filtered_dip_count"] == 1
    findings = report["key_findings"]
    duration = findings["credible_events"][0]["duration"]
    assert duration.startswith("Cluster of 9 short dips over 144 s")
    assert "longest single dip 11 s" in duration
    assert "68 s below 90% in total" in duration
    glossary = {entry["term"]: entry["meaning"] for entry in findings["glossary"]}
    assert glossary[GLOSSARY_CLUSTER_TERM] == GLOSSARY_CLUSTER_MEANING
    pdf = render_oxygen_dip_pdf(report, day_iso="2026-12-29", tz=TZ)
    text = " ".join(pdf.decode("latin-1", errors="ignore").split())
    assert "Cluster of 9 short dips over 144 s" in text
    assert "Single dip, 144 s" not in text
    assert "A cluster is several short dips close together" in text
    assert "O2 %" in text
    assert "Long low-O2 stretches" in text
    assert "Inactive means" in text
    assert "Cluster:" in text
    assert "monitored time.  |  Cluster:" not in text
    assert "A cluster span is not one continuous dip." not in text
    assert "Heart rate" in text
    assert "90% warning" in text
    assert "86% critical" in text
    assert "HR" in text
    assert "Mv" in text


def test_summary_report_keeps_a_true_144s_dip_distinct_from_a_cluster():
    report = build_dip_report(
        _single_dip_rows(),
        o2_warn=90,
        o2_critical=86,
        care_events=[],
        tz=TZ,
        min_duration_seconds=SUMMARY_MIN_DURATION_SECONDS,
    )
    pdf = render_oxygen_dip_pdf(report, day_iso="2026-12-29", tz=TZ)
    text = " ".join(pdf.decode("latin-1", errors="ignore").split())
    assert "Single dip, 144 s" in text
    assert "Cluster of 9" not in text
    assert report["key_findings"]["credible_events"][0]["duration"] == "Single dip, 144 s"
