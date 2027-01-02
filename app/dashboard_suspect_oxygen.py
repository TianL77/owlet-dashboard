"""Apply care-note suspect windows to dashboard oxygen summaries.

Stored readings and cached rollups are never changed.
"""

from bisect import bisect_right
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from typing import Any

from app.analytics import _bucket_start
from app.models import OwletReading
from app.quality import is_offline_reading

BUCKET_MINUTES = {
    "5m": 5, "10m": 10, "15m": 15, "30m": 30,
    "hour": 60, "6h": 360, "12h": 720, "day": 1440,
}


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def note_windows(events: list[dict[str, Any]], *, all_handling: bool = False) -> list[tuple[datetime, datetime]]:
    from app.oxygen_dip_flags import _handling_events, note_indicates_distorted_reading
    from app.oxygen_dip_metrics import handling_suspect_windows

    selected = events if all_handling else [
        event for event in _handling_events(events)
        if note_indicates_distorted_reading(str(event.get("note") or ""))
    ]
    windows = sorted(handling_suspect_windows(selected))
    merged: list[tuple[datetime, datetime]] = []
    for start, end in windows:
        if merged and start <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
        else:
            merged.append((start, end))
    return merged


def _inside(stamp: datetime, windows: list[tuple[datetime, datetime]], starts: list[datetime]) -> bool:
    index = bisect_right(starts, _utc(stamp)) - 1
    return index >= 0 and _utc(stamp) <= windows[index][1]


def mark_readings(
    readings: list[OwletReading],
    payloads: list[dict[str, object]],
    events: list[dict[str, Any]],
) -> None:
    windows = note_windows(events)
    if not windows:
        return
    starts = [start for start, _ in windows]
    for reading, payload in zip(readings, payloads, strict=True):
        if reading.oxygen_saturation is not None and not is_offline_reading(reading):
            if _inside(reading.recorded_at, windows, starts):
                payload["oxygen_suspect"] = True


async def annotate_rollups(
    store: Any,
    rollups: list[dict[str, Any]],
    bucket: str,
    ids: list[int],
    device: str | None = None,
) -> list[dict[str, Any]]:
    if not rollups:
        return rollups
    step = timedelta(minutes=BUCKET_MINUTES[bucket])
    buckets = [(_utc(datetime.fromisoformat(str(row["bucket_start"]))), row) for row in rollups]
    first = min(start for start, _ in buckets)
    last = max(start for start, _ in buckets) + step
    events = await store.get_care_events(
        hours=None, limit=10000, account_ids=ids,
        start=first - timedelta(minutes=2),
        end=last + timedelta(minutes=2, microseconds=1),
    )
    windows = note_windows(events)
    if not windows:
        return rollups
    starts = [start for start, _ in windows]
    affected = [
        start for start, row in buckets
        if row.get("min_oxygen_saturation") is not None
        and any(a < start + step and b >= start for a, b in windows)
    ]
    if not affected:
        return rollups
    affected.sort()
    groups: list[list[datetime]] = []
    for start in affected:
        if groups and groups[-1][1] == start:
            groups[-1][1] = start + step
        else:
            groups.append([start, start + step])

    by_bucket: dict[datetime, list[OwletReading]] = defaultdict(list)
    for start, end in groups:
        rows = await store.get_analysis_readings(
            hours=None, limit=300_000, device_serial=device,
            account_ids=ids, start=start, end=end,
        )
        rows = await store.exclude_challenge_readings(rows, account_ids=ids)
        for reading in rows:
            if reading.oxygen_saturation is not None and not is_offline_reading(reading):
                by_bucket[_utc(_bucket_start(_utc(reading.recorded_at), bucket))].append(reading)

    affected_set = set(affected)
    result = []
    for start, row in buckets:
        readings = by_bucket.get(start, [])
        if start not in affected_set or not readings:
            result.append(row)
            continue
        suspect = [
            float(r.oxygen_saturation) for r in readings
            if _inside(r.recorded_at, windows, starts)
        ]
        credible = [
            float(r.oxygen_saturation) for r in readings
            if not _inside(r.recorded_at, windows, starts)
        ]
        original = float(row["min_oxygen_saturation"])
        new_min = min(credible) if credible else None
        if not suspect or (new_min is not None and new_min <= original):
            result.append(row)
            continue
        item = dict(row)
        item["suspect_oxygen_saturation"] = original
        item["min_oxygen_saturation"] = new_min
        result.append(item)
    return result
