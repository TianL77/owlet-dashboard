"""Keep dip-report notes inside the report day, with dated overnight context."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from app.dip_notes import (
    CARE_EVENT_DIP_NOTE_KIND,
    NOTE_RELATE_BEFORE_SECONDS,
    parse_note_time,
)
from app.feed_window import feed_overlaps_window, resolve_feed_window
from app.oxygen_dips import (
    CARE_EVENT_FEED_KIND,
    FEED_CYCLE_WINDOW_MINUTES,
    RawOxygenDip,
    _as_utc,
)

OVERNIGHT_NOTE_CONTEXT_KEY = "overnight_context"


def _event_time(event: dict[str, Any]) -> datetime | None:
    return parse_note_time(event.get("at"))


def note_relates_to_early_dip(
    note_at: datetime,
    dips: list[RawOxygenDip],
    *,
    day_start: datetime,
) -> bool:
    window = timedelta(seconds=NOTE_RELATE_BEFORE_SECONDS)
    stamp = _as_utc(note_at)
    start = _as_utc(day_start)
    for dip in dips:
        dip_start = _as_utc(dip.start_at)
        if dip_start < start:
            continue
        if stamp <= dip_start <= stamp + window:
            return True
    return False


def care_events_for_report_day(
    care_events: list[dict[str, Any]],
    *,
    day_start: datetime | None,
    day_end: datetime | None,
    dips: list[RawOxygenDip] | None = None,
) -> list[dict[str, Any]]:
    """Keep feeds for lookback context; keep notes only for this report day.

    A note from before midnight stays only when it sits next to an early dip,
    and it is marked so the PDF can print its date.
    """
    if day_start is None or day_end is None:
        return list(care_events)
    start = _as_utc(day_start)
    end = _as_utc(day_end)
    kept: list[dict[str, Any]] = []
    day_dips = list(dips or [])
    for event in care_events:
        kind = str(event.get("kind") or "")
        if kind == CARE_EVENT_FEED_KIND:
            window = resolve_feed_window(event)
            lookback = start - timedelta(minutes=FEED_CYCLE_WINDOW_MINUTES)
            if window is not None and (
                feed_overlaps_window(window, start, end)
                or lookback <= window.start_at < end
            ):
                kept.append(event)
            continue
        moment = _event_time(event)
        if moment is None:
            continue
        if start <= moment < end:
            kept.append(event)
            continue
        if (
            kind == CARE_EVENT_DIP_NOTE_KIND
            and moment < start
            and note_relates_to_early_dip(moment, day_dips, day_start=start)
        ):
            dated = dict(event)
            dated[OVERNIGHT_NOTE_CONTEXT_KEY] = True
            kept.append(dated)
    return kept
