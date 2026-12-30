from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.models import HISTORY_SOURCE, OwletReading
from app.oxygen_dip_summary import (
    FEED_ANCHOR_SOURCE_ESTIMATED,
    FEED_ANCHOR_SOURCE_LOGGED,
    FEED_CYCLE_BUCKET_LABELS,
    build_executive_summary,
    build_feed_cycle_breakdown,
    build_sleep_state_breakdown,
    estimated_feed_anchors,
    group_stretches_into_episodes,
    logged_feed_times,
    resolve_feed_anchors,
)
from app.oxygen_dips import (
    CARE_EVENT_FEED_KIND,
    EPISODE_RECOVERY_GAP_SECONDS,
    build_dip_report,
    find_raw_oxygen_dips,
    local_day_bounds,
)


def _reading(
    offset_seconds: int,
    *,
    oxygen: float | None = 97,
    movement: float | None = 0,
    sleep_state: str | None = "8",
    start: datetime | None = None,
    backfill: bool = False,
) -> OwletReading:
    recorded = (start or datetime(2026, 7, 2, 1, 0, tzinfo=UTC)) + timedelta(seconds=offset_seconds)
    raw = {"source": HISTORY_SOURCE} if backfill else {}
    return OwletReading(
        device_serial="SOCK1",
        recorded_at=recorded,
        heart_rate=120,
        oxygen_saturation=oxygen,
        movement=movement,
        sleep_state=sleep_state,
        raw=raw,
    )


def test_logged_feed_times_keep_only_feeding_events():
    events = [
        {"kind": CARE_EVENT_FEED_KIND, "at": "2026-07-02T08:00:00+00:00"},
        {"kind": "O2 on", "at": "2026-07-02T08:05:00+00:00"},
        {"kind": CARE_EVENT_FEED_KIND, "at": "2026-07-02T11:00:00+00:00"},
    ]
    feeds = logged_feed_times(events)
    assert [moment.isoformat() for moment in feeds] == [
        "2026-07-02T08:00:00+00:00",
        "2026-07-02T11:00:00+00:00",
    ]


def test_episode_grouping_joins_stretches_with_short_recoveries():
    rows = [
        _reading(0, oxygen=88),
        _reading(5, oxygen=87),
        _reading(10, oxygen=94),
        _reading(15, oxygen=95),
        _reading(20, oxygen=96),
        _reading(25, oxygen=86),
        _reading(30, oxygen=85),
        _reading(35, oxygen=93),
        _reading(120, oxygen=88),
        _reading(125, oxygen=94),
    ]
    dips = find_raw_oxygen_dips(rows, o2_warn=90)
    assert len(dips) == 3
    assert dips[0].gap_before_next_seconds == 15
    episodes = group_stretches_into_episodes(dips)
    assert EPISODE_RECOVERY_GAP_SECONDS == 60
    assert len(episodes) == 2
    assert len(episodes[0].dips) == 2
    assert episodes[0].lowest_oxygen == 85
    assert episodes[0].seconds_below_warn == dips[0].duration_seconds + dips[1].duration_seconds
    assert len(episodes[1].dips) == 1


def test_imported_backfill_stretches_are_excluded_from_episode_stats():
    live = [
        _reading(0, oxygen=88),
        _reading(5, oxygen=94),
    ]
    imported = [
        _reading(0, oxygen=87, backfill=True, start=datetime(2026, 7, 2, 3, 0, tzinfo=UTC)),
        _reading(60, oxygen=86, backfill=True, start=datetime(2026, 7, 2, 3, 0, tzinfo=UTC)),
        _reading(120, oxygen=95, backfill=True, start=datetime(2026, 7, 2, 3, 0, tzinfo=UTC)),
    ]
    report = build_dip_report(live + imported, o2_warn=90)
    summary = report["executive_summary"]["episode_summary"]
    assert report["raw_dip_count"] == 2
    assert summary["stretch_count"] == 1
    assert summary["imported_stretch_count"] == 1
    assert summary["seconds_below_warn"] == 5
    assert summary["seconds_below_warn"] != 120


def test_feed_cycle_uses_logged_feeds_and_normalises_per_monitored_hour():
    start = datetime(2026, 7, 2, 8, 0, tzinfo=UTC)
    rows = []
    for offset in range(0, 40 * 60, 5):
        oxygen = 88 if 35 * 60 <= offset < 37 * 60 else 97
        rows.append(_reading(offset, oxygen=oxygen, start=start, sleep_state="8"))
    dips = find_raw_oxygen_dips(rows, o2_warn=90, o2_critical=86)
    buckets = build_feed_cycle_breakdown(
        readings=rows,
        dips=dips,
        feed_anchors=[start],
        o2_warn=90,
        o2_critical=86,
    )
    assert [bucket["label"] for bucket in buckets] == list(FEED_CYCLE_BUCKET_LABELS)
    during = buckets[0]
    assert during["label"] == "During feed"
    first_after = buckets[1]
    assert first_after["monitored_minutes"] > 0
    assert first_after["seconds_below_warn"] == 0
    later_after = buckets[2]
    assert later_after["seconds_below_warn"] == 120
    assert later_after["stretch_count"] == 1
    assert later_after["percent_monitored_below_warn"] > 0
    still_later = buckets[3]
    assert still_later["seconds_below_warn"] == 0


def test_missing_feeds_fall_back_to_labelled_three_hour_anchors():
    tz = ZoneInfo("Africa/Johannesburg")
    day_start, day_end = local_day_bounds(datetime(2026, 7, 2).date(), tz)
    anchors, source = resolve_feed_anchors(
        care_events=[],
        day_start=day_start,
        day_end=day_end,
        tz=tz,
    )
    assert source == FEED_ANCHOR_SOURCE_ESTIMATED
    local_hours = sorted({moment.astimezone(tz).hour for moment in anchors})
    assert local_hours == [0, 3, 6, 9, 12, 15, 18, 21]
    estimated = estimated_feed_anchors(day_start, day_end, tz)
    assert estimated


def test_logged_feeds_win_over_estimated_anchors():
    tz = ZoneInfo("Africa/Johannesburg")
    day_start, day_end = local_day_bounds(datetime(2026, 7, 2).date(), tz)
    feed_at = datetime(2026, 7, 2, 9, 15, tzinfo=tz).astimezone(UTC)
    anchors, source = resolve_feed_anchors(
        care_events=[{"kind": CARE_EVENT_FEED_KIND, "at": feed_at.isoformat()}],
        day_start=day_start,
        day_end=day_end,
        tz=tz,
    )
    assert source == FEED_ANCHOR_SOURCE_LOGGED
    assert anchors == [feed_at]


def test_sleep_state_breakdown_normalises_by_monitored_time():
    start = datetime(2026, 7, 2, 1, 0, tzinfo=UTC)
    rows = [
        _reading(0, oxygen=97, sleep_state="15", start=start),
        _reading(5, oxygen=88, sleep_state="15", start=start),
        _reading(10, oxygen=87, sleep_state="15", start=start),
        _reading(15, oxygen=94, sleep_state="15", start=start),
        _reading(20, oxygen=97, sleep_state="1", start=start),
        _reading(25, oxygen=89, sleep_state="1", start=start),
        _reading(30, oxygen=93, sleep_state="1", start=start),
        _reading(35, oxygen=96, sleep_state="8", start=start),
    ]
    dips = find_raw_oxygen_dips(rows, o2_warn=90)
    table = {row["label"]: row for row in build_sleep_state_breakdown(readings=rows, dips=dips, o2_warn=90)}
    assert table["Deep sleep"]["stretch_count"] == 1
    assert table["Deep sleep"]["longest_stretch_seconds"] == 10
    assert table["Deep sleep"]["lowest_oxygen"] == 87
    assert table["Awake"]["stretch_count"] == 1
    assert table["Awake"]["seconds_below_warn"] == 5
    assert table["Light sleep"]["stretch_count"] == 0
    assert table["Deep sleep"]["seconds_below_warn_per_monitored_hour"] > 0


def test_executive_summary_excludes_imported_rows_from_monitored_time():
    start = datetime(2026, 7, 2, 1, 0, tzinfo=UTC)
    live = [_reading(offset, oxygen=97, start=start) for offset in range(0, 30, 5)]
    imported = [
        _reading(0, oxygen=80, backfill=True, start=start + timedelta(hours=2)),
        _reading(60, oxygen=80, backfill=True, start=start + timedelta(hours=2)),
    ]
    dips = find_raw_oxygen_dips(live + imported, o2_warn=90)
    summary = build_executive_summary(
        readings=live + imported,
        dips=dips,
        listed_dips=dips,
        o2_warn=90,
        o2_critical=86,
        care_events=[],
        tz=UTC,
        day_start=start,
        day_end=start + timedelta(hours=4),
        movement_source="raw",
    )
    assert summary["monitored_seconds"] == 30
    assert summary["episode_summary"]["seconds_below_warn"] == 0
    sleep = {row["label"]: row for row in summary["sleep_states"]}
    assert sleep["Light sleep"]["monitored_minutes"] == 0.5
