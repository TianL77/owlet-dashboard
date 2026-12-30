"""Feed notes accept free text beyond the old 60-character input cap."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.auth_store import AuthStore
from app.feed_units import FEED_NOTE_MAX_CHARS
from app.main import create_app
from app.oxygen_dip_report import render_oxygen_dip_pdf
from app.oxygen_dips import build_dip_report
from app.store import ReadingStore
from tests.conftest import client_for, make_user
from tests.conftest import test_settings as make_settings

LONG_FEED_NOTE = (
    "He took the bottle slowly, paused twice to burp, then finished the rest "
    "after a short walk around the room. Thickener mixed evenly and there was "
    "no spit-up afterwards."
)


@pytest.mark.asyncio
async def test_feed_note_longer_than_sixty_chars_is_stored_in_full(tmp_path):
    store = ReadingStore(tmp_path / "owlet.sqlite3")
    await store.init()
    auth_store = AuthStore(store.db_path)
    user, session = await make_user(auth_store, "parent@example.test")
    await store.create_account(email="sock@example.test", user_id=user["id"])
    app = create_app(store=store, settings=make_settings(), start_poller=False, auth_store=auth_store)
    with client_for(app, session) as client:
        created = client.post(
            "/api/events",
            json={
                "kind": "Feeding",
                "method": "bottle",
                "amount_ml": 90,
                "note": LONG_FEED_NOTE,
            },
        )
        html = client.get("/").text
        night = client.get("/night").text
    assert created.status_code == 200
    event = created.json()["event"]
    assert event["note"] == LONG_FEED_NOTE
    assert len(event["note"]) > 60
    assert 'id="feedCareNote"' in html
    assert "<textarea id=\"feedCareNote\"" in html
    assert 'maxlength="60"' not in html
    assert "feed-note-chips" in html
    assert "Spit up" in html
    assert "Feeds" in night


@pytest.mark.asyncio
async def test_feed_note_over_safety_cap_is_rejected_not_truncated(tmp_path):
    store = ReadingStore(tmp_path / "owlet.sqlite3")
    await store.init()
    auth_store = AuthStore(store.db_path)
    user, session = await make_user(auth_store, "parent@example.test")
    await store.create_account(email="sock@example.test", user_id=user["id"])
    app = create_app(store=store, settings=make_settings(), start_poller=False, auth_store=auth_store)
    too_long = "n" * (FEED_NOTE_MAX_CHARS + 1)
    with client_for(app, session) as client:
        rejected = client.post(
            "/api/events",
            json={"kind": "Feeding", "method": "bottle", "amount_ml": 60, "note": too_long},
        )
        listed = client.get("/api/events?hours=24").json()["events"]
        accepted_note = "n" * FEED_NOTE_MAX_CHARS
        accepted = client.post(
            "/api/events",
            json={"kind": "Feeding", "method": "bottle", "amount_ml": 60, "note": accepted_note},
        )
        patched = client.patch(
            f"/api/events/{accepted.json()['event']['id']}",
            json={"note": too_long},
        )
        reloaded = client.get("/api/events?hours=24").json()["events"]
    assert rejected.status_code == 400
    assert listed == []
    assert accepted.status_code == 200
    assert accepted.json()["event"]["note"] == accepted_note
    assert patched.status_code == 400
    assert reloaded[0]["note"] == accepted_note


@pytest.mark.asyncio
async def test_share_mode_cannot_write_feed_notes(tmp_path):
    store = ReadingStore(tmp_path / "owlet.sqlite3")
    await store.init()
    auth_store = AuthStore(store.db_path)
    user, session = await make_user(auth_store, "parent@example.test")
    account = await store.create_account(email="sock@example.test", user_id=user["id"])
    await store.create_care_event(
        account_id=account["id"],
        at=datetime.now(UTC) - timedelta(minutes=10),
        kind="Feeding",
        method="bottle",
        amount_ml=80,
        note=LONG_FEED_NOTE,
    )
    token = "test-share-token-123456"
    app = create_app(
        store=store,
        settings=make_settings(owlet_share_token=token),
        start_poller=False,
        auth_store=auth_store,
    )
    shared = client_for(app).get(f"/share/{token}").text
    assert "window.OWLET_SHARE_MODE = true" in shared
    assert LONG_FEED_NOTE[:40] in shared or "owletFormatFeedEvent" in shared
    denied = client_for(app).post(
        f"/share/{token}/api/events",
        json={"kind": "Feeding", "method": "bottle", "amount_ml": 50, "note": LONG_FEED_NOTE},
    )
    assert denied.status_code in {401, 404, 405}
    signed_in = client_for(app, session)
    listed = signed_in.get("/api/events?hours=24").json()["events"]
    assert listed[0]["note"] == LONG_FEED_NOTE


def test_pdf_logged_feeds_wrap_long_notes_on_daily_and_summary_reports():
    start = datetime(2026, 7, 2, 6, 0, tzinfo=UTC)
    care_events = [
        {
            "kind": "Feeding",
            "at": start.isoformat(),
            "method": "bottle",
            "amount_ml": 90,
            "note": LONG_FEED_NOTE,
        }
    ]
    report = build_dip_report(
        [],
        o2_warn=90,
        o2_critical=86,
        care_events=care_events,
        day_start=start.replace(hour=0),
        day_end=start.replace(hour=0) + timedelta(days=1),
    )
    daily = render_oxygen_dip_pdf(report, day_iso="2026-07-02", tz=UTC).decode(
        "latin-1", errors="ignore"
    )
    summary_report = build_dip_report(
        [],
        o2_warn=90,
        o2_critical=86,
        care_events=care_events,
        day_start=start.replace(hour=0),
        day_end=start.replace(hour=0) + timedelta(days=1),
        min_duration_seconds=45,
    )
    summary = render_oxygen_dip_pdf(summary_report, day_iso="2026-07-02", tz=UTC).decode(
        "latin-1", errors="ignore"
    )
    marker = "Thickener mixed evenly"
    for text in (daily, summary):
        assert "Logged feeds" in text
        assert "Note" in text
        assert marker in text
        assert LONG_FEED_NOTE[:24] in text
