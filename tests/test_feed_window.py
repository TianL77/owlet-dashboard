"""Feed start/end windows: logging, legacy rows, analysis buckets, and PDFs."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.auth_store import AuthStore
from app.dip_notes import format_feed_before_label
from app.feed_window import (
    FEED_IN_PROGRESS_MAX_MINUTES,
    format_feed_window_label,
    normalize_feed_write,
    resolve_feed_window,
)
from app.feed_window_stats import (
    FEED_WINDOW_NO_SOCK_DATA,
    build_feed_window_summaries,
    format_feed_window_stats_cell,
)
from app.main import create_app
from app.models import OwletReading
from app.oxygen_dip_labels import DAILY_GRAPHS_PER_PAGE, count_noun
from app.oxygen_dip_report import render_oxygen_dip_pdf
from app.oxygen_dip_summary import (
    FEED_CYCLE_BUCKET_LABELS,
    build_feed_cycle_breakdown,
    resolve_feed_windows,
)
from app.oxygen_dips import SUMMARY_MIN_DURATION_SECONDS, build_dip_report, find_raw_oxygen_dips
from app.store import ReadingStore
from tests.conftest import client_for, make_user
from tests.conftest import test_settings as make_settings

TZ = ZoneInfo("Africa/Johannesburg")
START = datetime(2026, 12, 29, 1, 3, tzinfo=UTC)


def _reading(
    offset_seconds: int,
    *,
    oxygen: float = 97,
    movement: float = 2,
    start: datetime = START,
) -> OwletReading:
    return OwletReading(
        device_serial="SOCK1",
        recorded_at=start + timedelta(seconds=offset_seconds),
        heart_rate=140,
        oxygen_saturation=oxygen,
        movement=movement,
        sleep_state="8",
    )


def _pdf_text(pdf: bytes) -> str:
    import subprocess
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "report.pdf"
        path.write_bytes(pdf)
        extracted = subprocess.check_output(["pdftotext", "-layout", str(path), "-"], text=True)
    return " ".join(extracted.split())


def test_count_noun_uses_singular_for_one():
    assert count_noun(1, "stretch") == "1 stretch"
    assert count_noun(2, "stretch") == "2 stretches"
    assert count_noun(1, "logged feed") == "1 logged feed"
    assert DAILY_GRAPHS_PER_PAGE >= 4


def test_start_and_end_derive_duration_and_label():
    end = START + timedelta(minutes=12)
    stored_end, duration = normalize_feed_write(start_at=START, ends_at=end, duration_min=None)
    assert stored_end == end
    assert duration == 12
    event = {"kind": "Feeding", "at": START.isoformat(), "ends_at": end.isoformat()}
    window = resolve_feed_window(event)
    assert window is not None
    assert window.duration_min == 12
    assert window.in_progress is False
    assert format_feed_window_label(event, TZ) == "Feed 03:03-03:15 (12 min)"
    seconds_event = {
        "kind": "Feeding",
        "at": START.replace(second=21).isoformat(),
        "ends_at": end.replace(second=18).isoformat(),
    }
    assert format_feed_window_label(seconds_event, TZ) == "Feed 03:03-03:15 (12 min)"


def test_end_must_be_after_start():
    with pytest.raises(ValueError, match="after the start"):
        normalize_feed_write(
            start_at=START,
            ends_at=START,
            duration_min=None,
        )


def test_start_only_recent_feed_is_in_progress():
    now = START + timedelta(minutes=8)
    event = {"kind": "Feeding", "at": START.isoformat()}
    window = resolve_feed_window(event, now=now)
    assert window is not None
    assert window.in_progress is True
    assert window.end_at is None
    assert format_feed_window_label(event, TZ, now=now) == "Feed 03:03 (in progress)"


def test_legacy_duration_row_derives_end_without_rewriting():
    event = {
        "kind": "Feeding",
        "at": START.isoformat(),
        "duration_min": 12,
    }
    window = resolve_feed_window(event, now=START + timedelta(days=2))
    assert window is not None
    assert window.end_source == "duration"
    assert window.end_at == START + timedelta(minutes=12)
    assert event.get("ends_at") is None
    assert format_feed_window_label(event, TZ) == "Feed 03:03-03:15 (12 min)"


def test_old_start_only_feed_uses_estimated_end_at_start():
    now = START + timedelta(minutes=FEED_IN_PROGRESS_MAX_MINUTES + 5)
    event = {"kind": "Feeding", "at": START.isoformat()}
    window = resolve_feed_window(event, now=now)
    assert window is not None
    assert window.in_progress is False
    assert window.end_estimated is True
    assert window.post_feed_anchor == START
    assert "end estimated" in format_feed_window_label(event, TZ, now=now)


def test_during_feed_and_after_feed_buckets_use_the_feed_end():
    feed_end = START + timedelta(minutes=12)
    rows = []
    for offset in range(0, 90 * 60, 5):
        stamp_min = offset / 60
        oxygen = 97
        if 4 <= stamp_min < 8:
            oxygen = 88
        elif 12 + 35 <= stamp_min < 12 + 37:
            oxygen = 87
        rows.append(_reading(offset, oxygen=oxygen))
    dips = find_raw_oxygen_dips(rows, o2_warn=90, o2_critical=86)
    windows, source = resolve_feed_windows(
        care_events=[{
            "kind": "Feeding",
            "at": START.isoformat(),
            "ends_at": feed_end.isoformat(),
            "duration_min": 12,
        }],
        day_start=START - timedelta(hours=1),
        day_end=START + timedelta(hours=3),
        tz=TZ,
        now=START + timedelta(hours=4),
    )
    assert source == "logged"
    buckets = build_feed_cycle_breakdown(
        readings=rows,
        dips=dips,
        feed_windows=windows,
        o2_warn=90,
        o2_critical=86,
        now=START + timedelta(hours=4),
    )
    assert [bucket["label"] for bucket in buckets] == list(FEED_CYCLE_BUCKET_LABELS)
    assert buckets[0]["label"] == "During feed"
    assert buckets[0]["stretch_count"] == 1
    assert buckets[0]["seconds_below_warn"] > 0
    after_30_60 = buckets[2]
    assert after_30_60["label"] == "30-60 min after"
    assert after_30_60["stretch_count"] == 1
    summaries = build_feed_window_summaries(
        readings=rows,
        care_events=[{
            "kind": "Feeding",
            "at": START.isoformat(),
            "ends_at": feed_end.isoformat(),
            "duration_min": 12,
        }],
        o2_warn=90,
        tz=TZ,
        now=START + timedelta(hours=4),
    )
    assert summaries[0]["label"] == "Feed 03:03-03:15 (12 min)"
    assert summaries[0]["during"]["seconds_below_warn"] > 0
    assert summaries[0]["after"][1]["seconds_below_warn"] > 0


def test_feed_window_cell_distinguishes_missing_sock_data_from_no_dips():
    assert format_feed_window_stats_cell({"monitored_seconds": 0}, warn=90) == FEED_WINDOW_NO_SOCK_DATA
    quiet = format_feed_window_stats_cell(
        {
            "monitored_seconds": 60,
            "seconds_below_warn": 0,
            "lowest_oxygen": 97,
            "average_movement": 2,
            "movement_share_percent": 0,
        },
        warn=90,
    )
    assert quiet.startswith("0s below 90%")
    assert FEED_WINDOW_NO_SOCK_DATA not in quiet
    assert "No dips recorded" not in quiet


def test_nearby_feed_label_uses_the_logged_window():
    dip_at = START + timedelta(minutes=40)
    label = format_feed_before_label(
        dip_at,
        [{
            "kind": "Feeding",
            "at": START.isoformat(),
            "ends_at": (START + timedelta(minutes=12)).isoformat(),
            "duration_min": 12,
        }],
        TZ,
    )
    assert label == "Feed 03:03-03:15 (12 min), 40 min earlier"


def test_pdf_lists_feed_window_and_plain_count_labels():
    feed_end = START + timedelta(minutes=12)
    rows = [_reading(-5, oxygen=97)]
    for offset in range(0, 50, 5):
        rows.append(_reading(20 * 60 + offset, oxygen=88 if offset == 20 else 89))
    rows.append(_reading(20 * 60 + 50, oxygen=95))
    care_events = [{
        "kind": "Feeding",
        "at": START.isoformat(),
        "ends_at": feed_end.isoformat(),
        "duration_min": 12,
        "method": "bottle",
        "amount_ml": 80,
    }]
    report = build_dip_report(
        rows,
        o2_warn=90,
        o2_critical=86,
        care_events=care_events,
        tz=TZ,
        day_start=START.replace(hour=0, minute=0),
        day_end=START.replace(hour=0, minute=0) + timedelta(days=1),
        min_duration_seconds=SUMMARY_MIN_DURATION_SECONDS,
    )
    text = _pdf_text(render_oxygen_dip_pdf(report, day_iso="2026-12-29", tz=TZ))
    assert "Feed 03:03-03:15 (12 min)" in text
    assert "During feed" in text
    assert "Around each feed" in text
    assert "No readings" not in text
    assert "1 stretches" not in text
    assert "logged feed(s)" not in text
    assert "nadir" not in text.lower()


@pytest.mark.asyncio
async def test_api_saves_start_end_and_in_progress_feeds(tmp_path):
    store = ReadingStore(tmp_path / "owlet.sqlite3")
    auth = AuthStore(store.db_path)
    await store.init()
    user, session = await make_user(auth, "parent@example.test")
    await store.create_account(email="sock@example.test", user_id=user["id"])
    app = create_app(store=store, settings=make_settings(), start_poller=False, auth_store=auth)
    start = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=20)
    end = start + timedelta(minutes=12)
    with client_for(app, session) as client:
        created = client.post(
            "/api/events",
            json={
                "kind": "Feeding",
                "method": "bottle",
                "amount_ml": 90,
                "at": start.isoformat(),
                "ends_at": end.isoformat(),
            },
        )
        bad = client.post(
            "/api/events",
            json={
                "kind": "Feeding",
                "at": start.isoformat(),
                "ends_at": start.isoformat(),
            },
        )
        open_feed = client.post(
            "/api/events",
            json={"kind": "Feeding", "method": "nursing", "at": datetime.now(UTC).isoformat()},
        )
        ended = client.patch(
            f"/api/events/{open_feed.json()['event']['id']}",
            json={"ends_at": datetime.now(UTC).isoformat()},
        )
        listed = client.get("/api/events?hours=24").json()["events"]
    assert created.status_code == 200
    event = created.json()["event"]
    assert event["duration_min"] == 12
    assert event["ends_at"].startswith(end.isoformat()[:19])
    assert event["feed_window_label"].startswith("Feed ")
    assert "(12 min)" in event["feed_window_label"]
    assert bad.status_code == 400
    assert open_feed.status_code == 200
    assert open_feed.json()["event"]["feed_in_progress"] is True
    assert ended.status_code == 200
    assert ended.json()["event"]["feed_in_progress"] is False
    stored = next(item for item in listed if item["id"] == event["id"])
    assert stored["ends_at"]


@pytest.mark.asyncio
async def test_legacy_sqlite_feed_row_stays_unchanged_when_ends_at_is_added(tmp_path):
    db_path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(db_path) as db:
        db.execute(
            """
            CREATE TABLE care_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER NOT NULL,
                at TEXT NOT NULL,
                kind TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                method TEXT NOT NULL DEFAULT '',
                amount_ml REAL,
                duration_min REAL
            )
            """
        )
        db.execute(
            "INSERT INTO care_events (account_id, at, kind, method, duration_min) VALUES (1, ?, 'Feeding', 'nursing', 12)",
            (START.isoformat(),),
        )
        db.commit()
        before = db.execute(
            "SELECT at, duration_min, method FROM care_events WHERE id = 1"
        ).fetchone()
    store = ReadingStore(db_path)
    await store.init()
    loaded = await store.get_care_event(1)
    assert loaded is not None
    assert loaded["duration_min"] == 12
    assert loaded["ends_at"] is None
    assert loaded["resolved_ends_at"].startswith((START + timedelta(minutes=12)).isoformat()[:19])
    with sqlite3.connect(db_path) as db:
        after = db.execute(
            "SELECT at, duration_min, method, ends_at FROM care_events WHERE id = 1"
        ).fetchone()
        columns = [row[1] for row in db.execute("PRAGMA table_info(care_events)")]
    assert after[:3] == before
    assert after[3] is None
    assert "ends_at" in columns


@pytest.mark.asyncio
async def test_share_mode_cannot_write_feed_windows(tmp_path):
    store = ReadingStore(tmp_path / "owlet.sqlite3")
    auth = AuthStore(store.db_path)
    await store.init()
    user, session = await make_user(auth, "parent@example.test")
    await store.create_account(email="sock@example.test", user_id=user["id"])
    app = create_app(
        store=store,
        settings=make_settings(owlet_share_token="test-share-token-123456"),
        start_poller=False,
        auth_store=auth,
    )
    shared = client_for(app).get("/share/test-share-token-123456").text
    assert "window.OWLET_SHARE_MODE = true" in shared
    assert "body.share-mode #feedStart" in shared
    assert client_for(app).post(
        "/share/test-share-token-123456/api/events",
        json={
            "kind": "Feeding",
            "at": START.isoformat(),
            "ends_at": (START + timedelta(minutes=12)).isoformat(),
        },
    ).status_code in {401, 404, 405}
    with client_for(app, session) as client:
        assert "id=\"feedStart\"" in client.get("/").text
