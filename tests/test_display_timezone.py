"""Display timezone for server-rendered clocks. Stored timestamps stay UTC."""

from datetime import UTC, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from app.config import DISPLAY_TIMEZONE_ENV, display_timezone
from app.feed_window import format_feed_window_label
from app.oxygen_dips import format_clock, resolve_report_timezone


def test_display_timezone_prefers_dashboard_zone_then_browser_then_env(monkeypatch):
    monkeypatch.delenv(DISPLAY_TIMEZONE_ENV, raising=False)
    johannesburg = display_timezone({"timezone": "Africa/Johannesburg"})
    assert johannesburg == ZoneInfo("Africa/Johannesburg")
    browser = display_timezone({"browser_timezone": "Africa/Johannesburg"})
    assert browser == ZoneInfo("Africa/Johannesburg")
    monkeypatch.setenv(DISPLAY_TIMEZONE_ENV, "Africa/Johannesburg")
    assert display_timezone({}) == ZoneInfo("Africa/Johannesburg")
    offset = display_timezone({"tz_offset_minutes": 120})
    assert offset == timezone(timedelta(minutes=120))


def test_display_clock_uses_johannesburg_for_utc_instant(monkeypatch):
    monkeypatch.setenv(DISPLAY_TIMEZONE_ENV, "Africa/Johannesburg")
    stamp = datetime(2026, 12, 30, 11, 16, 12, tzinfo=UTC)
    zone = display_timezone({})
    assert format_clock(stamp, zone) == "13:16:12"
    assert resolve_report_timezone(None, {}) == ZoneInfo("Africa/Johannesburg")
    event = {
        "kind": "Feeding",
        "at": stamp.isoformat(),
        "ends_at": (stamp + timedelta(minutes=12)).isoformat(),
    }
    assert format_feed_window_label(event, zone) == "Feed 13:16-13:28 (12 min)"
