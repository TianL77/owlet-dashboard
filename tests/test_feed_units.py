"""Millilitre feed volumes, combined nursing + bottle top-up, and display."""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime, timedelta

import pytest

from app.auth_store import AuthStore
from app.feed_units import (
    FEED_VOLUME_DEFAULT_ML,
    FEED_VOLUME_MAX_ML,
    FEED_VOLUME_MIN_ML,
    FEED_VOLUME_STEP_ML,
    ML_PER_US_FL_OZ,
    clamp_feed_volume_ml,
    format_feed_event_summary,
    ounces_to_ml,
    parse_feed_amount_ml,
    stored_amount_to_ml,
)
from app.main import create_app
from app.oxygen_dip_report import render_oxygen_dip_pdf
from app.oxygen_dips import SUMMARY_MIN_DURATION_SECONDS, build_dip_report


def _pdf_plain_text(pdf: bytes) -> str:
    import subprocess
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as temp:
        path = Path(temp) / "report.pdf"
        path.write_bytes(pdf)
        extracted = subprocess.check_output(["pdftotext", "-layout", str(path), "-"], text=True)
    return " ".join(extracted.split())
from app.store import ReadingStore
from tests.conftest import client_for, make_user
from tests.conftest import test_settings as make_settings


def test_ounce_conversion_rounds_to_whole_millilitres():
    assert ML_PER_US_FL_OZ == 29.5735
    assert ounces_to_ml(1) == 30
    assert ounces_to_ml(4) == 118
    assert stored_amount_to_ml(4, "oz") == 118
    assert stored_amount_to_ml(50, "ml") == 50
    assert stored_amount_to_ml(50, None) == 50


def test_form_volume_bounds_are_whole_millilitres():
    assert FEED_VOLUME_MIN_ML == 10
    assert FEED_VOLUME_MAX_ML == 240
    assert FEED_VOLUME_STEP_ML == 5
    assert FEED_VOLUME_DEFAULT_ML == 90
    assert clamp_feed_volume_ml(90) == 90
    assert clamp_feed_volume_ml(92) == 90
    assert clamp_feed_volume_ml(4) is None
    assert clamp_feed_volume_ml(250) is None


def test_payload_accepts_ml_and_legacy_ounces():
    assert parse_feed_amount_ml({"amount_ml": 50}) == 50
    assert parse_feed_amount_ml({"amount_oz": 2}) == 59
    assert parse_feed_amount_ml({"amount_ml": 9000}) is None


def test_combined_nursing_top_up_summary_includes_ml_and_thickener():
    text = format_feed_event_summary(
        {
            "method": "nursing",
            "duration_min": 12,
            "amount_ml": 50,
            "thickener_ml": 5,
            "thickener_name": "Nutilis",
            "note": "",
        }
    )
    assert "nursing 12 min" in text
    assert "bottle top-up 50 ml" in text
    assert "5 ml Nutilis" in text
    bottle = format_feed_event_summary({"method": "bottle", "amount_ml": 90})
    assert bottle == "bottle · 90 ml"
    nursing = format_feed_event_summary({"method": "nursing", "duration_min": 15})
    assert nursing == "nursing 15 min"


@pytest.mark.asyncio
async def test_legacy_ounce_rows_convert_on_read_without_rewriting(tmp_path):
    db_path = tmp_path / "owlet.sqlite3"
    store = ReadingStore(db_path)
    await store.init()
    account = await store.create_account(email="sock@example.test")
    created = await store.create_care_event(
        account_id=account["id"],
        at=datetime(2026, 12, 29, 10, 0, tzinfo=UTC),
        kind="Feeding",
        method="bottle",
        amount_ml=90,
    )
    with sqlite3.connect(db_path) as db:
        db.execute(
            "UPDATE care_events SET amount_ml = 4, amount_unit = 'oz' WHERE id = ?",
            (created["id"],),
        )
        db.commit()
        before = db.execute(
            "SELECT amount_ml, amount_unit FROM care_events WHERE id = ?",
            (created["id"],),
        ).fetchone()
    loaded = await store.get_care_event(created["id"])
    assert loaded is not None
    assert loaded["amount_ml"] == 118
    with sqlite3.connect(db_path) as db:
        after = db.execute(
            "SELECT amount_ml, amount_unit FROM care_events WHERE id = ?",
            (created["id"],),
        ).fetchone()
    assert before == after == (4.0, "oz")


@pytest.mark.asyncio
async def test_combined_feed_saves_top_up_ml_and_thickener(tmp_path):
    store = ReadingStore(tmp_path / "owlet.sqlite3")
    await store.init()
    auth_store = AuthStore(store.db_path)
    user, session = await make_user(auth_store, "parent@example.test")
    await store.create_account(email="sock@example.test", user_id=user["id"])
    app = create_app(store=store, settings=make_settings(), start_poller=False, auth_store=auth_store)
    with client_for(app, session) as client:
        event = client.post(
            "/api/events",
            json={
                "kind": "Feeding",
                "method": "nursing",
                "duration_min": 12,
                "amount_ml": 50,
                "thickener_ml": 5,
                "thickener_name": "Nutilis",
                "note": "top-up afterwards",
            },
        ).json()["event"]
        html = client.get("/").text
        night = client.get("/night").text
        settings_html = client.get("/").text
    assert event["method"] == "nursing"
    assert event["duration_min"] == 12
    assert event["amount_ml"] == 50
    assert event["thickener_ml"] == 5
    assert event["thickener_name"] == "Nutilis"
    assert "Amount (ml)" in html
    assert "Bottle top-up (ml)" in html
    assert 'id="feedStart"' in html
    assert 'id="feedEnd"' in html
    assert "feedStartNow" in html
    assert "Enter duration instead of an end time" in html
    assert "owletFeedOz" not in html or "owletFeedMl" in html
    assert " ml" in html
    assert "Feed tracking" in settings_html
    assert "millilitres (ml)" in settings_html
    assert "Feeds" in night
    assert "½ oz" not in html
    assert "Amount (oz)" not in html
    assert "4 oz" not in html


@pytest.mark.asyncio
async def test_today_feed_form_uses_ml_and_share_stays_read_only(tmp_path):
    store = ReadingStore(tmp_path / "owlet.sqlite3")
    await store.init()
    auth_store = AuthStore(store.db_path)
    user, session = await make_user(auth_store, "parent@example.test")
    account = await store.create_account(email="sock@example.test", user_id=user["id"])
    await store.create_care_event(
        account_id=account["id"],
        at=datetime.now(UTC) - timedelta(minutes=20),
        kind="Feeding",
        method="nursing",
        duration_min=10,
        amount_ml=50,
        thickener_ml=5,
        thickener_name="Nutilis",
    )
    app = create_app(
        store=store,
        settings=make_settings(owlet_share_token="test-share-token-123456"),
        start_poller=False,
        auth_store=auth_store,
    )
    signed_in = client_for(app, session).get("/").text
    shared = client_for(app).get("/share/test-share-token-123456").text
    assert "Amount (ml)" in signed_in
    assert "½ oz" not in signed_in
    assert "4 oz" not in signed_in
    assert "window.OWLET_SHARE_MODE = true" in shared
    assert client_for(app).post(
        "/share/test-share-token-123456/api/events",
        json={"kind": "Feeding", "method": "bottle", "amount_ml": 50},
    ).status_code in {401, 404, 405}


@pytest.mark.asyncio
async def test_daily_and_summary_pdfs_list_feed_volumes_in_ml(tmp_path):
    store = ReadingStore(tmp_path / "owlet.sqlite3")
    await store.init()
    account = await store.create_account(email="sock@example.test")
    start = datetime(2026, 7, 2, 6, 0, tzinfo=UTC)
    await store.create_care_event(
        account_id=account["id"],
        at=start,
        kind="Feeding",
        method="nursing",
        duration_min=12,
        amount_ml=50,
        thickener_ml=5,
        thickener_name="Nutilis",
    )
    care_events = await store.get_care_events(hours=None, account_ids=[account["id"]])
    report = build_dip_report(
        [],
        o2_warn=90,
        o2_critical=86,
        care_events=care_events,
        day_start=start.replace(hour=0),
        day_end=start.replace(hour=0) + timedelta(days=1),
    )
    daily_pdf = render_oxygen_dip_pdf(report, day_iso="2026-07-02", tz=UTC)
    daily = daily_pdf.decode("latin-1", errors="ignore")
    summary_report = build_dip_report(
        [],
        o2_warn=90,
        o2_critical=86,
        care_events=care_events,
        day_start=start.replace(hour=0),
        day_end=start.replace(hour=0) + timedelta(days=1),
        min_duration_seconds=SUMMARY_MIN_DURATION_SECONDS,
    )
    summary_pdf = render_oxygen_dip_pdf(summary_report, day_iso="2026-07-02", tz=UTC)
    summary = summary_pdf.decode("latin-1", errors="ignore")
    for pdf, text in ((daily_pdf, daily), (summary_pdf, summary)):
        extracted = _pdf_plain_text(pdf)
        assert "Logged feeds" in text
        assert "Amount \\(ml\\)" in text or "Amount (ml)" in text
        assert "50 ml" in text
        assert "Feed 06:00-06:12 (12 min)" in extracted
        assert "Around each feed" in extracted
        assert "During feed" in extracted
        assert "Nutilis" in text
        assert " oz" not in text
        # Existing dip-table headers stay in place.
        assert "Dur s" in text or "No dips" in text
