"""Feed start/end windows for logging, charts, analysis, and PDFs.

``care_events.at`` stays the feed start. New rows may also store ``ends_at``.
Existing rows are never rewritten: an end is derived as ``at + duration_min``
when duration is present, and a start-only feed is treated as in progress
until an end or duration is saved. Analysis that needs a post-feed clock
falls back to the start and labels that end as estimated.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any

CARE_EVENT_ENDS_AT_COLUMN = "ends_at"
CARE_EVENT_FEED_KIND = "Feeding"

FEED_DURATION_MIN_MINUTES = 0.1
FEED_DURATION_MAX_MINUTES = 180
FEED_IN_PROGRESS_MAX_MINUTES = FEED_DURATION_MAX_MINUTES
FEED_POST_SUMMARY_MINUTES = (30, 60)
FEED_POST_SUMMARY_BUCKETS = ((0, 30), (30, 60))
FEED_CONTEXT_LOOKBACK_MINUTES = FEED_DURATION_MAX_MINUTES
FEED_MOVEMENT_PRESENT_THRESHOLD = 10
FEED_DURING_BUCKET_LABEL = "During feed"
FEED_IN_PROGRESS_LABEL = "in progress"
FEED_END_ESTIMATED_LABEL = "end estimated"
FEED_WINDOW_LABEL_PREFIX = "Feed"
FEED_TIME_INPUT_STEP_SECONDS = 1
FEED_NOW_BUTTON_LABEL = "Now"
FEED_START_FIELD_LABEL = "Start"
FEED_END_FIELD_LABEL = "End"
FEED_DURATION_FIELD_LABEL = "Duration (min)"

FEED_END_SOURCE_STORED = "stored"
FEED_END_SOURCE_DURATION = "duration"
FEED_END_SOURCE_IN_PROGRESS = "in_progress"
FEED_END_SOURCE_ESTIMATED = "estimated"
FEED_END_SOURCE_NONE = "none"


@dataclass(frozen=True)
class FeedWindow:
    start_at: datetime
    end_at: datetime | None
    duration_min: float | None
    in_progress: bool
    end_estimated: bool
    end_source: str
    post_feed_anchor: datetime


def parse_feed_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        moment = value
    elif isinstance(value, str) and value.strip():
        try:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
    else:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    try:
        return moment.astimezone(UTC)
    except (OverflowError, OSError, ValueError):
        return None


def parse_feed_duration_min(value: object) -> float | None:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return None
    minutes = float(value)
    if FEED_DURATION_MIN_MINUTES <= minutes <= FEED_DURATION_MAX_MINUTES:
        return round(minutes, 1)
    return None


def duration_minutes_between(start_at: datetime, end_at: datetime) -> float:
    seconds = (end_at - start_at).total_seconds()
    return round(seconds / 60.0, 1)


def normalize_feed_write(
    *,
    start_at: datetime,
    ends_at: datetime | None,
    duration_min: float | None,
) -> tuple[datetime | None, float | None]:
    """Validate a feed write and return ``(ends_at, duration_min)`` to store.

    Raises ``ValueError`` when the end is not after the start or the derived
    duration is outside the allowed range. A start with neither end nor
    duration is an in-progress feed.
    """
    start = parse_feed_time(start_at)
    if start is None:
        raise ValueError("Invalid timestamp")
    if ends_at is not None:
        end = parse_feed_time(ends_at)
        if end is None:
            raise ValueError("Invalid timestamp")
        if end <= start:
            raise ValueError("Feed end must be after the start")
        minutes = duration_minutes_between(start, end)
        if minutes > FEED_DURATION_MAX_MINUTES:
            raise ValueError(
                f"Feed duration must be between {FEED_DURATION_MIN_MINUTES} "
                f"and {FEED_DURATION_MAX_MINUTES} minutes"
            )
        # A just-ended feed can be shorter than 0.1 min; keep the stored end.
        return end, max(minutes, FEED_DURATION_MIN_MINUTES)
    parsed_duration = parse_feed_duration_min(duration_min)
    return None, parsed_duration


def resolve_feed_window(
    event: dict[str, Any] | None,
    *,
    now: datetime | None = None,
) -> FeedWindow | None:
    if not event:
        return None
    start = parse_feed_time(event.get("at"))
    if start is None:
        return None
    stored_end = parse_feed_time(event.get(CARE_EVENT_ENDS_AT_COLUMN))
    duration = parse_feed_duration_min(event.get("duration_min"))
    clock = parse_feed_time(now) or datetime.now(UTC)

    if stored_end is not None and stored_end > start:
        minutes = duration if duration is not None else duration_minutes_between(start, stored_end)
        return FeedWindow(
            start_at=start,
            end_at=stored_end,
            duration_min=minutes,
            in_progress=False,
            end_estimated=False,
            end_source=FEED_END_SOURCE_STORED,
            post_feed_anchor=stored_end,
        )
    if duration is not None:
        derived_end = start + timedelta(minutes=duration)
        return FeedWindow(
            start_at=start,
            end_at=derived_end,
            duration_min=duration,
            in_progress=False,
            end_estimated=False,
            end_source=FEED_END_SOURCE_DURATION,
            post_feed_anchor=derived_end,
        )
    age_minutes = (clock - start).total_seconds() / 60.0
    if (
        str(event.get("kind") or CARE_EVENT_FEED_KIND) == CARE_EVENT_FEED_KIND
        and 0 <= age_minutes <= FEED_IN_PROGRESS_MAX_MINUTES
    ):
        live_end = clock if clock > start else start
        live_minutes = duration_minutes_between(start, live_end) if live_end > start else None
        return FeedWindow(
            start_at=start,
            end_at=None,
            duration_min=live_minutes,
            in_progress=True,
            end_estimated=True,
            end_source=FEED_END_SOURCE_IN_PROGRESS,
            post_feed_anchor=start,
        )
    return FeedWindow(
        start_at=start,
        end_at=None,
        duration_min=None,
        in_progress=False,
        end_estimated=True,
        end_source=FEED_END_SOURCE_ESTIMATED,
        post_feed_anchor=start,
    )


def feed_window_end_for_overlap(
    window: FeedWindow,
    *,
    now: datetime | None = None,
) -> datetime:
    if window.end_at is not None:
        return window.end_at
    if window.in_progress:
        clock = parse_feed_time(now) or datetime.now(UTC)
        return clock if clock > window.start_at else window.start_at
    return window.start_at


def _clock_text(moment: datetime, tz: tzinfo | None) -> str:
    from app.config import display_timezone

    zone = tz if tz is not None else display_timezone()
    local = moment.astimezone(zone)
    return local.strftime("%H:%M")


def group_feed_sessions(
    feeds: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> list[list[dict[str, Any]]]:
    from app.feed_units import FEED_SESSION_GAP_MINUTES

    ordered = sorted(
        feeds,
        key=lambda event: str(event.get("at") or ""),
    )
    groups: list[list[dict[str, Any]]] = []
    gap = timedelta(minutes=FEED_SESSION_GAP_MINUTES)
    for event in ordered:
        window = resolve_feed_window(event, now=now)
        if not groups or window is None:
            groups.append([event])
            continue
        previous = resolve_feed_window(groups[-1][-1], now=now)
        previous_end = None
        if previous is not None:
            previous_end = previous.end_at or previous.start_at
        if previous_end is not None and window.start_at - previous_end <= gap:
            groups[-1].append(event)
        else:
            groups.append([event])
    return groups


def format_feed_window_label(
    event: dict[str, Any] | None,
    tz: tzinfo | None = None,
    *,
    now: datetime | None = None,
) -> str:
    window = resolve_feed_window(event, now=now)
    if window is None:
        return ""
    start_text = _clock_text(window.start_at, tz)
    if window.in_progress:
        return f"{FEED_WINDOW_LABEL_PREFIX} {start_text} ({FEED_IN_PROGRESS_LABEL})"
    if window.end_at is None or window.end_estimated:
        return f"{FEED_WINDOW_LABEL_PREFIX} {start_text} ({FEED_END_ESTIMATED_LABEL})"
    end_text = _clock_text(window.end_at, tz)
    minutes = window.duration_min
    minute_text = ""
    if minutes is not None:
        rounded = int(round(minutes))
        minute_text = " (<1 min)" if minutes < 1 else f" ({rounded} min)"
    return f"{FEED_WINDOW_LABEL_PREFIX} {start_text}-{end_text}{minute_text}"


def enrich_feed_event(
    event: dict[str, Any],
    *,
    now: datetime | None = None,
    tz: tzinfo | None = None,
) -> dict[str, Any]:
    """Add derived window fields on read. Does not change stored columns."""
    if str(event.get("kind") or "") != CARE_EVENT_FEED_KIND:
        return event
    window = resolve_feed_window(event, now=now)
    if window is None:
        return event
    event["feed_in_progress"] = window.in_progress
    event["feed_end_estimated"] = window.end_estimated
    event["feed_end_source"] = window.end_source
    event["feed_window_label"] = format_feed_window_label(event, tz, now=now)
    if window.end_at is not None and not event.get(CARE_EVENT_ENDS_AT_COLUMN):
        event["resolved_ends_at"] = window.end_at.isoformat()
    elif event.get(CARE_EVENT_ENDS_AT_COLUMN):
        event["resolved_ends_at"] = event.get(CARE_EVENT_ENDS_AT_COLUMN)
    else:
        event["resolved_ends_at"] = None
    return event


def relabel_feed_events(events: list[dict[str, Any]], tz: tzinfo) -> list[dict[str, Any]]:
    """Rewrite feed window labels in the display zone. Stored times stay unchanged."""
    for event in events:
        if str(event.get("kind") or "") == CARE_EVENT_FEED_KIND:
            event["feed_window_label"] = format_feed_window_label(event, tz)
    return events


def logged_feed_windows(
    care_events: list[dict[str, Any]],
    *,
    now: datetime | None = None,
) -> list[FeedWindow]:
    windows: list[FeedWindow] = []
    for event in care_events:
        if str(event.get("kind") or "") != CARE_EVENT_FEED_KIND:
            continue
        window = resolve_feed_window(event, now=now)
        if window is not None:
            windows.append(window)
    windows.sort(key=lambda item: item.start_at)
    return windows


def feed_window_close_at(window: FeedWindow) -> datetime:
    if window.end_at is not None:
        return window.end_at
    return window.post_feed_anchor


def feed_overlaps_window(
    window: FeedWindow,
    range_start: datetime,
    range_end: datetime,
) -> bool:
    start = window.start_at
    end = feed_window_close_at(window)
    return start < range_end and end > range_start


def overlapping_feed_starts(
    care_events: list[dict[str, Any]],
    range_start: datetime,
    range_end: datetime,
    *,
    now: datetime | None = None,
) -> list[datetime]:
    starts: list[datetime] = []
    for window in logged_feed_windows(care_events, now=now):
        if feed_overlaps_window(window, range_start, range_end):
            starts.append(window.start_at)
    return starts


def feed_context_reading_bounds(
    *,
    day_start: datetime,
    day_end: datetime,
    care_events: list[dict[str, Any]],
    pad: timedelta,
    lookahead_minutes: int,
    now: datetime | None = None,
) -> tuple[datetime, datetime]:
    """Reading span that covers the day plus feed windows that cross midnight."""
    query_start = day_start - pad
    query_end = day_end + pad
    lookahead = timedelta(minutes=lookahead_minutes)
    for window in logged_feed_windows(care_events, now=now):
        if not feed_overlaps_window(window, day_start, day_end):
            continue
        query_start = min(query_start, window.start_at)
        query_end = max(query_end, window.post_feed_anchor + lookahead)
    return query_start, query_end


def feed_window_js_payload() -> dict[str, Any]:
    return {
        "endsAtColumn": CARE_EVENT_ENDS_AT_COLUMN,
        "feedKind": CARE_EVENT_FEED_KIND,
        "durationMinMinutes": FEED_DURATION_MIN_MINUTES,
        "durationMaxMinutes": FEED_DURATION_MAX_MINUTES,
        "inProgressMaxMinutes": FEED_IN_PROGRESS_MAX_MINUTES,
        "postSummaryMinutes": list(FEED_POST_SUMMARY_MINUTES),
        "postSummaryBuckets": [list(bucket) for bucket in FEED_POST_SUMMARY_BUCKETS],
        "movementPresentThreshold": FEED_MOVEMENT_PRESENT_THRESHOLD,
        "duringBucketLabel": FEED_DURING_BUCKET_LABEL,
        "inProgressLabel": FEED_IN_PROGRESS_LABEL,
        "endEstimatedLabel": FEED_END_ESTIMATED_LABEL,
        "windowLabelPrefix": FEED_WINDOW_LABEL_PREFIX,
        "timeInputStepSeconds": FEED_TIME_INPUT_STEP_SECONDS,
        "nowButtonLabel": FEED_NOW_BUTTON_LABEL,
        "startFieldLabel": FEED_START_FIELD_LABEL,
        "endFieldLabel": FEED_END_FIELD_LABEL,
        "durationFieldLabel": FEED_DURATION_FIELD_LABEL,
    }
