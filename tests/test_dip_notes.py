"""Dip notes: timestamp matching, CRUD, share-mode protection, PDF text, and
annotation-prompt push trigger/dedupe/cooldown/deep links."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.auth_store import AuthStore
from app.dip_notes import (
    CARE_EVENT_DIP_NOTE_KIND,
    DIP_NOTE_COOLDOWN_DEFAULT_SECONDS,
    DIP_NOTE_MIN_DURATION_DEFAULT_SECONDS,
    DIP_NOTE_PUSH_EVENT,
    DIP_NOTE_PUSH_TITLE,
    NOTE_MATCH_TOLERANCE_SECONDS,
    dip_note_deep_link,
    dip_note_push_body,
    match_notes_to_windows,
    resolve_dip_note_push_settings,
)
from app.main import create_app
from app.models import OwletReading
from app.oxygen_dips import build_dip_report
from app.poller import Poller
from app.push import PushService
from app.push_store import PushStore
from app.store import ReadingStore
from tests.conftest import client_for, make_user
from tests.conftest import test_settings as make_settings
from tests.test_push import ENDPOINT, KEYS, NOW, SERIAL, FakeTransport

SHARE_TOKEN = "test-share-token-123456"
DIP_START = datetime(2026, 7, 2, 6, 0, 10, tzinfo=UTC)


def _window(start: datetime, seconds: int) -> tuple[datetime, datetime]:
    return start, start + timedelta(seconds=seconds)


def _note(at: datetime, text: str, note_id: int = 1) -> dict:
    return {
        "id": note_id,
        "at": at.isoformat(),
        "kind": CARE_EVENT_DIP_NOTE_KIND,
        "note": text,
    }


def test_notes_match_overlapping_then_nearest_dip_within_tolerance():
    first = _window(DIP_START, 20)
    second = _window(DIP_START + timedelta(minutes=8), 15)
    overlapping = _note(DIP_START + timedelta(seconds=8), "burping after feed")
    nearest = _note(second[1] + timedelta(seconds=40), "spit up", note_id=2)
    too_far = _note(DIP_START + timedelta(minutes=4), "unrelated", note_id=3)
    attached, unmatched = match_notes_to_windows(
        [overlapping, nearest, too_far], [first, second]
    )
    assert [note["note"] for note in attached[0]] == ["burping after feed"]
    assert [note["note"] for note in attached[1]] == ["spit up"]
    assert [note["note"] for note in unmatched] == ["unrelated"]
    assert NOTE_MATCH_TOLERANCE_SECONDS == 120


def test_deep_link_opens_the_dip_with_the_note_box_ready():
    focus = DIP_START + timedelta(seconds=12)
    link = dip_note_deep_link(focus_at=focus, lowest_oxygen=84.2)
    assert link.startswith("/?")
    assert "note=1" in link
    assert "span=45" in link
    assert "focus=" in link
    assert "Dip" in link


def test_push_body_is_an_annotation_prompt_not_an_alarm():
    body = dip_note_push_body(
        start_at=DIP_START,
        lowest_oxygen=84,
        duration_seconds=18,
        tz=ZoneInfo("Africa/Johannesburg"),
    )
    assert "Annotation prompt, not an alarm" in body
    assert "lowest 84%" in body
    assert "Single dip, 18 s" in body
    assert "Base Station remains the alarm" in body
    assert DIP_NOTE_PUSH_TITLE.startswith("Add a note")


def test_annotation_prompt_renders_johannesburg_clock_once():
    start_at = datetime(2026, 12, 30, 11, 16, 12, tzinfo=UTC)
    body = dip_note_push_body(
        start_at=start_at,
        lowest_oxygen=89,
        duration_seconds=10,
        tz=ZoneInfo("Africa/Johannesburg"),
    )
    assert "13:16:12" in body
    assert "11:16" not in body
    assert "13:16 (" not in body
    assert body.count("13:16:12") == 1


def test_push_settings_use_named_defaults_and_reject_out_of_range_values():
    defaults = resolve_dip_note_push_settings({})
    assert defaults["enabled"] is True
    assert defaults["min_duration_seconds"] == DIP_NOTE_MIN_DURATION_DEFAULT_SECONDS
    assert defaults["cooldown_seconds"] == DIP_NOTE_COOLDOWN_DEFAULT_SECONDS
    clamped = resolve_dip_note_push_settings(
        {
            "dip_note_push_enabled": False,
            "dip_note_min_duration_seconds": 1,
            "dip_note_cooldown_seconds": 9999,
        }
    )
    assert clamped["enabled"] is False
    assert clamped["min_duration_seconds"] == DIP_NOTE_MIN_DURATION_DEFAULT_SECONDS
    assert clamped["cooldown_seconds"] == DIP_NOTE_COOLDOWN_DEFAULT_SECONDS


@pytest.mark.asyncio
async def test_existing_care_event_databases_gain_additive_note_columns(tmp_path):
    path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(path) as db:
        db.execute(
            """
            CREATE TABLE care_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                account_id INTEGER NOT NULL,
                at TEXT NOT NULL,
                kind TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        db.execute(
            "INSERT INTO care_events (account_id, at, kind, note) VALUES (1, ?, 'Feeding', 'old')",
            (DIP_START.isoformat(),),
        )
    store = ReadingStore(path)
    await store.init()
    events = await store.get_care_events(hours=None, account_ids=[1])
    assert events[0]["note"] == "old"
    assert events[0]["dip_start_at"] is None
    created = await store.create_care_event(
        account_id=1,
        at=DIP_START,
        kind=CARE_EVENT_DIP_NOTE_KIND,
        note="burping after feed",
        dip_start_at=DIP_START,
        dip_end_at=DIP_START + timedelta(seconds=20),
    )
    assert created["note"] == "burping after feed"
    assert created["dip_start_at"] is not None


@pytest.fixture
async def notes_bundle(tmp_path):
    store = ReadingStore(tmp_path / "owlet.sqlite3")
    auth = AuthStore(store.db_path)
    await store.init()
    user, session = await make_user(auth, "parent@example.test")
    account = await store.create_account(email="sock@example.test", user_id=user["id"])
    app = create_app(
        store=store,
        settings=make_settings(owlet_share_token=SHARE_TOKEN),
        start_poller=False,
        auth_store=auth,
    )
    return {
        "app": app,
        "store": store,
        "auth": auth,
        "user": user,
        "session": session,
        "account": account,
        "client": client_for(app, session),
    }


@pytest.mark.asyncio
async def test_signed_in_note_crud_and_signed_out_is_unauthorized(notes_bundle):
    client = notes_bundle["client"]
    created = client.post(
        "/api/events",
        json={
            "kind": CARE_EVENT_DIP_NOTE_KIND,
            "note": "burping after feed",
            "at": DIP_START.isoformat(),
            "dip_start_at": DIP_START.isoformat(),
            "dip_end_at": (DIP_START + timedelta(seconds=20)).isoformat(),
        },
    )
    assert created.status_code == 200
    event = created.json()["event"]
    assert event["kind"] == CARE_EVENT_DIP_NOTE_KIND
    assert event["note"] == "burping after feed"
    empty = client.post("/api/events", json={"kind": CARE_EVENT_DIP_NOTE_KIND, "note": "  "})
    assert empty.status_code == 400
    patched = client.patch(f"/api/events/{event['id']}", json={"note": "spit up"})
    assert patched.status_code == 200
    assert patched.json()["event"]["note"] == "spit up"
    listed = client.get("/api/events?hours=8760").json()["events"]
    assert any(item["id"] == event["id"] and item["note"] == "spit up" for item in listed)
    deleted = client.delete(f"/api/events/{event['id']}")
    assert deleted.status_code == 200

    anonymous = TestClient(notes_bundle["app"])
    assert anonymous.post("/api/events", json={"kind": CARE_EVENT_DIP_NOTE_KIND, "note": "x"}).status_code == 401
    assert anonymous.patch("/api/events/1", json={"note": "x"}).status_code == 401
    assert anonymous.delete("/api/events/1").status_code == 401


@pytest.mark.asyncio
async def test_share_mode_can_read_notes_and_cannot_write_or_subscribe(notes_bundle):
    owner = notes_bundle["client"]
    created = owner.post(
        "/api/events",
        json={
            "kind": CARE_EVENT_DIP_NOTE_KIND,
            "note": "handling",
            "at": DIP_START.isoformat(),
        },
    ).json()["event"]
    shared = TestClient(notes_bundle["app"])
    listed = shared.get(f"/share/{SHARE_TOKEN}/api/events?hours=8760")
    assert listed.status_code == 200
    assert any(item["note"] == "handling" for item in listed.json()["events"])
    page = shared.get(f"/share/{SHARE_TOKEN}").text
    assert "window.OWLET_SHARE_MODE = true" in page
    assert "body.share-mode .dip-note-form" in page
    writes = (
        ("POST", f"/share/{SHARE_TOKEN}/api/events", {"kind": CARE_EVENT_DIP_NOTE_KIND, "note": "nope"}),
        ("PATCH", f"/share/{SHARE_TOKEN}/api/events/{created['id']}", {"note": "nope"}),
        ("DELETE", f"/share/{SHARE_TOKEN}/api/events/{created['id']}", None),
        ("POST", f"/share/{SHARE_TOKEN}/api/push/subscribe", {"endpoint": ENDPOINT, "keys": KEYS}),
        ("POST", f"/share/{SHARE_TOKEN}/api/push/preferences", {"endpoint": ENDPOINT, "dip_note": True}),
        ("PATCH", f"/share/{SHARE_TOKEN}/api/accounts/{notes_bundle['account']['id']}", {
            "dashboard_preferences": {"dip_note_push_enabled": False}
        }),
    )
    for method, path, payload in writes:
        response = shared.request(method, path, json=payload)
        assert response.status_code in {404, 405}, (method, path, response.status_code)
    remaining = owner.get("/api/events?hours=8760").json()["events"]
    assert any(item["id"] == created["id"] and item["note"] == "handling" for item in remaining)


@pytest.mark.asyncio
async def test_window_api_attaches_notes_to_the_nearest_dip(notes_bundle):
    store = notes_bundle["store"]
    account_id = notes_bundle["account"]["id"]
    start = datetime(2026, 7, 2, 1, 0, tzinfo=UTC)
    samples = [(0, 97), (5, 86), (10, 84), (15, 85), (20, 96), (25, 97)]
    for offset, oxygen in samples:
        stamp = start + timedelta(seconds=offset)
        await store.insert_reading(
            OwletReading(
                device_serial="SOCK1",
                recorded_at=stamp,
                heart_rate=130,
                oxygen_saturation=oxygen,
                movement=0,
                sleep_state="8",
            ),
            account_id=account_id,
        )
    notes_bundle["client"].post(
        "/api/events",
        json={
            "kind": CARE_EVENT_DIP_NOTE_KIND,
            "note": "burping after feed",
            "at": (start + timedelta(seconds=12)).isoformat(),
        },
    )
    notes_bundle["client"].post(
        "/api/events",
        json={
            "kind": CARE_EVENT_DIP_NOTE_KIND,
            "note": "away from any dip",
            "at": (start + timedelta(minutes=10)).isoformat(),
        },
    )
    around = (start + timedelta(seconds=12)).isoformat()
    payload = notes_bundle["client"].get(
        "/api/oxygen-dips/window", params={"around": around, "span": 45}
    ).json()
    assert payload["dips"]
    assert payload["dips"][0]["notes"][0]["note"] == "burping after feed"
    unmatched_notes = [note["note"] for note in payload["unmatched_notes"]]
    assert "away from any dip" in unmatched_notes
    shared = TestClient(notes_bundle["app"]).get(
        f"/share/{SHARE_TOKEN}/api/oxygen-dips/window",
        params={"around": around, "span": 45},
    ).json()
    assert shared["dips"][0]["notes"][0]["note"] == "burping after feed"


@pytest.mark.asyncio
async def test_pdf_includes_matched_and_unmatched_notes_without_changing_columns(notes_bundle):
    store = notes_bundle["store"]
    account_id = notes_bundle["account"]["id"]
    start = datetime(2026, 7, 2, 6, 0, tzinfo=UTC)
    samples = [(0, 97, 0), (5, 88, 2), (10, 84, 1), (15, 85, 3), (20, 94, 1)]
    for offset, oxygen, movement in samples:
        stamp = start + timedelta(seconds=offset)
        await store.insert_reading(
            OwletReading(
                device_serial="SOCK1",
                recorded_at=stamp,
                heart_rate=130,
                oxygen_saturation=oxygen,
                movement=movement,
                sleep_state="8",
            ),
            account_id=account_id,
        )
    long_note = "Burping after feed " + ("and settling " * 20)
    notes_bundle["client"].post(
        "/api/events",
        json={
            "kind": CARE_EVENT_DIP_NOTE_KIND,
            "note": long_note.strip(),
            "at": (start + timedelta(seconds=12)).isoformat(),
        },
    )
    notes_bundle["client"].post(
        "/api/events",
        json={
            "kind": CARE_EVENT_DIP_NOTE_KIND,
            "note": "spit up later",
            "at": (start + timedelta(hours=2)).isoformat(),
        },
    )
    response = notes_bundle["client"].get(
        "/api/reports/oxygen-dips.pdf",
        params={"date": "2026-07-02", "tz": "America/New_York"},
    )
    assert response.status_code == 200
    text = response.content.decode("latin-1", errors="ignore")
    assert "Note:" in text
    assert "Burping after feed" in text
    assert "Care note" in text
    assert "spit up later" in text
    summary = notes_bundle["client"].get(
        "/api/reports/oxygen-dips.pdf",
        params={
            "date": "2026-07-02",
            "tz": "Africa/Johannesburg",
            "min_duration_seconds": 45,
        },
    )
    assert summary.status_code == 200
    summary_text = summary.content.decode("latin-1", errors="ignore")
    assert "Care note" in summary_text or "Note:" in summary_text or "Burping after feed" in summary_text


def test_build_dip_report_keeps_unmatched_notes_on_the_day():
    start = datetime(2026, 7, 2, 6, 0, tzinfo=UTC)
    readings = [
        OwletReading(
            device_serial="SOCK1",
            recorded_at=start + timedelta(seconds=offset),
            heart_rate=130,
            oxygen_saturation=oxygen,
            movement=0,
        )
        for offset, oxygen in ((0, 97), (5, 86), (10, 84), (15, 96))
    ]
    report = build_dip_report(
        readings,
        care_events=[
            _note(start + timedelta(seconds=8), "feeding"),
            _note(start + timedelta(hours=3), "late note", note_id=2),
        ],
        tz=UTC,
        day_start=start,
        day_end=start + timedelta(days=1),
    )
    assert report["dip_notes"][0][0]["note"] == "feeding"
    assert report["unmatched_notes"][0]["note"] == "late note"


class _PushClock:
    def __init__(self, moment: datetime):
        self.moment = moment

    def __call__(self) -> float:
        return self.moment.timestamp()


@pytest.fixture
async def push_bundle(tmp_path):
    db = tmp_path / "owlet.sqlite3"
    store, auth_store, push_store = ReadingStore(db), AuthStore(db), PushStore(db)
    transport = FakeTransport()
    clock = _PushClock(NOW)
    service = PushService(
        push_store, transport=transport, public_key="test-public-key", clock=clock
    )
    app = create_app(
        store=store,
        settings=make_settings(owlet_share_token=SHARE_TOKEN),
        start_poller=False,
        auth_store=auth_store,
        push=service,
    )
    await store.init()
    await auth_store.init()
    user, session = await make_user(auth_store, "parent@example.test")
    account = await store.create_account(email="sock@example.test", user_id=user["id"])
    client = client_for(app, session)
    assert client.post("/api/push/subscribe", json={"endpoint": ENDPOINT, "keys": KEYS}).status_code == 200
    assert client.post(
        "/api/push/preferences", json={"endpoint": ENDPOINT, "dip_note": True}
    ).status_code == 200
    return {
        "app": app,
        "store": store,
        "account": account,
        "client": client,
        "push": service,
        "transport": transport,
        "clock": clock,
    }


async def _store_stretch(store, account_id, start: datetime, *, samples: int, oxygen: float = 84):
    last = None
    for index in range(samples):
        last = OwletReading(
            device_serial=SERIAL,
            recorded_at=start + timedelta(seconds=index * 5),
            heart_rate=128,
            oxygen_saturation=oxygen,
            movement=0,
            sleep_state="8",
        )
        await store.insert_reading(last, account_id=account_id)
    return last


async def _prompt(bundle, reading: OwletReading) -> None:
    async def unused():
        return reading

    poller = Poller(
        bundle["store"],
        unused,
        account_id=bundle["account"]["id"],
        event_sink=bundle["push"].enqueue,
    )
    bundle["clock"].moment = reading.recorded_at
    await poller._check_dip_annotation(reading)
    await bundle["push"].drain()
    return poller


@pytest.mark.asyncio
async def test_live_stretch_sends_one_annotation_prompt_with_deep_link(push_bundle):
    last = await _store_stretch(
        push_bundle["store"], push_bundle["account"]["id"], NOW, samples=3
    )
    await _prompt(push_bundle, last)
    sent = push_bundle["transport"].sent
    assert len(sent) == 1
    payload = sent[0][1]
    assert payload["title"] == DIP_NOTE_PUSH_TITLE
    assert "Annotation prompt, not an alarm" in payload["body"]
    assert "lowest 84%" in payload["body"]
    assert "note=1" in payload["url"]
    assert payload["url"].startswith("/?")
    assert payload["actions"][0]["title"] == "Add note"
    assert payload["tag"].startswith("owlet-dip-")


@pytest.mark.asyncio
async def test_live_annotation_prompt_uses_dashboard_timezone(push_bundle):
    await push_bundle["store"].update_account_preferences(
        push_bundle["account"]["id"],
        dashboard_preferences={"timezone": "Africa/Johannesburg"},
    )
    start = datetime(2026, 12, 30, 11, 16, 12, tzinfo=UTC)
    last = await _store_stretch(
        push_bundle["store"], push_bundle["account"]["id"], start, samples=3
    )
    await _prompt(push_bundle, last)
    body = push_bundle["transport"].sent[0][1]["body"]
    assert "13:16:12" in body
    assert "11:16" not in body
    assert "13:16 (" not in body


@pytest.mark.asyncio
async def test_short_stretch_and_disabled_toggle_do_not_prompt(push_bundle):
    last = await _store_stretch(
        push_bundle["store"], push_bundle["account"]["id"], NOW, samples=1
    )
    await _prompt(push_bundle, last)
    assert push_bundle["transport"].sent == []

    await push_bundle["store"].update_account_preferences(
        push_bundle["account"]["id"],
        dashboard_preferences={"dip_note_push_enabled": False},
    )
    last = await _store_stretch(
        push_bundle["store"],
        push_bundle["account"]["id"],
        NOW + timedelta(minutes=2),
        samples=4,
    )
    await _prompt(push_bundle, last)
    assert push_bundle["transport"].sent == []


@pytest.mark.asyncio
async def test_same_stretch_updates_one_notification_and_cooldown_groups_new_ones(push_bundle):
    store = push_bundle["store"]
    account_id = push_bundle["account"]["id"]
    first = await _store_stretch(store, account_id, NOW, samples=3)
    poller = await _prompt(push_bundle, first)
    assert len(push_bundle["transport"].sent) == 1
    tag = push_bundle["transport"].sent[0][1]["tag"]

    grown = await _store_stretch(
        store, account_id, NOW, samples=7
    )
    push_bundle["clock"].moment = grown.recorded_at
    await poller._check_dip_annotation(grown)
    await push_bundle["push"].drain()
    assert len(push_bundle["transport"].sent) == 2
    assert push_bundle["transport"].sent[1][1]["tag"] == tag

    recovered = OwletReading(
        device_serial=SERIAL,
        recorded_at=NOW + timedelta(seconds=40),
        heart_rate=128,
        oxygen_saturation=97,
        movement=0,
        sleep_state="8",
    )
    await store.insert_reading(recovered, account_id=account_id)

    soon = await _store_stretch(
        store, account_id, NOW + timedelta(seconds=50), samples=3
    )
    push_bundle["clock"].moment = soon.recorded_at
    await poller._check_dip_annotation(soon)
    await push_bundle["push"].drain()
    assert len(push_bundle["transport"].sent) == 2

    later_start = NOW + timedelta(seconds=50 + DIP_NOTE_COOLDOWN_DEFAULT_SECONDS + 5)
    later = await _store_stretch(store, account_id, later_start, samples=3)
    push_bundle["clock"].moment = later.recorded_at
    await poller._check_dip_annotation(later)
    await push_bundle["push"].drain()
    assert len(push_bundle["transport"].sent) == 3
    assert push_bundle["transport"].sent[2][1]["tag"] != tag


@pytest.mark.asyncio
async def test_device_must_opt_in_to_annotation_prompts(push_bundle):
    push_bundle["client"].post(
        "/api/push/preferences", json={"endpoint": ENDPOINT, "dip_note": False}
    )
    last = await _store_stretch(
        push_bundle["store"], push_bundle["account"]["id"], NOW, samples=3
    )
    await _prompt(push_bundle, last)
    assert push_bundle["transport"].sent == []
    assert DIP_NOTE_PUSH_EVENT == "dip_annotation"
