from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.models import OwletReading
from app.oxygen_dip_findings import (
    CREDIBLE_EVENTS_TITLE,
    FINDINGS_CREDIBLE_OVERFLOW,
    FINDINGS_DETAIL_TITLE,
    FINDINGS_GLANCE_MAX_CREDIBLE_EVENTS,
    FINDINGS_LAST_FEED_BEFORE_PREFIX,
    FINDINGS_NO_FEED_BEFORE,
    GLANCE_TITLE,
    GLOSSARY_TITLE,
    KEY_FINDINGS_TITLE,
    findings_plain_text,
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
    text = findings_plain_text(findings)
    detail = " ".join(findings["sentences"])
    assert findings["title"] == KEY_FINDINGS_TITLE
    assert findings["glance_title"] == GLANCE_TITLE
    assert "No dips" in detail
    assert "estimated" in text.lower() or "No feeds were logged" in text
    assert "not a diagnosis" in text.lower() or "Not a diagnosis" in text
    assert any(entry["term"] == "Inactive" for entry in findings["glossary"])
    inactive = next(entry["meaning"] for entry in findings["glossary"] if entry["term"] == "Inactive")
    assert "clear sleep stage" in inactive
    assert "charging" in inactive.lower()
    assert "code 0" not in inactive
    cluster = next(entry["meaning"] for entry in findings["glossary"] if entry["term"] == "Cluster")
    assert "several short dips close together" in cluster
    assert findings["suspect_line"].startswith("Suspect:")


def test_key_findings_no_feeds_logged_uses_estimated_anchor_caveat():
    report = build_dip_report(
        _credible_dip_rows(),
        o2_warn=90,
        care_events=[],
        tz=TZ,
        day_start=START,
        day_end=START + timedelta(hours=3),
    )
    text = findings_plain_text(report["key_findings"])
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
    assert findings["credible_events"] == []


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
    findings = report["key_findings"]
    text = findings_plain_text(findings)
    dip = report["dips"][0]
    clock = dip.start_at.astimezone(TZ).strftime("%H:%M:%S")
    assert clock in text
    assert "lowest oxygen" in " ".join(findings["sentences"])
    assert findings["credible_events"]
    assert "Logged feeds from the care log" in format_feed_cycle_source_note(
        source=FEED_ANCHOR_SOURCE_LOGGED,
        care_events=report["care_events"],
        tz=TZ,
        day_iso="2026-07-02",
        window_start=START,
        window_end=START + timedelta(hours=3),
    )


def _shift_readings(rows: list[OwletReading], seconds: int) -> list[OwletReading]:
    shifted = []
    for row in rows:
        shifted.append(
            OwletReading(
                device_serial=row.device_serial,
                recorded_at=row.recorded_at + timedelta(seconds=seconds),
                heart_rate=row.heart_rate,
                oxygen_saturation=row.oxygen_saturation,
                movement=row.movement,
                sleep_state=row.sleep_state,
                charging=row.charging,
            )
        )
    return shifted


def test_last_feed_before_ignores_feeds_after_the_dip():
    rows = _shift_readings(_credible_dip_rows(), 40 * 60)
    dip_start = START + timedelta(minutes=40, seconds=10)
    later_feed = dip_start + timedelta(minutes=40)
    earlier_feed = dip_start - timedelta(minutes=25)
    report = build_dip_report(
        rows,
        o2_warn=90,
        care_events=[
            {"kind": CARE_EVENT_FEED_KIND, "at": later_feed.isoformat()},
            {"kind": CARE_EVENT_FEED_KIND, "at": earlier_feed.isoformat()},
        ],
        tz=TZ,
        day_start=START,
        day_end=START + timedelta(hours=3),
        min_duration_seconds=SUMMARY_MIN_DURATION_SECONDS,
    )
    findings = report["key_findings"]
    detail = " ".join(findings["sentences"])
    later_clock = later_feed.astimezone(TZ).strftime("%H:%M")
    earlier_clock = earlier_feed.astimezone(TZ).strftime("%H:%M")
    credible_sentence = next(
        sentence for sentence in findings["sentences"] if FINDINGS_LAST_FEED_BEFORE_PREFIX in sentence
    )
    assert earlier_clock in credible_sentence
    assert later_clock not in credible_sentence
    assert later_clock not in findings["credible_events"][0]["feed"]
    assert earlier_clock in findings["credible_events"][0]["feed"]
    assert "started within 3 hours after a logged feed" in detail
    assert "nearest logged feed" not in detail


def test_no_logged_feed_before_when_only_later_feeds_exist():
    rows = _credible_dip_rows()
    dip_start = START + timedelta(seconds=10)
    later_feed = dip_start + timedelta(hours=1)
    report = build_dip_report(
        rows,
        o2_warn=90,
        care_events=[{"kind": CARE_EVENT_FEED_KIND, "at": later_feed.isoformat()}],
        tz=TZ,
        day_start=START,
        day_end=START + timedelta(hours=3),
        min_duration_seconds=SUMMARY_MIN_DURATION_SECONDS,
    )
    findings = report["key_findings"]
    detail = " ".join(findings["sentences"])
    credible_sentence = next(
        sentence for sentence in findings["sentences"] if FINDINGS_NO_FEED_BEFORE in sentence
    )
    later_clock = later_feed.astimezone(TZ).strftime("%H:%M:%S")
    assert FINDINGS_NO_FEED_BEFORE in detail
    assert "started within 3 hours after a logged feed" not in detail
    assert findings["credible_events"][0]["feed"] == FINDINGS_NO_FEED_BEFORE
    assert later_clock not in credible_sentence


def test_glance_block_lists_compact_metrics_for_summary_and_daily():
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
    for min_duration in (0, SUMMARY_MIN_DURATION_SECONDS):
        report = build_dip_report(
            rows,
            o2_warn=90,
            care_events=[],
            tz=TZ,
            min_duration_seconds=min_duration,
        )
        findings = report["key_findings"]
        labels = [item["label"] for item in findings["glance"]["metrics"]]
        assert "Lowest O2" in labels
        assert "Time below 90%" in labels
        assert "Longest credible stretch" in labels
        assert findings["credible_title"] == CREDIBLE_EVENTS_TITLE
        assert findings["detail_title"] == FINDINGS_DETAIL_TITLE
        assert findings["sentences"]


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
    assert GLANCE_TITLE in text
    assert CREDIBLE_EVENTS_TITLE in text
    assert FINDINGS_DETAIL_TITLE not in text
    assert GLOSSARY_TITLE in text
    assert "Inactive" in text
    assert "code 0" not in text
    assert "clear sleep stage" in text
    assert "Suspect:" in text
    assert "Excluding suspect stretches" in text
    assert "Episode summary" not in text
    assert "not a medical monitor" in text
    assert "Sleep state" in text
    assert "Long dips" in text


def _many_credible_dip_rows(count: int) -> list[OwletReading]:
    dip_seconds = 40
    gap_seconds = 140
    rows: list[OwletReading] = []
    offset = 0
    for _ in range(count):
        for _lead in range(gap_seconds // 5):
            rows.append(_reading(offset, oxygen=97, sleep_state="8"))
            offset += 5
        for _step in range(dip_seconds // 5):
            rows.append(
                _reading(
                    offset,
                    oxygen=84,
                    heart_rate=142,
                    movement=2,
                    sleep_state="8",
                )
            )
            offset += 5
        rows.append(_reading(offset, oxygen=96, sleep_state="8"))
        offset += 5
    rows.append(_reading(offset, oxygen=97, sleep_state="8"))
    return rows


def test_credible_overflow_counts_remaining_dips_without_removed_tables():
    listed_count = FINDINGS_GLANCE_MAX_CREDIBLE_EVENTS + 4
    report = build_dip_report(
        _many_credible_dip_rows(listed_count),
        o2_warn=90,
        o2_critical=86,
        care_events=[],
        tz=TZ,
    )
    findings = report["key_findings"]
    remaining = listed_count - FINDINGS_GLANCE_MAX_CREDIBLE_EVENTS
    expected = FINDINGS_CREDIBLE_OVERFLOW.format(remaining=remaining)
    assert findings["credible_overflow"] == expected
    text = findings_plain_text(findings)
    pdf = render_oxygen_dip_pdf(report, day_iso="2026-07-02", tz=TZ)
    pdf_text = pdf.decode("latin-1", errors="ignore")
    assert expected in text
    assert expected in pdf_text
    assert "tables below" not in text
    assert "tables below" not in pdf_text
    assert "Episode summary" not in pdf_text
    assert "Appendix" not in pdf_text
