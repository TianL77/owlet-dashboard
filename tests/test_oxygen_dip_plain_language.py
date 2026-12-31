"""Plain-language PDF labels, note placement, and compact report layout."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.auth_store import AuthStore
from app.dip_notes import (
    CARE_EVENT_DIP_NOTE_KIND,
    NOTE_RELATE_AFTER_SECONDS,
    NOTE_RELATE_BEFORE_SECONDS,
    format_note_offset,
    note_relates_to_window,
    relate_notes_to_windows,
    sanitize_dip_note_snapshot,
    snapshot_looks_bucket_snapped,
)
from app.main import create_app
from app.models import OwletReading
from app.oxygen_dip_labels import PDF_JARGON_STRINGS
from app.oxygen_dip_report import render_oxygen_dip_pdf
from app.oxygen_dips import SUMMARY_MIN_DURATION_SECONDS, build_dip_report
from app.store import ReadingStore
from tests.conftest import client_for, make_user
from tests.conftest import test_settings as make_settings

TZ = ZoneInfo("Africa/Johannesburg")
START = datetime(2026, 12, 29, 1, 0, tzinfo=UTC)


def _reading(
    offset_seconds: int,
    *,
    oxygen: float = 97,
    heart_rate: float = 140,
    movement: float = 2,
    sleep_state: str = "8",
) -> OwletReading:
    return OwletReading(
        device_serial="SOCK1",
        recorded_at=START + timedelta(seconds=offset_seconds),
        heart_rate=heart_rate,
        oxygen_saturation=oxygen,
        movement=movement,
        sleep_state=sleep_state,
    )


def _dip_rows(
    start_offset: int,
    *,
    duration_seconds: int,
    lowest: float,
    sleep_state: str = "8",
    heart_rate: float = 148,
) -> list[OwletReading]:
    rows = [_reading(start_offset - 5, oxygen=97, sleep_state=sleep_state)]
    for offset in range(0, duration_seconds, 5):
        oxygen = lowest if offset == duration_seconds // 2 else min(89.0, lowest + 3)
        rows.append(
            _reading(
                start_offset + offset,
                oxygen=oxygen,
                heart_rate=heart_rate + (offset // 5),
                sleep_state=sleep_state,
            )
        )
    rows.append(_reading(start_offset + duration_seconds, oxygen=95, sleep_state=sleep_state))
    return rows


def _pdf_text(pdf: bytes) -> str:
    return pdf.decode("latin-1", errors="ignore")


def _page_count(pdf: bytes) -> int:
    return pdf.count(b"/Type /Page") - pdf.count(b"/Type /Pages")


def test_note_relate_window_is_ten_minutes_before_and_five_after():
    start = START
    end = START + timedelta(seconds=40)
    assert note_relates_to_window(start - timedelta(seconds=NOTE_RELATE_BEFORE_SECONDS), start, end)
    assert not note_relates_to_window(
        start - timedelta(seconds=NOTE_RELATE_BEFORE_SECONDS + 1), start, end
    )
    assert note_relates_to_window(end + timedelta(seconds=NOTE_RELATE_AFTER_SECONDS), start, end)
    assert not note_relates_to_window(
        end + timedelta(seconds=NOTE_RELATE_AFTER_SECONDS + 1), start, end
    )
    assert format_note_offset(start - timedelta(minutes=3), start, end) == "note 3 min before"
    assert format_note_offset(end + timedelta(minutes=1), start, end) == "note 1 min after"
    assert format_note_offset(start + timedelta(seconds=10), start, end) == "during this dip"


def test_relate_notes_keeps_nearby_burping_and_drops_distant_notes():
    window = (START, START + timedelta(seconds=30))
    nearby = {
        "kind": CARE_EVENT_DIP_NOTE_KIND,
        "at": (START + timedelta(minutes=3)).isoformat(),
        "note": "Burping after feed",
    }
    distant = {
        "kind": CARE_EVENT_DIP_NOTE_KIND,
        "at": (START + timedelta(minutes=12)).isoformat(),
        "note": "Settled later",
    }
    attached, unmatched = relate_notes_to_windows([nearby, distant], [window])
    assert [note["note"] for note in attached[0]] == ["Burping after feed"]
    assert attached[0][0]["offset_label"] == "note 2 min after"
    assert [note["note"] for note in unmatched] == ["Settled later"]


def test_bucket_snapped_snapshot_is_rejected_on_write():
    bucket_start = datetime(2026, 12, 29, 17, 50, tzinfo=UTC)
    bucket_end = bucket_start + timedelta(minutes=5)
    assert snapshot_looks_bucket_snapped(bucket_start, bucket_end)
    start, end = sanitize_dip_note_snapshot(
        note_at=bucket_start.isoformat(),
        dip_start_at=bucket_start.isoformat(),
        dip_end_at=bucket_end.isoformat(),
    )
    assert start is None and end is None
    far_start = datetime(2026, 12, 29, 21, 6, 33, tzinfo=UTC)
    far_end = datetime(2026, 12, 29, 21, 6, 38, tzinfo=UTC)
    note_at = datetime(2026, 12, 29, 21, 15, tzinfo=UTC)
    cleared_start, cleared_end = sanitize_dip_note_snapshot(
        note_at=note_at.isoformat(),
        dip_start_at=far_start.isoformat(),
        dip_end_at=far_end.isoformat(),
    )
    assert cleared_start is None and cleared_end is None


def test_credible_events_rank_longest_then_lowest_oxygen():
    by_offset = {offset: _reading(offset) for offset in range(0, 900, 5)}
    for row in (
        _dip_rows(60, duration_seconds=20, lowest=88, heart_rate=150)
        + _dip_rows(400, duration_seconds=50, lowest=87, heart_rate=152)
        + _dip_rows(800, duration_seconds=50, lowest=84, heart_rate=155)
    ):
        by_offset[int((row.recorded_at - START).total_seconds())] = row
    rows = [by_offset[offset] for offset in sorted(by_offset)]
    report = build_dip_report(rows, o2_warn=90, o2_critical=86, care_events=[], tz=TZ)
    events = report["key_findings"]["credible_events"]
    assert [event["duration"] for event in events[:3]] == [
        "Single dip, 50 s",
        "Single dip, 50 s",
        "Single dip, 20 s",
    ]
    assert events[0]["lowest_o2"] == "84%"
    assert events[1]["lowest_o2"] == "87%"


def test_pdf_page_one_and_tables_use_plain_language_and_inline_notes():
    rows = [_reading(0, sleep_state="0")]
    rows.extend(_dip_rows(30, duration_seconds=55, lowest=88, sleep_state="0", heart_rate=147))
    rows.extend(_dip_rows(500, duration_seconds=20, lowest=87, heart_rate=151))
    dip_start = START + timedelta(seconds=30)
    care_events = [
        {
            "kind": CARE_EVENT_DIP_NOTE_KIND,
            "at": (dip_start + timedelta(minutes=1)).isoformat(),
            "note": "Burping after feed",
        },
        {
            "kind": "Feeding",
            "at": (dip_start - timedelta(minutes=40)).isoformat(),
            "method": "bottle",
            "amount_ml": 60,
            "duration_min": 12,
        },
        {
            "kind": CARE_EVENT_DIP_NOTE_KIND,
            "at": (START + timedelta(hours=2)).isoformat(),
            "note": "Settled after a startle",
        },
    ]
    daily = build_dip_report(
        rows, o2_warn=90, o2_critical=86, care_events=care_events, tz=TZ
    )
    summary = build_dip_report(
        rows,
        o2_warn=90,
        o2_critical=86,
        care_events=care_events,
        tz=TZ,
        min_duration_seconds=SUMMARY_MIN_DURATION_SECONDS,
    )
    daily_pdf = render_oxygen_dip_pdf(daily, day_iso="2026-12-29", tz=TZ)
    summary_pdf = render_oxygen_dip_pdf(summary, day_iso="2026-12-29", tz=TZ)
    daily_text = _pdf_text(daily_pdf)
    summary_text = _pdf_text(summary_pdf)
    for text in (daily_text, summary_text):
        for jargon in PDF_JARGON_STRINGS:
            assert jargon not in text
        assert "At a glance" in text
        assert "Credible events" in text
        assert "Minutes monitored" in text or "Time below 90%" in text
        assert "Lowest O2" in text
        assert "Burping after feed" in text
        assert "note 1 min after" in text
        assert "Feed" in text
        assert "Settled after a startle" in text
        assert "Settled after a startle" in text
        assert "Inactive" in text
        assert "Cluster" in text
        assert "Single dip," in text
        assert "clear sleep stage" in text
        assert "Dip graphs" in text
        assert "Interval values" not in text
    assert "Episode summary" not in daily_text
    assert "Appendix: All raw dips" not in daily_text
    assert "Dip graphs" in daily_text
    assert "Long dips" in summary_text
    assert "Episode summary" not in summary_text
    assert "Appendix: All raw dips" not in summary_text
    for text in (daily_text, summary_text):
        assert text.index("Sleep-state breakdown") < text.index("Credible events")
        assert text.index("Logged feeds") < text.index("Credible events")
        assert text.index("Around each feed") < text.index("Credible events")
    assert "handling" not in daily_text.lower() or "Burping after feed" in daily_text
    assert _page_count(summary_pdf) <= 4
    assert _page_count(daily_pdf) < 20


@pytest.mark.asyncio
async def test_new_notes_drop_bucket_windows_and_existing_rows_stay(tmp_path):
    store = ReadingStore(tmp_path / "owlet.sqlite3")
    auth = AuthStore(store.db_path)
    await store.init()
    user, session = await make_user(auth, "parent@example.test")
    account = await store.create_account(email="sock@example.test", user_id=user["id"])
    existing = await store.create_care_event(
        account_id=account["id"],
        at=datetime(2026, 12, 29, 17, 50, tzinfo=UTC),
        kind=CARE_EVENT_DIP_NOTE_KIND,
        note="Feeding",
        dip_start_at=datetime(2026, 12, 29, 17, 50, tzinfo=UTC),
        dip_end_at=datetime(2026, 12, 29, 17, 55, tzinfo=UTC),
    )
    app = create_app(store=store, settings=make_settings(), start_poller=False, auth_store=auth)
    with client_for(app, session) as client:
        created = client.post(
            "/api/events",
            json={
                "kind": CARE_EVENT_DIP_NOTE_KIND,
                "note": "Burping after feed",
                "at": "2026-12-29T21:15:00+00:00",
                "dip_start_at": "2026-12-29T21:06:33+00:00",
                "dip_end_at": "2026-12-29T21:06:38+00:00",
            },
        )
        listed = client.get("/api/events?hours=8760").json()["events"]
        patched_text_only = client.patch(
            f"/api/events/{existing['id']}",
            json={"note": "Feeding"},
        )
    assert created.status_code == 200
    created_event = created.json()["event"]
    assert created_event["dip_start_at"] in (None, "")
    assert created_event["dip_end_at"] in (None, "")
    unchanged = next(item for item in listed if item["id"] == existing["id"])
    assert unchanged["dip_start_at"].startswith("2026-12-29T17:50:00")
    assert patched_text_only.status_code == 200
    stored = await store.get_care_event(existing["id"])
    assert stored is not None
    assert stored["dip_start_at"].startswith("2026-12-29T17:50:00")
