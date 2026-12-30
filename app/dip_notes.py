"""Timestamp-anchored notes for O2 dips and stretches.

Dips are recomputed from readings, so notes are stored against a clock time
(and optionally the dip window at the moment they were written) rather than a
fragile dip id. Matching attaches each note to the overlapping stretch, or to
the nearest stretch within ``NOTE_MATCH_TOLERANCE_SECONDS``. Notes that sit
away from every dip still appear on the day timeline.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any
from urllib.parse import urlencode

from app.analytics import DEFAULT_O2_WARN
from app.oxygen_dips import RawOxygenDip, dip_close_at, format_clock

CARE_EVENT_DIP_NOTE_KIND = "Dip note"
NOTE_MAX_CHARS = 500
NOTE_MATCH_TOLERANCE_SECONDS = 120
NOTE_RELATE_BEFORE_SECONDS = 10 * 60
NOTE_RELATE_AFTER_SECONDS = 5 * 60
NOTE_SNAPSHOT_SLACK_SECONDS = NOTE_MATCH_TOLERANCE_SECONDS
NOTE_BUCKET_SNAP_SECONDS = (5 * 60, 10 * 60)
NOTE_KIND_MAX_CHARS = 60

DIP_NOTE_PUSH_EVENT = "dip_annotation"
DIP_NOTE_PUSH_TITLE = "Add a note for this O2 dip"
DIP_NOTE_PUSH_ACTION = "add-note"
DIP_NOTE_PUSH_ACTION_TITLE = "Add note"
DIP_NOTE_PUSH_DEFAULT_ENABLED = True
DIP_NOTE_MIN_DURATION_DEFAULT_SECONDS = 10
DIP_NOTE_MIN_DURATION_MIN_SECONDS = 5
DIP_NOTE_MIN_DURATION_MAX_SECONDS = 120
DIP_NOTE_COOLDOWN_DEFAULT_SECONDS = 60
DIP_NOTE_COOLDOWN_MIN_SECONDS = 15
DIP_NOTE_COOLDOWN_MAX_SECONDS = 600
DIP_NOTE_UPDATE_MIN_SECONDS = 15
DIP_NOTE_LOOKBACK_SECONDS = 20 * 60
DIP_NOTE_DEEP_LINK_SPAN_MINUTES = 45
DIP_NOTE_THRESHOLD_DEFAULT = DEFAULT_O2_WARN
DIP_NOTE_QUICK_PHRASES = (
    "Burping after feed",
    "Spit up",
    "Feeding",
    "Handling",
)
PDF_NOTE_PREFIX = "Note: "
PDF_UNMATCHED_NOTES_TITLE = "Care notes"
PDF_NOTE_MAX_CHARS = NOTE_MAX_CHARS
CARE_EVENT_FEED_KIND = "Feeding"


def _as_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=UTC)
    return moment.astimezone(UTC)


def parse_note_time(value: object) -> datetime | None:
    if isinstance(value, datetime):
        return _as_utc(value)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return _as_utc(moment)


def is_dip_note(event: dict[str, Any] | None) -> bool:
    if not event:
        return False
    return str(event.get("kind") or "") == CARE_EVENT_DIP_NOTE_KIND


def dip_notes_only(care_events: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [event for event in (care_events or []) if is_dip_note(event)]


def dip_window(dip: RawOxygenDip | dict[str, Any]) -> tuple[datetime, datetime]:
    if not isinstance(dip, dict) and hasattr(dip, "start_at"):
        return _as_utc(dip.start_at), _as_utc(dip_close_at(dip))
    start = parse_note_time(dip.get("start_at"))
    end = (
        parse_note_time(dip.get("recovery_at"))
        or parse_note_time(dip.get("motion_at"))
        or parse_note_time(dip.get("last_low_at"))
        or start
    )
    if start is None or end is None:
        raise ValueError("dip window is missing timestamps")
    return start, end


def seconds_from_window(note_at: datetime, start: datetime, end: datetime) -> float:
    moment = _as_utc(note_at)
    window_start = _as_utc(start)
    window_end = _as_utc(end)
    if window_start <= moment <= window_end:
        return 0.0
    if moment < window_start:
        return (window_start - moment).total_seconds()
    return (moment - window_end).total_seconds()


def signed_seconds_from_window(note_at: datetime, start: datetime, end: datetime) -> float:
    """Negative when the note is before the window, positive when after."""
    moment = _as_utc(note_at)
    window_start = _as_utc(start)
    window_end = _as_utc(end)
    if window_start <= moment <= window_end:
        return 0.0
    if moment < window_start:
        return -((window_start - moment).total_seconds())
    return (moment - window_end).total_seconds()


def note_relates_to_window(
    note_at: datetime,
    start: datetime,
    end: datetime,
    *,
    before_seconds: int = NOTE_RELATE_BEFORE_SECONDS,
    after_seconds: int = NOTE_RELATE_AFTER_SECONDS,
) -> bool:
    signed = signed_seconds_from_window(note_at, start, end)
    if signed == 0:
        return True
    if signed < 0:
        return abs(signed) <= before_seconds
    return signed <= after_seconds


def format_note_offset(
    note_at: datetime,
    start: datetime,
    end: datetime,
) -> str:
    from app.oxygen_dip_labels import (
        NOTE_OFFSET_AFTER,
        NOTE_OFFSET_BEFORE,
        NOTE_OFFSET_DURING,
    )

    signed = signed_seconds_from_window(note_at, start, end)
    if signed == 0:
        return NOTE_OFFSET_DURING
    minutes = max(1, int(round(abs(signed) / 60.0)))
    if signed < 0:
        return NOTE_OFFSET_BEFORE.format(minutes=minutes)
    return NOTE_OFFSET_AFTER.format(minutes=minutes)


def snapshot_looks_bucket_snapped(
    dip_start_at: object,
    dip_end_at: object,
) -> bool:
    start = parse_note_time(dip_start_at)
    end = parse_note_time(dip_end_at)
    if start is None or end is None:
        return False
    duration = int(round((end - start).total_seconds()))
    if duration not in NOTE_BUCKET_SNAP_SECONDS:
        return False
    start_local_seconds = start.second
    return start_local_seconds == 0 and start.microsecond == 0


def sanitize_dip_note_snapshot(
    *,
    note_at: object,
    dip_start_at: object,
    dip_end_at: object,
) -> tuple[str | None, str | None]:
    """Drop a stored dip window that cannot belong to this note time.

    Existing rows are left unchanged until a later write. New writes never keep
    a 5- or 10-minute bucket window, or a snapshot whose dip is farther from
    the note than ``NOTE_SNAPSHOT_SLACK_SECONDS``.
    """
    start = parse_note_time(dip_start_at)
    end = parse_note_time(dip_end_at)
    moment = parse_note_time(note_at)
    if start is None or end is None or moment is None:
        return None, None
    if snapshot_looks_bucket_snapped(start, end):
        return None, None
    if seconds_from_window(moment, start, end) > NOTE_SNAPSHOT_SLACK_SECONDS:
        return None, None
    return start.isoformat(), end.isoformat()


def match_notes_to_windows(
    notes: list[dict[str, Any]],
    windows: list[tuple[datetime, datetime]],
    *,
    tolerance_seconds: int = NOTE_MATCH_TOLERANCE_SECONDS,
) -> tuple[list[list[dict[str, Any]]], list[dict[str, Any]]]:
    """Attach each note to at most one window: overlap first, else nearest."""
    attached: list[list[dict[str, Any]]] = [[] for _ in windows]
    unmatched: list[dict[str, Any]] = []
    for note in notes:
        note_at = parse_note_time(note.get("at"))
        if note_at is None:
            unmatched.append(note)
            continue
        best_index: int | None = None
        best_distance: float | None = None
        for index, (start, end) in enumerate(windows):
            distance = seconds_from_window(note_at, start, end)
            if distance > tolerance_seconds:
                continue
            if best_distance is None or distance < best_distance:
                best_index = index
                best_distance = distance
            elif distance == best_distance and best_index is not None:
                if start < windows[best_index][0]:
                    best_index = index
        if best_index is None:
            unmatched.append(note)
        else:
            attached[best_index].append(note)
    return attached, unmatched


def match_notes_to_dips(
    notes: list[dict[str, Any]],
    dips: list[RawOxygenDip] | list[dict[str, Any]],
    *,
    tolerance_seconds: int = NOTE_MATCH_TOLERANCE_SECONDS,
) -> tuple[list[list[dict[str, Any]]], list[dict[str, Any]]]:
    windows = [dip_window(dip) for dip in dips]
    return match_notes_to_windows(notes, windows, tolerance_seconds=tolerance_seconds)


def relate_notes_to_windows(
    notes: list[dict[str, Any]],
    windows: list[tuple[datetime, datetime]],
    *,
    before_seconds: int = NOTE_RELATE_BEFORE_SECONDS,
    after_seconds: int = NOTE_RELATE_AFTER_SECONDS,
) -> tuple[list[list[dict[str, Any]]], list[dict[str, Any]]]:
    """Attach each note to the overlapping or nearest window in the relate range."""
    attached: list[list[dict[str, Any]]] = [[] for _ in windows]
    unmatched: list[dict[str, Any]] = []
    for note in notes:
        note_at = parse_note_time(note.get("at"))
        if note_at is None:
            unmatched.append(note)
            continue
        best_index: int | None = None
        best_distance: float | None = None
        for index, (start, end) in enumerate(windows):
            if not note_relates_to_window(
                note_at,
                start,
                end,
                before_seconds=before_seconds,
                after_seconds=after_seconds,
            ):
                continue
            distance = seconds_from_window(note_at, start, end)
            if best_distance is None or distance < best_distance:
                best_index = index
                best_distance = distance
            elif distance == best_distance and best_index is not None:
                if start < windows[best_index][0]:
                    best_index = index
        if best_index is None:
            unmatched.append(note)
        else:
            payload = dict(note)
            start, end = windows[best_index]
            payload["offset_label"] = format_note_offset(note_at, start, end)
            payload["offset_seconds"] = signed_seconds_from_window(note_at, start, end)
            attached[best_index].append(payload)
    for group in attached:
        group.sort(key=lambda item: parse_note_time(item.get("at")) or datetime.min.replace(tzinfo=UTC))
    unmatched.sort(key=lambda item: parse_note_time(item.get("at")) or datetime.min.replace(tzinfo=UTC))
    return attached, unmatched


def relate_notes_to_dips(
    notes: list[dict[str, Any]],
    dips: list[RawOxygenDip] | list[dict[str, Any]],
    *,
    before_seconds: int = NOTE_RELATE_BEFORE_SECONDS,
    after_seconds: int = NOTE_RELATE_AFTER_SECONDS,
) -> tuple[list[list[dict[str, Any]]], list[dict[str, Any]]]:
    windows = [dip_window(dip) for dip in dips]
    return relate_notes_to_windows(
        notes,
        windows,
        before_seconds=before_seconds,
        after_seconds=after_seconds,
    )


def feed_events_only(care_events: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    return [
        event
        for event in (care_events or [])
        if str(event.get("kind") or "") == CARE_EVENT_FEED_KIND
    ]


def last_feed_before(
    moment: datetime,
    care_events: list[dict[str, Any]] | None,
) -> dict[str, Any] | None:
    stamp = _as_utc(moment)
    prior: list[tuple[datetime, dict[str, Any]]] = []
    for event in feed_events_only(care_events):
        feed_at = parse_note_time(event.get("at"))
        if feed_at is None or feed_at >= stamp:
            continue
        prior.append((feed_at, event))
    if not prior:
        return None
    prior.sort(key=lambda item: item[0])
    return prior[-1][1]


def format_feed_before_label(
    moment: datetime,
    care_events: list[dict[str, Any]] | None,
    tz,
) -> str:
    from app.feed_window import format_feed_window_label
    from app.oxygen_dip_labels import FEED_BEFORE_NONE

    feed = last_feed_before(moment, care_events)
    if feed is None:
        return FEED_BEFORE_NONE
    feed_at = parse_note_time(feed.get("at"))
    if feed_at is None:
        return FEED_BEFORE_NONE
    window_label = format_feed_window_label(feed, tz) or FEED_BEFORE_NONE
    from app.feed_window import resolve_feed_window

    resolved = resolve_feed_window(feed)
    anchor = feed_at
    if resolved is not None and resolved.end_at is not None and not resolved.end_estimated:
        anchor = resolved.end_at
    if _as_utc(moment) < _as_utc(anchor):
        return f"{window_label}, during this feed"
    minutes = int((_as_utc(moment) - _as_utc(anchor)).total_seconds() // 60)
    return f"{window_label}, {minutes} min earlier"


def format_related_note(note: dict[str, Any], tz) -> str:
    from app.oxygen_dips import format_clock

    stamp = parse_note_time(note.get("at"))
    clock = format_clock(stamp, tz) if stamp is not None else ""
    if stamp is not None and note.get("overnight_context"):
        clock = stamp.astimezone(tz).strftime("%Y-%m-%d %H:%M:%S")
    text = str(note.get("note") or "").strip()
    offset = str(note.get("offset_label") or "").strip()
    bits = [part for part in (clock, text, offset) if part]
    return " · ".join(bits)


def notes_payload(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    payload: list[dict[str, Any]] = []
    for note in notes:
        item = {
            "id": note.get("id"),
            "at": note.get("at"),
            "kind": note.get("kind"),
            "note": note.get("note") or "",
            "dip_start_at": note.get("dip_start_at"),
            "dip_end_at": note.get("dip_end_at"),
        }
        if note.get("overnight_context"):
            item["overnight_context"] = True
        payload.append(item)
    return payload


def attach_notes_to_dip_dicts(
    dips: list[dict[str, Any]],
    care_events: list[dict[str, Any]],
    *,
    tolerance_seconds: int = NOTE_MATCH_TOLERANCE_SECONDS,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    notes = dip_notes_only(care_events)
    attached, unmatched = match_notes_to_dips(
        notes, dips, tolerance_seconds=tolerance_seconds
    )
    annotated: list[dict[str, Any]] = []
    for dip, dip_notes in zip(dips, attached, strict=True):
        payload = dict(dip)
        payload["notes"] = notes_payload(dip_notes)
        annotated.append(payload)
    return annotated, notes_payload(unmatched)


def parse_dip_note_text(value: object) -> str:
    """Return a dip-note body, or raise ValueError when it exceeds the cap."""
    text = "" if value is None else str(value)
    if len(text) > NOTE_MAX_CHARS:
        raise ValueError(f"note is too long (max {NOTE_MAX_CHARS} characters)")
    return text


def format_note_text(notes: list[dict[str, Any]], *, limit: int | None = None) -> str:
    parts = [str(note.get("note") or "").strip() for note in notes]
    text = " · ".join(part for part in parts if part)
    if limit is None or len(text) <= limit:
        return text
    clipped = text[: max(0, limit - 1)].rstrip()
    return clipped + "…"


def dip_note_deep_link(
    *,
    focus_at: datetime,
    lowest_oxygen: float | None = None,
    span_minutes: int = DIP_NOTE_DEEP_LINK_SPAN_MINUTES,
) -> str:
    label = "O2 dip"
    if lowest_oxygen is not None:
        label = f"Dip to {round(float(lowest_oxygen))}%"
    query = urlencode(
        {
            "focus": _as_utc(focus_at).isoformat(),
            "span": str(int(span_minutes)),
            "label": label,
            "note": "1",
        }
    )
    return f"/?{query}"


def dip_note_push_body(
    *,
    start_at: datetime,
    lowest_oxygen: float,
    duration_seconds: int,
    tz: tzinfo,
) -> str:
    clock = format_clock(start_at, tz)
    return (
        "Annotation prompt, not an alarm. "
        f"{clock} · lowest {float(lowest_oxygen):.0f}% · "
        f"Single dip, {int(duration_seconds)} s. "
        "Tap to add a note. The Owlet Base Station remains the alarm."
    )


def resolve_dip_note_push_settings(prefs: dict[str, Any] | None) -> dict[str, Any]:
    prefs = prefs or {}
    enabled = prefs.get("dip_note_push_enabled")
    if not isinstance(enabled, bool):
        enabled = DIP_NOTE_PUSH_DEFAULT_ENABLED
    min_duration = prefs.get("dip_note_min_duration_seconds")
    if not isinstance(min_duration, (int, float)):
        min_duration = DIP_NOTE_MIN_DURATION_DEFAULT_SECONDS
    min_duration = int(min_duration)
    if not (
        DIP_NOTE_MIN_DURATION_MIN_SECONDS
        <= min_duration
        <= DIP_NOTE_MIN_DURATION_MAX_SECONDS
    ):
        min_duration = DIP_NOTE_MIN_DURATION_DEFAULT_SECONDS
    cooldown = prefs.get("dip_note_cooldown_seconds")
    if not isinstance(cooldown, (int, float)):
        cooldown = DIP_NOTE_COOLDOWN_DEFAULT_SECONDS
    cooldown = int(cooldown)
    if not (DIP_NOTE_COOLDOWN_MIN_SECONDS <= cooldown <= DIP_NOTE_COOLDOWN_MAX_SECONDS):
        cooldown = DIP_NOTE_COOLDOWN_DEFAULT_SECONDS
    return {
        "enabled": enabled,
        "min_duration_seconds": min_duration,
        "cooldown_seconds": cooldown,
    }


def stretch_covers_reading(dip: RawOxygenDip, recorded_at: datetime) -> bool:
    start, end = dip_window(dip)
    moment = _as_utc(recorded_at)
    slack = timedelta(seconds=DIP_NOTE_UPDATE_MIN_SECONDS)
    return start - slack <= moment <= end + slack
