from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.models import OwletReading
from app.oxygen_dip_findings import (
    GLOSSARY_TITLE,
    KEY_FINDINGS_TITLE,
    format_feed_cycle_source_note,
)
from app.oxygen_dip_report import render_oxygen_dip_pdf
from app.oxygen_dip_summary import FEED_ANCHOR_SOURCE_ESTIMATED, FEED_ANCHOR_SOURCE_LOGGED
from app.oxygen_dips import CARE_EVENT_FEED_KIND, SUMMARY_MIN_DURATION_SECONDS, build_dip_report

START = datetime(2026, 7, 2, 6, 0, tzinfo=UTC)
TZ = ZoneInfo("America/New_York")


def _reading(
    offset_seconds: int,
    *,
    oxygen: float | None = 97,
    heart_rate: float | None = 140,
    movement: float | None = 2,
    sleep_state: str | None = "8",
    charging: bool = False,
) -> OwletReading:
    return OwletReading(
        device_serial="SOCK1",
        recorded_at=START + timedelta(seconds=offset_seconds),
        heart_rate=heart_rate,
        oxygen_saturation=oxygen,
        movement=movement,
        sleep_state=sleep_state,
        charging=charging,
    )


def _quiet_day() -> list[OwletReading]:
    return [_reading(offset, oxygen=97) for offset in range(0, 120, 5)]


def _credible_dip_rows() -> list[OwletReading]:
    rows = [_reading(0, oxygen=97, sleep_state="1")]
    oxygen_values = [88, 86, 84, 85, 86, 87, 88, 89, 88, 87]
    for index, oxygen in enumerate(oxygen_values):
        rows.append(
            _reading(10 + index * 5, oxygen=oxygen, heart_rate=150 + index, movement=8, sleep_state="1")
        )
    rows.append(_reading(60, oxygen=96, sleep_state="1"))
    return rows


def _frozen_dip_rows(start_offset: int = 120) -> list[OwletReading]:
    rows = []
    for offset in range(start_offset, start_offset + 55, 5):
        rows.append(
            _reading(offset, oxygen=88, heart_rate=147, movement=3, sleep_state="0")
        )
    rows.append(_reading(start_offset + 55, oxygen=95, heart_rate=145, sleep_state="0"))
    return rows


def test_key_findings_no_dips_still_explains_the_day():
    report = build_dip_report(
        _quiet_day(),
        o2_warn=90,
        care_events=[],
        tz=TZ,
        day_start=START,
        day_end=START + timedelta(hours=2),
        min_duration_seconds=SUMMARY_MIN_DURATION_SECONDS,
    )
    findings = report["key_findings"]
    text = " ".join(findings["sentences"])
    assert findings["title"] == KEY_FINDINGS_TITLE
    assert "No dips" in text
    assert "estimated" in text.lower() or "No feeds were logged" in text
    assert "not a diagnosis" in text
    assert any(entry["term"] == "Inactive" for entry in findings["glossary"])
    inactive = next(entry["meaning"] for entry in findings["glossary"] if entry["term"] == "Inactive")
    assert "code 0" in inactive
    assert "not the same as" in inactive.lower() or "not the same as an offline" in inactive


def test_key_findings_no_feeds_logged_uses_estimated_anchor_caveat():
    report = build_dip_report(
        _credible_dip_rows(),
        o2_warn=90,
        care_events=[],
        tz=TZ,
        day_start=START,
        day_end=START + timedelta(hours=3),
    )
    text = " ".join(report["key_findings"]["sentences"])
    assert "No feeds were logged" in text
    note = format_feed_cycle_source_note(
        source=FEED_ANCHOR_SOURCE_ESTIMATED,
        care_events=[],
        tz=TZ,
        day_iso="2026-07-02",
        window_start=START,
        window_end=START + timedelta(hours=3),
    )
    assert "estimated 3-hour anchors" in note


def test_key_findings_all_suspect_does_not_invent_a_credible_event():
    rows = [_reading(0, oxygen=97)]
    rows.extend(_frozen_dip_rows(10))
    report = build_dip_report(
        rows,
        o2_warn=90,
        care_events=[],
        tz=TZ,
        min_duration_seconds=SUMMARY_MIN_DURATION_SECONDS,
    )
    findings = report["key_findings"]
    text = " ".join(findings["sentences"])
    assert findings["suspect_dip_count"] >= 1
    assert findings["credible_dip_count"] == 0
    assert "Every listed dip was flagged" in text
    assert "more credible listed events" not in text


def test_key_findings_names_credible_events_without_hardcoded_clock_times():
    rows = _credible_dip_rows()
    feed_at = START + timedelta(minutes=5)
    report = build_dip_report(
        rows,
        o2_warn=90,
        care_events=[{"kind": CARE_EVENT_FEED_KIND, "at": feed_at.isoformat()}],
        tz=TZ,
        day_start=START,
        day_end=START + timedelta(hours=3),
        min_duration_seconds=SUMMARY_MIN_DURATION_SECONDS,
    )
    text = " ".join(report["key_findings"]["sentences"])
    dip = report["dips"][0]
    clock = dip.start_at.astimezone(TZ).strftime("%H:%M:%S")
    assert clock in text
    assert "lowest oxygen" in text
    assert "Logged feeds from the care log" in format_feed_cycle_source_note(
        source=FEED_ANCHOR_SOURCE_LOGGED,
        care_events=report["care_events"],
        tz=TZ,
        day_iso="2026-07-02",
        window_start=START,
        window_end=START + timedelta(hours=3),
    )


def test_pdf_page_one_includes_findings_glossary_and_suspect_tag():
    rows = [_reading(0, oxygen=97)]
    rows.extend(_frozen_dip_rows(10))
    for row in _credible_dip_rows():
        rows.append(
            _reading(
                int((row.recorded_at - START).total_seconds()) + 180,
                oxygen=row.oxygen_saturation,
                heart_rate=row.heart_rate,
                movement=row.movement,
                sleep_state=row.sleep_state,
            )
        )
    report = build_dip_report(
        rows,
        o2_warn=90,
        o2_critical=86,
        care_events=[
            {
                "kind": "Dip note",
                "at": (START + timedelta(seconds=10)).isoformat(),
                "note": "Changed diaper to refit the sock",
            }
        ],
        tz=TZ,
        min_duration_seconds=SUMMARY_MIN_DURATION_SECONDS,
    )
    pdf = render_oxygen_dip_pdf(report, day_iso="2026-07-02", tz=TZ)
    text = pdf.decode("latin-1", errors="ignore")
    assert KEY_FINDINGS_TITLE in text
    assert GLOSSARY_TITLE in text
    assert "Inactive" in text
    assert "code 0" in text
    assert "Suspect:" in text
    assert "Excluding suspect stretches" in text
    assert "As recorded" in text
    assert "not a medical monitor" in text
    # Column headers from the earlier layout stay in place.
    assert "Sleep state" in text
    assert "Individual raw dips" in text
