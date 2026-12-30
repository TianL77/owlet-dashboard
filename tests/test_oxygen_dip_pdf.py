from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import pytest
from fastapi.testclient import TestClient

from app.auth_store import AuthStore
from app.main import create_app
from app.models import HISTORY_SOURCE, OwletReading, normalize_reading
from app.owlet_history import HistoryMinute
from app.oxygen_dip_labels import DAILY_GRAPHS_PER_PAGE
from app.oxygen_dip_report import (
    PDF_BACKFILL_NOTICE,
    PDF_INTERVAL_VALUES_CAPTION,
    PDF_ZERO_DIP_MESSAGE,
    PDF_ZERO_SUMMARY_DIP_MESSAGE,
    choose_overlay_label_indexes,
    render_oxygen_dip_pdf,
    thin_overlay_label_indexes,
)
from app.oxygen_dips import SUMMARY_MIN_DURATION_SECONDS, build_dip_report, find_raw_oxygen_dips
from app.store import ReadingStore
from tests.conftest import make_user
from tests.conftest import test_settings as make_settings

PDF_URL = "/api/reports/oxygen-dips.pdf"
GRAPH_CAPTION_MARKER = "min window"
GRAPH_STATS_MARKER = "peak movement"
GRAPH_LEGEND_MARKER = "Heart rate"


def _pdf_page_texts(pdf: bytes) -> list[str]:
    decoded = pdf.decode("latin-1", errors="ignore")
    pages: list[str] = []
    for chunk in decoded.split("/Type /Page")[1:]:
        if chunk.lstrip().startswith("s"):
            continue
        pages.append(chunk)
    return pages


def _reading(
    start: datetime,
    offset_seconds: int,
    *,
    oxygen: float,
    heart_rate: float = 140,
    movement: float = 2,
    sleep_state: str = "8",
) -> OwletReading:
    return OwletReading(
        device_serial="SOCK1",
        recorded_at=start + timedelta(seconds=offset_seconds),
        heart_rate=heart_rate,
        oxygen_saturation=oxygen,
        movement=movement,
        sleep_state=sleep_state,
    )


async def _insert_series(store, account_id, start: datetime, samples: list[tuple[int, float, float]], **extra):
    for offset, oxygen, movement in samples:
        stamp = start + timedelta(seconds=offset)
        raw = {"heart_rate": 130, "oxygen_saturation": oxygen, "movement": movement,
               "sleep_state": 8, "last_updated": stamp.isoformat(), "battery": 80}
        raw.update(extra)
        await store.insert_reading(normalize_reading(raw, "SOCK1"), account_id=account_id)


@pytest.fixture
async def bundle(tmp_path):
    store = ReadingStore(tmp_path / "owlet.sqlite3")
    auth = AuthStore(store.db_path)
    await store.init()
    user, session = await make_user(auth, "parent@example.test")
    account = await store.create_account(email="sock@example.test", user_id=user["id"])
    await store.update_account_preferences(
        account["id"], dashboard_preferences={"timezone": "America/New_York"}
    )
    app = create_app(store=store, settings=make_settings(), start_poller=False, auth_store=auth)
    client = TestClient(app)
    client.cookies.set("owlet_session", session)
    return {"app": app, "store": store, "auth": auth, "client": client, "account": account}


@pytest.mark.asyncio
async def test_pdf_requires_a_session(bundle):
    anonymous = TestClient(bundle["app"])
    assert anonymous.get(PDF_URL, follow_redirects=False).status_code == 401


@pytest.mark.asyncio
async def test_pdf_defaults_to_previous_local_day_and_starts_with_pdf_magic(bundle):
    tz = ZoneInfo("America/New_York")
    yesterday = datetime.now(tz).date() - timedelta(days=1)
    start = datetime(yesterday.year, yesterday.month, yesterday.day, 2, 0, tzinfo=tz).astimezone(UTC)
    await _insert_series(
        bundle["store"],
        bundle["account"]["id"],
        start,
        [(0, 97, 0), (5, 88, 2), (10, 86, 12), (15, 94, 1), (20, 96, 0)],
    )
    response = bundle["client"].get(PDF_URL, params={"tz": "America/New_York"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/pdf")
    assert response.content.startswith(b"%PDF-")
    assert f"owlet-o2-dips-{yesterday.isoformat()}.pdf" in response.headers["content-disposition"]
    text = response.content.decode("latin-1", errors="ignore")
    assert "Individual raw dips" in text
    assert "Episode summary" not in text
    assert "Feed-cycle breakdown" in text
    assert "Sleep-state breakdown" in text
    assert text.index("Sleep-state breakdown") < text.index("Credible events")
    assert "86.0%" in text or "86%" in text


@pytest.mark.asyncio
async def test_pdf_explicit_date_and_zero_dip_day(bundle):
    response = bundle["client"].get(PDF_URL, params={"date": "2026-07-01", "tz": "America/New_York"})
    assert response.status_code == 200
    assert response.content.startswith(b"%PDF-")
    assert "owlet-o2-dips-2026-07-01.pdf" in response.headers["content-disposition"]
    text = response.content.decode("latin-1", errors="ignore")
    assert PDF_ZERO_DIP_MESSAGE in text
    assert "Episode summary" not in text
    assert "feed-cycle table is omitted" in text
    bad = bundle["client"].get(PDF_URL, params={"date": "07-01-2026", "tz": "America/New_York"})
    assert bad.status_code == 400


@pytest.mark.asyncio
async def test_pdf_notes_backfilled_history(bundle):
    store = bundle["store"]
    account_id = bundle["account"]["id"]
    start = datetime(2026, 7, 1, 6, 0, tzinfo=UTC)
    await store.upsert_history_minutes(
        account_id,
        "SOCK1",
        [
            HistoryMinute(start, 140, 88.0, 1.0, "8", {"source": HISTORY_SOURCE}),
            HistoryMinute(start + timedelta(minutes=1), 138, 87.0, 1.0, "8", {"source": HISTORY_SOURCE}),
            HistoryMinute(start + timedelta(minutes=2), 130, 95.0, 0.0, "8", {"source": HISTORY_SOURCE}),
        ],
    )
    # 06:00 UTC is 02:00 America/New_York on 2026-07-01.
    response = bundle["client"].get(PDF_URL, params={"date": "2026-07-01", "tz": "America/New_York"})
    assert response.status_code == 200
    text = response.content.decode("latin-1", errors="ignore")
    assert PDF_BACKFILL_NOTICE[:40] in text
    assert "Imported Owlet history" in text


@pytest.mark.asyncio
async def test_window_endpoint_returns_individual_raw_dips(bundle):
    start = datetime(2026, 7, 2, 1, 0, tzinfo=UTC)
    await _insert_series(
        bundle["store"],
        bundle["account"]["id"],
        start,
        [(0, 97, 0), (5, 89, 0), (10, 87, 0), (15, 94, 0), (40, 88, 11), (45, 93, 0)],
    )
    around = (start + timedelta(seconds=20)).isoformat()
    payload = bundle["client"].get(
        "/api/oxygen-dips/window", params={"around": around, "span": 15}
    ).json()
    assert payload["o2_warn"] == 90
    assert len(payload["dips"]) == 2
    assert payload["dips"][0]["duration_seconds"] == 10
    assert payload["dips"][0]["gap_before_next_seconds"] == 25
    assert payload["movement_artifact_threshold"] == 15
    assert payload["dips"][0]["sleep_state_summary"]
    assert payload["dips"][0]["samples"]
    assert all("sleep_state" in sample for sample in payload["dips"][0]["samples"])
    window = bundle["client"].get(
        "/api/readings/window", params={"around": around, "span": 15}
    ).json()
    assert any(row.get("movement") == 0 for row in window)


@pytest.mark.asyncio
async def test_pdf_today_token_and_explicit_today_are_capped_at_extraction(bundle):
    tz = ZoneInfo("America/New_York")
    now = datetime.now(tz)
    today = now.date()
    past = (now - timedelta(minutes=20)).astimezone(UTC)
    future = (now + timedelta(minutes=25)).astimezone(UTC)
    await _insert_series(
        bundle["store"],
        bundle["account"]["id"],
        past,
        [
            (0, 97, 0),
            (5, 88, 0),
            (10, 87, 0),
            (15, 86, 0),
            (20, 87, 0),
            (25, 88, 0),
            (30, 89, 0),
            (35, 94, 0),
        ],
    )
    await _insert_series(
        bundle["store"],
        bundle["account"]["id"],
        future,
        [(0, 97, 1), (5, 84, 2), (10, 83, 2), (15, 95, 1)],
    )
    for params in (
        {"date": "today", "tz": "America/New_York"},
        {"date": today.isoformat(), "tz": "America/New_York"},
    ):
        response = bundle["client"].get(PDF_URL, params=params)
        assert response.status_code == 200
        assert response.content.startswith(b"%PDF-")
        disposition = response.headers["content-disposition"]
        assert f"owlet-o2-dips-{today.isoformat()}-" in disposition
        text = response.content.decode("latin-1", errors="ignore")
        assert today.isoformat() in text
        assert "00:00:00" in text
        assert "extracted at" in text
        assert "86.0%" in text or "86%" in text
        assert "84.0%" not in text and "83.0%" not in text
        assert "Dip graphs" in text
        assert "lowest O2" in text


@pytest.mark.asyncio
async def test_pdf_per_dip_overlay_includes_zero_movement_and_window_bounds(bundle):
    tz = ZoneInfo("America/New_York")
    start = datetime(2026, 7, 2, 6, 0, tzinfo=UTC)
    rows = []
    samples = [
        (0, 97.0, 0.0, 128.0),
        (5, 88.0, 0.0, 140.0),
        (10, 84.0, 0.0, 146.0),
        (15, 94.0, 0.0, 130.0),
        (20, 96.0, 0.0, 128.0),
    ]
    for offset, oxygen, movement, heart_rate in samples:
        stamp = start + timedelta(seconds=offset)
        rows.append(
            OwletReading(
                device_serial="SOCK1",
                recorded_at=stamp,
                heart_rate=heart_rate,
                oxygen_saturation=oxygen,
                movement=movement,
                movement_bucket=movement,
                sleep_state="8",
            )
        )
    dip = find_raw_oxygen_dips(rows, o2_warn=90)[0]
    report = build_dip_report(rows, o2_warn=90, o2_critical=86)
    pdf = render_oxygen_dip_pdf(report, day_iso="2026-07-02", tz=tz)
    assert pdf.startswith(b"%PDF-")
    text = pdf.decode("latin-1", errors="ignore")
    assert "Dip graphs" in text
    assert "lowest O2" in text
    assert "01:59:55" in text or "02:00:00" in text
    assert "peak movement 0" in text
    assert dip.peak_movement == 0
    # Episode graphs use a fixed 2-minute window with round clock labels.
    assert "2-min window" in text
    assert "02:00:00" in text
    assert ":05" in text
    assert PDF_INTERVAL_VALUES_CAPTION not in text
    assert "84.0" in text
    assert "146" in text
    assert "Sleep state" in text
    assert "Light sleep" in text
    assert "Episode summary" not in text
    assert "Appendix: All raw dips" not in text
    assert "Dip graphs" in text


def test_overlay_label_indexes_cover_short_and_long_dips_including_nadir():
    short = choose_overlay_label_indexes(6, nadir_index=2)
    assert short == [0, 1, 2, 3, 4, 5]

    long = choose_overlay_label_indexes(48, nadir_index=17)
    assert 4 <= len(long) <= 7
    assert long[0] == 0
    assert long[-1] == 47
    assert 17 in long
    assert long == sorted(set(long))

    times = [float(index * 5) for index in range(8)]
    thinned = thin_overlay_label_indexes(
        choose_overlay_label_indexes(8, nadir_index=2),
        times,
        t0=0.0,
        t1=35.0,
        width_mm=154.0,
        nadir_index=2,
    )
    assert thinned[0] == 0
    assert thinned[-1] == 7
    assert 2 in thinned
    assert 4 <= len(thinned) <= 7


@pytest.mark.asyncio
async def test_pdf_johannesburg_timezone_keeps_sast_midnight_and_clocks(bundle):
    # 22:30 UTC on 1 July is 00:30 SAST on 2 July.
    start = datetime(2026, 7, 1, 22, 30, tzinfo=UTC)
    await _insert_series(
        bundle["store"],
        bundle["account"]["id"],
        start,
        [(0, 97, 0), (5, 88, 1), (10, 86, 2), (15, 94, 0)],
    )
    response = bundle["client"].get(
        PDF_URL, params={"date": "2026-07-02", "tz": "Africa/Johannesburg"}
    )
    assert response.status_code == 200
    assert "owlet-o2-dips-2026-07-02.pdf" in response.headers["content-disposition"]
    text = response.content.decode("latin-1", errors="ignore")
    assert "Africa/Johannesburg" in text
    assert "UTC+02:00" in text
    assert "00:30:05" in text or "00:30:00" in text
    previous = bundle["client"].get(
        PDF_URL, params={"date": "2026-07-01", "tz": "Africa/Johannesburg"}
    )
    previous_text = previous.content.decode("latin-1", errors="ignore")
    assert PDF_ZERO_DIP_MESSAGE in previous_text


@pytest.mark.asyncio
async def test_summary_pdf_keeps_only_clean_dips_of_at_least_45_seconds(bundle):
    start = datetime(2026, 7, 2, 6, 0, tzinfo=UTC)
    short = [(0, 97, 0), (5, 88, 1), (10, 87, 1), (15, 94, 0)]
    long = [(offset, 86, 1) for offset in range(40, 90, 5)] + [(90, 95, 0)]
    await _insert_series(bundle["store"], bundle["account"]["id"], start, short + long)
    full = bundle["client"].get(
        PDF_URL, params={"date": "2026-07-02", "tz": "America/New_York"}
    )
    summary = bundle["client"].get(
        PDF_URL,
        params={
            "date": "2026-07-02",
            "tz": "America/New_York",
            "min_duration_seconds": SUMMARY_MIN_DURATION_SECONDS,
        },
    )
    assert full.status_code == 200
    assert summary.status_code == 200
    assert "owlet-oxygen-dips-summary-45s-2026-07-02.pdf" in summary.headers["content-disposition"]
    full_text = full.content.decode("latin-1", errors="ignore")
    summary_text = summary.content.decode("latin-1", errors="ignore")
    assert "Individual raw dips: 2" in full_text
    # fpdf escapes parentheses in PDF string literals.
    assert "Oxygen Dip Summary Report" in summary_text
    assert "45s" in summary_text
    assert "time below the warning level is at least 45s" in summary_text
    assert "Raw dips: 2" in summary_text
    assert "Long low-O2 stretches" in summary_text
    assert "45 s+" in summary_text
    empty = bundle["client"].get(
        PDF_URL,
        params={
            "date": "2026-07-03",
            "tz": "America/New_York",
            "min_duration_seconds": SUMMARY_MIN_DURATION_SECONDS,
        },
    )
    empty_text = empty.content.decode("latin-1", errors="ignore")
    assert PDF_ZERO_SUMMARY_DIP_MESSAGE in empty_text


@pytest.mark.asyncio
async def test_pdf_uses_logged_feeds_and_labels_event_trace_axes(bundle):
    start = datetime(2026, 7, 2, 6, 0, tzinfo=UTC)
    await _insert_series(
        bundle["store"],
        bundle["account"]["id"],
        start,
        [(0, 97, 0), (5, 88, 2), (10, 84, 18), (15, 85, 3), (20, 94, 1)],
    )
    created = bundle["client"].post(
        "/api/events",
        json={
            "kind": "Feeding",
            "at": start.isoformat(),
            "method": "bottle",
            "amount_ml": 80,
            "note": "milk thickener",
        },
    )
    assert created.status_code == 200
    response = bundle["client"].get(
        PDF_URL, params={"date": "2026-07-02", "tz": "America/New_York"}
    )
    assert response.status_code == 200
    text = response.content.decode("latin-1", errors="ignore")
    assert "Logged feeds from the care log" in text
    assert "estimated 3-hour anchors" not in text
    assert "Feed-cycle breakdown" in text
    assert "Logged feeds" in text
    assert "80 ml" in text
    assert " oz" not in text
    # Compact event traces carry start/end clocks and oxygen axis labels.
    assert "01:59:00" in text or "02:00:00" in text
    assert "Dip graphs" in text
    assert "%" in text


@pytest.mark.asyncio
async def test_summary_pdf_keeps_continuous_stretch_across_brief_motion(bundle):
    start = datetime(2026, 7, 2, 6, 0, tzinfo=UTC)
    samples = [(0, 97, 1)]
    offset = 5
    for index in range(12):
        samples.append((offset, 85 if index == 6 else 88, 22 if index in {3, 4} else 2))
        offset += 5
    samples.append((offset, 95, 1))
    await _insert_series(bundle["store"], bundle["account"]["id"], start, samples)
    summary = bundle["client"].get(
        PDF_URL,
        params={
            "date": "2026-07-02",
            "tz": "America/New_York",
            "min_duration_seconds": SUMMARY_MIN_DURATION_SECONDS,
        },
    )
    text = summary.content.decode("latin-1", errors="ignore")
    assert "Long low-O2 stretches" in text
    assert "45 s+" in text
    assert "No dips >= 45s" not in text


@pytest.mark.asyncio
async def test_summary_pdf_excludes_imported_averages_from_duration_filter(bundle):
    store = bundle["store"]
    account_id = bundle["account"]["id"]
    start = datetime(2026, 7, 2, 6, 0, tzinfo=UTC)
    await store.upsert_history_minutes(
        account_id,
        "SOCK1",
        [
            HistoryMinute(start, 140, 88.0, 1.0, "8", {"source": HISTORY_SOURCE}),
            HistoryMinute(start + timedelta(minutes=1), 138, 87.0, 1.0, "8", {"source": HISTORY_SOURCE}),
            HistoryMinute(start + timedelta(minutes=2), 130, 95.0, 0.0, "8", {"source": HISTORY_SOURCE}),
        ],
    )
    summary = bundle["client"].get(
        PDF_URL,
        params={
            "date": "2026-07-02",
            "tz": "America/New_York",
            "min_duration_seconds": SUMMARY_MIN_DURATION_SECONDS,
        },
    )
    text = summary.content.decode("latin-1", errors="ignore")
    assert "Long low-O2 stretches" in text
    assert "45 s+" in text
    assert "Dips >= 45s" not in text
    full = bundle["client"].get(PDF_URL, params={"date": "2026-07-02", "tz": "America/New_York"})
    full_text = full.content.decode("latin-1", errors="ignore")
    assert "Imported Owlet history" in full_text
    assert "Imported Owlet 10-minute average rows" in full_text


def test_daily_graph_blocks_stay_together_on_one_page():
    start = datetime(2026, 7, 2, 6, 0, tzinfo=UTC)
    rows: list[OwletReading] = []
    offset = 0
    episode_count = 12
    dip_seconds = 40
    gap_seconds = 140
    for _ in range(episode_count):
        for _lead in range(gap_seconds // 5):
            rows.append(_reading(start, offset, oxygen=97))
            offset += 5
        for _step in range(dip_seconds // 5):
            rows.append(_reading(start, offset, oxygen=84, heart_rate=142))
            offset += 5
        rows.append(_reading(start, offset, oxygen=96))
        offset += 5
    rows.append(_reading(start, offset, oxygen=97))
    report = build_dip_report(rows, o2_warn=90, o2_critical=86, tz=ZoneInfo("America/New_York"))
    pdf = render_oxygen_dip_pdf(report, day_iso="2026-07-02", tz=ZoneInfo("America/New_York"))
    pages = _pdf_page_texts(pdf)
    assert pages
    graph_pages = 0
    graphs_on_fullest_page = 0
    for page in pages:
        has_caption = GRAPH_CAPTION_MARKER in page
        has_stats = GRAPH_STATS_MARKER in page
        has_legend = GRAPH_LEGEND_MARKER in page
        has_header = "Episode " in page
        if has_caption or has_stats or has_legend:
            graph_pages += 1
            assert has_header
            assert has_caption
            assert has_stats
            assert has_legend
            graphs_on_fullest_page = max(graphs_on_fullest_page, page.count("Episode "))
        if has_header:
            assert has_caption
            assert has_stats
            assert has_legend
    assert graph_pages >= 2
    assert graphs_on_fullest_page >= DAILY_GRAPHS_PER_PAGE
    full_text = pdf.decode("latin-1", errors="ignore")
    assert "tables below" not in full_text
    assert "Appendix: All raw dips" not in full_text
    assert "Episode summary" not in full_text
