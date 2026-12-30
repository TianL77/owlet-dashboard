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
    if isinstance(dip, RawOxygenDip):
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


def notes_payload(notes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    payload: list[dict[str, Any]] = []
    for note in notes:
        payload.append(
            {
                "id": note.get("id"),
                "at": note.get("at"),
                "kind": note.get("kind"),
                "note": note.get("note") or "",
                "dip_start_at": note.get("dip_start_at"),
                "dip_end_at": note.get("dip_end_at"),
            }
        )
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
    local = _as_utc(start_at).astimezone(tz)
    clock_short = local.strftime("%H:%M")
    return (
        "Annotation prompt, not an alarm. "
        f"{clock_short} ({clock}) · lowest {float(lowest_oxygen):.0f}% · "
        f"{int(duration_seconds)}s. "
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
