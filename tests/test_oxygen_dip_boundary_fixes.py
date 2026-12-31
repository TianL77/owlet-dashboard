"""Boundary fixes for motion-trimmed lows, overnight feeds, and suspect lows."""

from __future__ import annotations

from datetime import date, timedelta
from zoneinfo import ZoneInfo

from app.feed_window import feed_context_reading_bounds
from app.feed_window_stats import FEED_WINDOW_NO_SOCK_DATA, build_feed_window_summaries
from app.models import OwletReading
from app.oxygen_dip_findings import FINDINGS_MIN_FEED_BUCKET_MONITORED_MINUTES
from app.oxygen_dip_report import render_oxygen_dip_pdf
from app.oxygen_dip_time_axis import episode_graph_window
from app.oxygen_dips import (
    DAY_CONTEXT_PADDING,
    FEED_CYCLE_WINDOW_MINUTES,
    build_dip_report,
    find_raw_oxygen_dips,
    local_day_bounds,
)

TZ = ZoneInfo("Africa/Johannesburg")
DAY_30_START, DAY_30_END = local_day_bounds(date(2026, 12, 30), TZ)
DAY_31_START, DAY_31_END = local_day_bounds(date(2026, 12, 31), TZ)


def _reading(
    recorded_at,
    *,
    oxygen: float = 97,
    heart_rate: float = 140,
    movement: float = 2,
    sleep_state: str = "8",
) -> OwletReading:
    return OwletReading(
        device_serial="SOCK1",
        recorded_at=recorded_at,
        heart_rate=heart_rate,
        oxygen_saturation=oxygen,
        movement=movement,
        sleep_state=sleep_state,
        raw={},
    )


def _series(start, offsets_and_values):
    rows = []
    for offset, oxygen, heart_rate, movement in offsets_and_values:
        rows.append(
            _reading(
                start + timedelta(seconds=offset),
                oxygen=oxygen,
                heart_rate=heart_rate,
                movement=movement,
            )
        )
    return rows


def test_motion_trimmed_low_stays_with_the_following_dip_and_graph():
    start = DAY_31_START + timedelta(minutes=21, seconds=30)
    rows = _series(
        start,
        [
            (0, 97, 140, 2),
            (6, 82, 142, 20),
            (11, 83, 142, 2),
            (16, 84, 143, 2),
            (21, 85, 143, 2),
            (26, 88, 142, 2),
            (31, 94, 140, 2),
        ],
    )
    dips = find_raw_oxygen_dips(rows, o2_warn=90, o2_critical=86)
    assert len(dips) == 1
    dip = dips[0]
    assert dip.lowest_oxygen == 82
    assert dip.lowest_oxygen_at == rows[1].recorded_at
    assert dip.start_at == rows[1].recorded_at
    report = build_dip_report(
        rows,
        o2_warn=90,
        o2_critical=86,
        tz=TZ,
        day_start=DAY_31_START,
        day_end=DAY_31_END,
    )
    event = report["dips"][0]
    assert report["lowest_oxygen"] == 82
    assert event.lowest_oxygen == report["lowest_oxygen"]
    assert event.start_at == report["dips"][0].lowest_oxygen_at
    graph_start, graph_end, _window = episode_graph_window(event, TZ)
    assert graph_start <= event.lowest_oxygen_at <= graph_end


def test_overnight_feed_windows_keep_sock_data_and_caveat_uses_overlap():
    feed_start = DAY_30_END - timedelta(minutes=10)
    feed_end = DAY_31_START + timedelta(minutes=41)
    later_feed = DAY_31_START + timedelta(hours=3, minutes=15)
    care_events = [
        {
            "kind": "Feeding",
            "at": feed_start.isoformat(),
            "ends_at": feed_end.isoformat(),
            "duration_min": 51,
            "method": "bottle",
            "amount_ml": 90,
        },
        {
            "kind": "Feeding",
            "at": later_feed.isoformat(),
            "ends_at": (later_feed + timedelta(minutes=12)).isoformat(),
            "duration_min": 12,
            "method": "bottle",
            "amount_ml": 80,
        },
    ]
    rows = []
    cursor = feed_start - timedelta(minutes=5)
    stop = feed_end + timedelta(minutes=60)
    while cursor <= stop:
        rows.append(_reading(cursor, oxygen=97))
        cursor += timedelta(seconds=5)
    query_start, query_end = feed_context_reading_bounds(
        day_start=DAY_30_START,
        day_end=DAY_30_END,
        care_events=care_events,
        pad=DAY_CONTEXT_PADDING,
        lookahead_minutes=FEED_CYCLE_WINDOW_MINUTES,
    )
    assert query_end >= feed_end + timedelta(minutes=60)
    day_30 = build_dip_report(
        rows,
        o2_warn=90,
        o2_critical=86,
        care_events=care_events,
        tz=TZ,
        day_start=DAY_30_START,
        day_end=DAY_30_END,
    )
    summaries = day_30["executive_summary"]["feed_window_summaries"]
    overnight = next(item for item in summaries if "23:50" in str(item.get("label") or ""))
    for after in overnight["after"]:
        assert int(after["monitored_seconds"]) > 0
        assert FEED_WINDOW_NO_SOCK_DATA not in str(after)
    day_31_rows = [
        _reading(DAY_31_START + timedelta(seconds=offset), oxygen=97)
        for offset in range(0, 4 * 3600, 5)
    ]
    day_31 = build_dip_report(
        day_31_rows,
        o2_warn=90,
        care_events=care_events,
        tz=TZ,
        day_start=DAY_31_START,
        day_end=DAY_31_END,
    )
    caveats = " ".join(day_31["key_findings"].get("caveats") or [])
    assert "Feeds logged from 03:15 only" not in caveats
    text = render_oxygen_dip_pdf(day_31, day_iso="2026-12-31", tz=TZ).decode(
        "latin-1", errors="ignore"
    )
    assert "Coverage notes" in text or "Feeds logged from" not in text


def test_suspect_dip_lowest_shows_excluding_suspect_reading():
    start = DAY_30_START + timedelta(hours=8, minutes=59, seconds=20)
    rows = _series(
        start,
        [(-20, 97, 140, 2), (-15, 97, 140, 2), (-10, 97, 140, 2), (-5, 97, 140, 2)],
    )
    rows.extend(
        _series(
            start,
            [
                (0, 85, 190, 22),
                (5, 86, 145, 2),
                (10, 86, 190, 2),
                (15, 87, 188, 2),
                (20, 89, 150, 2),
                (25, 94, 145, 2),
            ],
        )
    )
    later = start + timedelta(minutes=3)
    cursor = start + timedelta(seconds=30)
    while cursor < later:
        rows.append(_reading(cursor, oxygen=97))
        cursor += timedelta(seconds=5)
    rows.extend(_series(later, [(offset, 97, 140, 2) for offset in range(0, 20, 5)]))
    rows.extend(
        _series(
            later,
            [
                (20, 88, 142, 2),
                (25, 87, 142, 2),
                (30, 87, 142, 2),
                (35, 88, 142, 2),
                (40, 96, 140, 2),
            ],
        )
    )
    report = build_dip_report(
        rows,
        o2_warn=90,
        o2_critical=86,
        tz=TZ,
        day_start=DAY_30_START,
        day_end=DAY_30_END,
    )
    assert report["lowest_oxygen"] == 85
    assert "inside a suspect stretch" in report["lowest_oxygen_reasons"]
    assert report["lowest_excluding_suspect_differs"]
    assert report["lowest_oxygen_excluding_suspect"] == 87
    text = render_oxygen_dip_pdf(report, day_iso="2026-12-30", tz=TZ).decode(
        "latin-1", errors="ignore"
    )
    assert "Lowest O2 excluding suspect readings" in text
    assert "inside a suspect stretch" in text


def test_glance_feed_bucket_ignores_short_windows_and_matches_table_rate():
    feed_end = DAY_31_START + timedelta(hours=1)
    care_events = [
        {
            "kind": "Feeding",
            "at": (feed_end - timedelta(minutes=12)).isoformat(),
            "ends_at": feed_end.isoformat(),
            "duration_min": 12,
            "method": "bottle",
            "amount_ml": 70,
        }
    ]
    rows = []
    # Short monitored slice in the 150-180 bucket: 4.6 minutes, all below warn.
    short_start = feed_end + timedelta(minutes=150)
    for offset in range(0, 276, 5):
        rows.append(_reading(short_start + timedelta(seconds=offset), oxygen=88))
    # Longer covered bucket with a lower recorded rate than an excluding-suspect rate.
    long_start = feed_end + timedelta(minutes=30)
    for offset in range(0, 20 * 60, 5):
        oxygen = 88 if offset < 120 else 97
        rows.append(_reading(long_start + timedelta(seconds=offset), oxygen=oxygen))
    report = build_dip_report(
        rows,
        o2_warn=90,
        o2_critical=86,
        care_events=care_events,
        tz=TZ,
        day_start=DAY_31_START,
        day_end=DAY_31_END,
    )
    buckets = {
        str(bucket.get("label") or ""): bucket
        for bucket in report["executive_summary"]["feed_cycle"]
    }
    short_bucket = buckets["150-180 min after"]
    long_bucket = buckets["30-60 min after"]
    assert float(short_bucket["monitored_minutes"]) < FINDINGS_MIN_FEED_BUCKET_MONITORED_MINUTES
    assert float(short_bucket["seconds_below_warn_per_monitored_hour"]) > float(
        long_bucket["seconds_below_warn_per_monitored_hour"]
    )
    glance = report["key_findings"]["glance"]["metrics"]
    post_feed = next(item for item in glance if item["label"] == "Post-feed low O2")
    assert "150-180" not in post_feed["value"]
    assert "30-60" in post_feed["value"]
    table_rate = float(long_bucket["seconds_below_warn_per_monitored_hour"])
    assert f"{table_rate:.0f}" in post_feed["value"]
    assert "as recorded" in post_feed["value"]
    summaries = build_feed_window_summaries(
        readings=rows,
        care_events=care_events,
        o2_warn=90,
        tz=TZ,
    )
    assert summaries[0]["after"][0]["label"] == "0-30 min after"
    assert summaries[0]["after"][1]["label"] == "30-60 min after"
