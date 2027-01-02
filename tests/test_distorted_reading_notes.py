from datetime import date, timedelta
from zoneinfo import ZoneInfo
import asyncio

import pytest

from app.analytics import build_rollups
from app.dashboard_suspect_oxygen import annotate_rollups, mark_readings
from app.models import OwletReading
from app.oxygen_dip_flags import note_indicates_distorted_reading
from app.oxygen_dip_report import render_oxygen_dip_pdf
from app.oxygen_dips import build_dip_report, local_day_bounds

TZ = ZoneInfo("Africa/Johannesburg")
START, END = local_day_bounds(date(2026, 12, 31), TZ)
AT = START + timedelta(hours=21, minutes=11, seconds=21)


def readings():
    rows = []
    for offset in range(-900, 905, 5):
        oxygen = 98
        if offset == -600:
            oxygen = 83
        elif -595 <= offset < -585:
            oxygen = 84
        if 0 <= offset <= 20:
            oxygen = 77 if offset == 0 else 80
        rows.append(OwletReading(
            device_serial="SOCK1",
            recorded_at=AT + timedelta(seconds=offset),
            oxygen_saturation=oxygen,
            heart_rate=140,
            movement=2,
            sleep_state="1",
        ))
    return rows


def note(text, offset=0, kind="Dip note"):
    return {"kind": kind, "at": (AT + timedelta(seconds=offset)).isoformat(), "note": text}


@pytest.mark.parametrize("text", [
    "Movement while feeding and burping distorting readings",
    "Inaccurate reading",
    "Unreliable",
    "False reading",
    "Reading might not be accurate",
])
def test_distortion_note_excludes_nearby_low(text):
    report = build_dip_report(
        readings(), day_start=START, day_end=END, tz=TZ,
        min_duration_seconds=0, care_events=[note(text)],
    )
    assert report["lowest_oxygen"] == 77
    assert report["lowest_oxygen_excluding_suspect"] == 83
    assert report["lowest_excluding_suspect_differs"]
    assert "note says the reading may be distorted" in report["lowest_oxygen_reasons"]
    pdf = render_oxygen_dip_pdf(report, day_iso="2026-12-31", tz=TZ).decode("latin-1", errors="ignore")
    assert "Suspect recorded reading" in pdf


@pytest.mark.parametrize("events", [
    [],
    [note("Feeding")],
    [note("Throat clearing")],
    [note("Readings distorted", offset=300)],
    [note("", kind="Feeding")],
])
def test_unrelated_or_distant_notes_keep_lowest(events):
    report = build_dip_report(
        readings(), day_start=START, day_end=END, tz=TZ, care_events=events,
    )
    assert report["lowest_oxygen"] == 77
    assert report["lowest_oxygen_excluding_suspect"] == 77


def test_dashboard_rollups_exclude_distorted_readings_without_mutating_cache():
    rows = readings()
    events = [note("Movement while feeding and burping distorting readings")]

    class Store:
        async def get_care_events(self, **kwargs):
            assert kwargs["account_ids"] == [2]
            return events

        async def get_analysis_readings(self, **kwargs):
            assert kwargs["account_ids"] == [2]
            return [r for r in rows if kwargs["start"] <= r.recorded_at < kwargs["end"]]

        async def exclude_challenge_readings(self, values, **kwargs):
            return values

    original = build_rollups(rows, bucket="hour")
    result = asyncio.run(annotate_rollups(Store(), original, "hour", [2]))
    assert min(r["min_oxygen_saturation"] for r in original) == 77
    assert min(r["min_oxygen_saturation"] for r in result if r["min_oxygen_saturation"] is not None) == 83
    assert any(r.get("suspect_oxygen_saturation") == 77 for r in result)
    payloads = [{} for _ in rows]
    mark_readings(rows, payloads, events)
    assert next(p for r, p in zip(rows, payloads) if r.oxygen_saturation == 77)["oxygen_suspect"]
    assert not note_indicates_distorted_reading("Burping after feed")
