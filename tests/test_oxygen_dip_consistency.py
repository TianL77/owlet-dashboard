from datetime import UTC, date, datetime, timedelta
from zoneinfo import ZoneInfo

from app.models import HISTORY_SOURCE, OwletReading
from app.oxygen_dip_flags import note_indicates_handling
from app.oxygen_dip_report import render_oxygen_dip_pdf
from app.oxygen_dip_weekly import build_weekly_report, resolve_weekly_range
from app.oxygen_dip_weekly_report import render_weekly_oxygen_pdf
from app.oxygen_dips import SUMMARY_MIN_DURATION_SECONDS, build_dip_report, local_day_bounds

TZ = ZoneInfo("Africa/Johannesburg")
START, DAY_END = local_day_bounds(date(2026, 12, 30), TZ)


def _reading(
    offset_seconds: int,
    *,
    oxygen: float | None = 97,
    heart_rate: float | None = 140,
    movement: float | None = 2,
    sleep_state: str | None = "8",
    start: datetime | None = None,
    backfill: bool = False,
) -> OwletReading:
    recorded = (start or START) + timedelta(seconds=offset_seconds)
    return OwletReading(
        device_serial="SOCK1",
        recorded_at=recorded,
        heart_rate=heart_rate,
        oxygen_saturation=oxygen,
        movement=movement,
        sleep_state=sleep_state,
        raw={"source": HISTORY_SOURCE} if backfill else {},
    )


def _day_rows() -> list[OwletReading]:
    rows = [_reading(offset, oxygen=97, sleep_state="8") for offset in range(0, 60, 5)]
    oxygen_values = [88, 86, 84, 85, 86, 87, 88, 89]
    for index, oxygen in enumerate(oxygen_values):
        rows.append(
            _reading(
                120 + index * 5,
                oxygen=oxygen,
                heart_rate=150 + index,
                sleep_state="15" if index < 4 else "1",
            )
        )
    rows.append(_reading(160, oxygen=96, sleep_state="8"))
    rows.extend(_reading(offset, oxygen=97, sleep_state="8") for offset in range(180, 240, 5))
    # Suspect frozen stretch with a lower reading.
    for offset in range(300, 360, 5):
        rows.append(_reading(offset, oxygen=80, heart_rate=147, movement=3, sleep_state="0"))
    rows.append(_reading(360, oxygen=95, sleep_state="8"))
    return rows


def test_lowest_o2_and_sleep_seconds_match_across_daily_and_summary():
    rows = _day_rows()
    daily = build_dip_report(
        rows,
        o2_warn=90,
        o2_critical=86,
        tz=TZ,
        day_start=START,
        day_end=DAY_END,
    )
    summary = build_dip_report(
        rows,
        o2_warn=90,
        o2_critical=86,
        tz=TZ,
        day_start=START,
        day_end=DAY_END,
        min_duration_seconds=SUMMARY_MIN_DURATION_SECONDS,
    )
    assert daily["lowest_oxygen"] == 80
    assert summary["lowest_oxygen"] == daily["lowest_oxygen"]
    assert daily["lowest_excluding_suspect_differs"]
    sleep_lows = [
        row.get("lowest_oxygen")
        for row in daily["executive_summary"]["sleep_states"]
        if row.get("lowest_oxygen") is not None
    ]
    assert min(sleep_lows) == daily["lowest_oxygen"]
    sleep_sum = sum(
        int(row.get("seconds_below_warn") or 0)
        for row in daily["executive_summary"]["sleep_states"]
    )
    assert sleep_sum == daily["executive_summary"]["seconds_below_warn"]
    assert sleep_sum == daily["day_metrics"]["seconds_below_warn"]
    excluding_sum = sum(
        int(row.get("seconds_below_warn") or 0)
        for row in daily["executive_summary"]["sleep_states_excluding_suspect"]
    )
    assert excluding_sum == daily["executive_summary"]["seconds_below_warn_excluding_suspect"]
    daily_text = render_oxygen_dip_pdf(daily, day_iso="2026-12-30", tz=TZ).decode(
        "latin-1", errors="ignore"
    )
    summary_text = render_oxygen_dip_pdf(summary, day_iso="2026-12-30", tz=TZ).decode(
        "latin-1", errors="ignore"
    )
    assert "80.0%" in daily_text
    assert "80.0%" in summary_text
    assert "Lowest O2 excluding suspect stretches" in daily_text
    assert "Lowest O2 excluding suspect stretches" in summary_text
    assert "Coverage" in daily_text
    assert "Monitored time" in daily_text
    assert "Seconds below 86%" in daily_text


def test_previous_day_note_stays_out_unless_it_sits_next_to_an_early_dip():
    rows = [_reading(offset, oxygen=97) for offset in range(0, 40, 5)]
    for offset in range(40, 80, 5):
        rows.append(_reading(offset, oxygen=84, heart_rate=148))
    rows.append(_reading(80, oxygen=96))
    leaked = {
        "kind": "Dip note",
        "at": (START - timedelta(hours=2, minutes=45)).isoformat(),
        "note": "Burping after feed",
    }
    overnight = {
        "kind": "Dip note",
        "at": (START - timedelta(minutes=4)).isoformat(),
        "note": "Settled after a startle",
    }
    report = build_dip_report(
        rows,
        o2_warn=90,
        o2_critical=86,
        care_events=[leaked, overnight],
        tz=TZ,
        day_start=START,
        day_end=DAY_END,
    )
    notes = [str(event.get("note") or "") for event in report["care_events"]]
    assert "Burping after feed" not in notes
    assert "Settled after a startle" in notes
    text = render_oxygen_dip_pdf(report, day_iso="2026-12-30", tz=TZ).decode(
        "latin-1", errors="ignore"
    )
    assert "Burping after feed" not in text
    assert "2026-12-29" in text


def test_handling_classifier_ignores_power_and_wifi_notes():
    assert note_indicates_handling("nappy change and sock refit")
    assert note_indicates_handling("picked up")
    assert not note_indicates_handling("electricity came back on")
    assert not note_indicates_handling("wifi dropped")
    assert not note_indicates_handling("Burping after feed")
    assert not note_indicates_handling("bottle 90 ml")


def test_near_duplicate_feeds_group_as_one_session_without_repeated_amounts():
    rows = [_reading(offset, oxygen=97) for offset in range(0, 120, 5)]
    feeds = [
        {
            "kind": "Feeding",
            "at": (START + timedelta(hours=20, minutes=50)).isoformat(),
            "method": "bottle",
            "amount_ml": 20,
            "note": "top-up",
        },
        {
            "kind": "Feeding",
            "at": (START + timedelta(hours=20, minutes=54)).isoformat(),
            "method": "bottle",
            "amount_ml": 90,
            "thickener_ml": 5,
            "thickener_name": "Nutilis",
        },
    ]
    report = build_dip_report(
        rows,
        o2_warn=90,
        care_events=feeds,
        tz=TZ,
        day_start=START,
        day_end=DAY_END,
    )
    text = render_oxygen_dip_pdf(report, day_iso="2026-12-30", tz=TZ).decode(
        "latin-1", errors="ignore"
    )
    assert "20 ml + 90 ml" in text
    assert "top-up" in text
    assert "bottle 20 ml" not in text
    assert "bottle 90 ml" not in text
    summaries = report["executive_summary"]["feed_window_summaries"]
    assert len(summaries) == 1
    assert "top-up" in summaries[0]["label"]


def test_weekly_range_defaults_to_monday_and_marks_averaged_days():
    start, end = resolve_weekly_range(
        start_value="2026-12-30",
        end_value=None,
        today=datetime(2026, 12, 30, tzinfo=UTC).date(),
    )
    assert start.isoformat() == "2026-12-28"
    assert end.isoformat() == "2027-01-03"
    live_start = datetime(2026, 12, 30, 6, 0, tzinfo=UTC)
    readings = [_reading(offset, oxygen=97, start=live_start) for offset in range(0, 60, 5)]
    for offset in range(60, 100, 5):
        readings.append(_reading(offset, oxygen=84, start=live_start, heart_rate=150))
    readings.append(_reading(100, oxygen=96, start=live_start))
    imported = [
        _reading(0, oxygen=94, start=datetime(2026, 12, 28, 6, 0, tzinfo=UTC), backfill=True),
        _reading(60, oxygen=93, start=datetime(2026, 12, 28, 6, 0, tzinfo=UTC), backfill=True),
    ]
    report = build_weekly_report(
        readings=readings + imported,
        care_events=[],
        start_day=start,
        end_day=end,
        tz=TZ,
        o2_warn=90,
        o2_critical=86,
        movement_source="raw",
        extracted_at=datetime(2026, 12, 30, 14, 0, tzinfo=TZ),
    )
    averaged = next(day for day in report["days"] if day["date"] == "2026-12-28")
    live = next(day for day in report["days"] if day["date"] == "2026-12-30")
    future = next(day for day in report["days"] if day["date"] == "2026-12-31")
    assert averaged["averaged_only"]
    assert averaged["label"] == "averaged data only"
    assert not live["averaged_only"]
    assert live["partial"]
    assert future["future"]
    pdf = render_weekly_oxygen_pdf(report, tz=TZ)
    text = pdf.decode("latin-1", errors="ignore")
    assert pdf.startswith(b"%PDF-")
    assert "averaged data only" in text
    assert "avg O2" in text
    assert "partial" in text
    assert "14:00" in text
    assert "Top credible events" in text
    assert "weekly O2 report" in text


def test_isolated_low_after_reconnect_is_suspect_and_sleep_lowest_matches():
    rows = [
        OwletReading(
            device_serial="SOCK1",
            recorded_at=START + timedelta(seconds=0),
            heart_rate=140,
            oxygen_saturation=97,
            movement=2,
            sleep_state="8",
            charging=True,
        )
    ]
    rows.extend(_reading(offset, oxygen=97, sleep_state="8") for offset in range(20, 40, 5))
    rows.append(
        _reading(40, oxygen=80, heart_rate=150, movement=20, sleep_state="1")
    )
    rows.extend(_reading(offset, oxygen=97, sleep_state="8") for offset in range(45, 200, 5))
    for offset, oxygen in enumerate([89, 86, 83, 84, 86, 88, 90]):
        rows.append(
            _reading(220 + offset * 5, oxygen=oxygen, heart_rate=150, sleep_state="15")
        )
    rows.append(_reading(260, oxygen=96, sleep_state="8"))
    note = {
        "kind": "Dip note",
        "at": (START + timedelta(seconds=40)).isoformat(),
        "note": "Picked up while the sock reconnected",
    }
    report = build_dip_report(
        rows,
        o2_warn=90,
        o2_critical=86,
        care_events=[note],
        tz=TZ,
        day_start=START,
        day_end=DAY_END,
    )
    assert report["lowest_oxygen"] == 80
    assert report["lowest_excluding_suspect_differs"]
    assert report["lowest_oxygen_excluding_suspect"] == 83
    assert "just after the sock reconnected" in report["lowest_oxygen_reasons"]
    assert "while being handled" in report["lowest_oxygen_reasons"]
    sleep_lows = [
        row.get("lowest_oxygen")
        for row in report["executive_summary"]["sleep_states"]
        if row.get("lowest_oxygen") is not None
    ]
    assert min(sleep_lows) == 80
    text = render_oxygen_dip_pdf(report, day_iso="2026-12-30", tz=TZ).decode(
        "latin-1", errors="ignore"
    )
    assert "just after the sock reconnected" in text
    assert "while being handled" in text
    assert "Lowest O2 excluding suspect stretches" in text


def test_nursing_top_up_detail_stays_in_logged_feeds():
    rows = [_reading(offset, oxygen=97) for offset in range(0, 60, 5)]
    feeds = [
        {
            "kind": "Feeding",
            "at": (START + timedelta(hours=12)).isoformat(),
            "ends_at": (START + timedelta(hours=12, minutes=15)).isoformat(),
            "method": "nursing",
            "duration_min": 15,
            "amount_ml": 50,
        }
    ]
    report = build_dip_report(
        rows,
        o2_warn=90,
        care_events=feeds,
        tz=TZ,
        day_start=START,
        day_end=DAY_END,
    )
    text = render_oxygen_dip_pdf(report, day_iso="2026-12-30", tz=TZ).decode(
        "latin-1", errors="ignore"
    )
    assert "nursing + bottle top-up" in text
    assert "50 ml" in text


def test_coverage_mentions_imported_averaged_hours():
    imported = [
        _reading(offset, oxygen=95, backfill=True, sleep_state=None, heart_rate=None)
        for offset in range(0, 3600, 60)
    ]
    live = [_reading(offset, oxygen=97) for offset in range(3600, 3720, 5)]
    report = build_dip_report(
        live + imported,
        o2_warn=90,
        tz=TZ,
        day_start=START,
        day_end=DAY_END,
    )
    assert "live, plus" in report["coverage_label"]
    assert "h averaged" in report["coverage_label"]
    text = render_oxygen_dip_pdf(report, day_iso="2026-12-30", tz=TZ).decode(
        "latin-1", errors="ignore"
    )
    assert "live, plus" in text


def test_weekly_trend_verdict_uses_complete_days_best_and_worst():
    from app.oxygen_dip_weekly import _trend_verdict

    verdict = _trend_verdict(
        [
            {
                "date": "2026-12-28",
                "partial": False,
                "monitored_hours": 10,
                "seconds_below_warn_per_hour": 143.8,
            },
            {
                "date": "2026-12-29",
                "partial": False,
                "monitored_hours": 20,
                "seconds_below_warn_per_hour": 226.3,
            },
            {
                "date": "2026-12-30",
                "partial": True,
                "monitored_hours": 8,
                "seconds_below_warn_per_hour": 50.6,
            },
        ],
        90,
    )
    assert "highest on 2026-12-29" in verdict
    assert "lowest on 2026-12-28" in verdict
    assert "rose" in verdict
    assert "broadly similar" not in verdict
