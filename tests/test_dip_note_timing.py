"""Dip notes must anchor to the raw stretch, not a 5-minute rollup bucket."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.auth_store import AuthStore
from app.dip_notes import CARE_EVENT_DIP_NOTE_KIND, match_notes_to_windows
from app.main import create_app
from app.models import OwletReading
from app.oxygen_dips import find_raw_oxygen_dips
from app.store import ReadingStore
from tests.conftest import client_for, make_user
from tests.conftest import test_settings as make_settings

BUCKET_START = datetime(2026, 12, 29, 13, 0, tzinfo=UTC)
DIP_START = datetime(2026, 12, 29, 13, 3, 10, tzinfo=UTC)


async def _insert_dip(store, account_id: int) -> None:
    samples = [
        (DIP_START - timedelta(seconds=10), 97.0),
        (DIP_START, 88.0),
        (DIP_START + timedelta(seconds=10), 84.0),
        (DIP_START + timedelta(seconds=20), 86.0),
        (DIP_START + timedelta(seconds=30), 94.0),
    ]
    for stamp, oxygen in samples:
        await store.insert_reading(
            OwletReading(
                device_serial="SOCK1",
                recorded_at=stamp,
                heart_rate=130,
                oxygen_saturation=oxygen,
                movement=2,
                sleep_state="8",
            ),
            account_id=account_id,
        )


def test_bucket_snapped_note_misses_the_real_stretch_within_two_minutes():
    real_window = (DIP_START, DIP_START + timedelta(seconds=30))
    snapped = {
        "id": 1,
        "at": BUCKET_START.isoformat(),
        "kind": CARE_EVENT_DIP_NOTE_KIND,
        "note": "Burping after feed",
    }
    attached, unmatched = match_notes_to_windows([snapped], [real_window])
    assert attached == [[]]
    assert unmatched[0]["note"] == "Burping after feed"
    anchored = dict(snapped, at=DIP_START.isoformat())
    attached, unmatched = match_notes_to_windows([anchored], [real_window])
    assert [note["note"] for note in attached[0]] == ["Burping after feed"]
    assert unmatched == []


@pytest.mark.asyncio
async def test_raw_dip_window_reports_second_level_start_not_bucket(tmp_path):
    store = ReadingStore(tmp_path / "owlet.sqlite3")
    await store.init()
    auth_store = AuthStore(store.db_path)
    user, session = await make_user(auth_store, "parent@example.test")
    account = await store.create_account(email="sock@example.test", user_id=user["id"])
    await _insert_dip(store, account["id"])
    app = create_app(store=store, settings=make_settings(), start_poller=False, auth_store=auth_store)
    with client_for(app, session) as client:
        payload = client.get(
            "/api/oxygen-dips/window",
            params={"around": DIP_START.isoformat(), "span": 15},
        ).json()
        html = client.get("/").text
        night = client.get("/night").text
    dips = payload["dips"]
    assert dips
    start_at = datetime.fromisoformat(dips[0]["start_at"])
    assert start_at == DIP_START
    assert start_at != BUCKET_START
    assert "resolveAnchor" in html
    assert "data-note-time" in html
    assert "resolveAnchor" in night
    readings = await store.get_readings(hours=None, account_ids=[account["id"]])
    raw = find_raw_oxygen_dips(readings, o2_warn=90)
    assert raw[0].start_at == DIP_START


@pytest.mark.asyncio
async def test_existing_note_times_stay_until_the_editor_patches_them(tmp_path):
    store = ReadingStore(tmp_path / "owlet.sqlite3")
    await store.init()
    auth_store = AuthStore(store.db_path)
    user, session = await make_user(auth_store, "parent@example.test")
    account = await store.create_account(email="sock@example.test", user_id=user["id"])
    created = await store.create_care_event(
        account_id=account["id"],
        at=BUCKET_START,
        kind=CARE_EVENT_DIP_NOTE_KIND,
        note="Burping after feed",
        dip_start_at=BUCKET_START,
        dip_end_at=BUCKET_START + timedelta(minutes=20),
    )
    app = create_app(store=store, settings=make_settings(), start_poller=False, auth_store=auth_store)
    with client_for(app, session) as client:
        listed = client.get("/api/events?hours=8760").json()["events"]
        unchanged = next(item for item in listed if item["id"] == created["id"])
        patched = client.patch(
            f"/api/events/{created['id']}",
            json={
                "note": "Burping after feed",
                "at": DIP_START.isoformat(),
                "dip_start_at": DIP_START.isoformat(),
                "dip_end_at": (DIP_START + timedelta(seconds=30)).isoformat(),
            },
        )
    assert unchanged["at"].startswith("2026-12-29T13:00:00")
    assert patched.status_code == 200
    event = patched.json()["event"]
    assert event["at"].startswith("2026-12-29T13:03:10")
    assert event["dip_start_at"].startswith("2026-12-29T13:03:10")
    stored = await store.get_care_event(created["id"])
    assert stored is not None
    assert stored["at"].startswith("2026-12-29T13:03:10")
