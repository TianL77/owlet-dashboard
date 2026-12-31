"""Doctor-facing daily O2 dip summaries: episodes, feed cycles, sleep states.

Imported Owlet 10-minute averages are labelled elsewhere and excluded from the
second-level duration and per-hour statistics computed here.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any

from app.feed_window import (
    FEED_DURING_BUCKET_LABEL,
    FeedWindow,
    feed_window_end_for_overlap,
    logged_feed_windows,
)
from app.feed_window_stats import build_feed_window_summaries
from app.models import OwletReading
from app.oxygen_dips import (
    CARE_EVENT_FEED_KIND,
    EPISODE_RECOVERY_GAP_SECONDS,
    ESTIMATED_FEED_ANCHOR_HOURS,
    FEED_CYCLE_BUCKET_COUNT,
    FEED_CYCLE_BUCKET_MINUTES,
    FEED_CYCLE_WINDOW_MINUTES,
    LIVE_POLL_INTERVAL_SECONDS,
    READING_GAP_SECONDS,
    SECONDS_PER_HOUR,
    SECONDS_PER_MINUTE,
    SLEEP_STATE_DISPLAY_LABELS,
    SLEEP_STATE_DISPLAY_ORDER,
    RawOxygenDip,
    _as_utc,
    dip_close_at,
    is_backfill_reading,
    live_second_level_dips,
    sample_interval_seconds,
    sleep_state_display_label,
)
from app.quality import is_offline_reading

FEED_ANCHOR_SOURCE_LOGGED = "logged"
FEED_ANCHOR_SOURCE_ESTIMATED = "estimated"
FEED_CYCLE_AFTER_BUCKET_LABELS = tuple(
    f"{index * FEED_CYCLE_BUCKET_MINUTES}-{(index + 1) * FEED_CYCLE_BUCKET_MINUTES} min after"
    for index in range(FEED_CYCLE_BUCKET_COUNT)
)
FEED_CYCLE_BUCKET_LABELS = (FEED_DURING_BUCKET_LABEL,) + FEED_CYCLE_AFTER_BUCKET_LABELS


def _parse_event_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return _as_utc(value)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return _as_utc(moment)


def logged_feed_times(care_events: list[dict[str, Any]]) -> list[datetime]:
    feeds: list[datetime] = []
    for event in care_events:
        if str(event.get("kind") or "") != CARE_EVENT_FEED_KIND:
            continue
        moment = _parse_event_time(event.get("at"))
        if moment is not None:
            feeds.append(moment)
    return sorted(feeds)


def _estimated_anchor_windows(anchors: list[datetime]) -> list[FeedWindow]:
    windows: list[FeedWindow] = []
    for moment in anchors:
        stamp = _as_utc(moment)
        windows.append(
            FeedWindow(
                start_at=stamp,
                end_at=None,
                duration_min=None,
                in_progress=False,
                end_estimated=True,
                end_source="estimated",
                post_feed_anchor=stamp,
            )
        )
    return windows


def resolve_feed_windows(
    *,
    care_events: list[dict[str, Any]],
    day_start: datetime | None,
    day_end: datetime | None,
    tz: tzinfo,
    now: datetime | None = None,
) -> tuple[list[FeedWindow], str]:
    windows = logged_feed_windows(care_events, now=now)
    if day_start is not None and day_end is not None:
        lookback = _as_utc(day_start) - timedelta(minutes=FEED_CYCLE_WINDOW_MINUTES)
        window_end = _as_utc(day_end)
        windows = [
            window
            for window in windows
            if lookback <= window.start_at < window_end
            or (
                window.end_at is not None
                and lookback <= window.end_at < window_end
            )
        ]
    if windows:
        return windows, FEED_ANCHOR_SOURCE_LOGGED
    if day_start is None or day_end is None:
        return [], FEED_ANCHOR_SOURCE_ESTIMATED
    return (
        _estimated_anchor_windows(estimated_feed_anchors(day_start, day_end, tz)),
        FEED_ANCHOR_SOURCE_ESTIMATED,
    )


def estimated_feed_anchors(
    day_start: datetime,
    day_end: datetime,
    tz: tzinfo,
) -> list[datetime]:
    """Local 3-hour anchors covering the report window, including the prior cycle."""
    start_local = _as_utc(day_start).astimezone(tz)
    end_local = _as_utc(day_end).astimezone(tz)
    first_day = (start_local - timedelta(hours=FEED_CYCLE_WINDOW_MINUTES // 60)).date()
    last_day = end_local.date()
    anchors: list[datetime] = []
    cursor = first_day
    while cursor <= last_day:
        for hour in ESTIMATED_FEED_ANCHOR_HOURS:
            local = datetime(cursor.year, cursor.month, cursor.day, hour, tzinfo=tz)
            moment = local.astimezone(UTC)
            window_end = moment + timedelta(minutes=FEED_CYCLE_WINDOW_MINUTES)
            if window_end > _as_utc(day_start) and moment < _as_utc(day_end):
                anchors.append(moment)
        cursor += timedelta(days=1)
    return anchors


def resolve_feed_anchors(
    *,
    care_events: list[dict[str, Any]],
    day_start: datetime | None,
    day_end: datetime | None,
    tz: tzinfo,
) -> tuple[list[datetime], str]:
    windows, source = resolve_feed_windows(
        care_events=care_events,
        day_start=day_start,
        day_end=day_end,
        tz=tz,
    )
    return [window.post_feed_anchor for window in windows], source


def _sample_span_seconds(
    reading: OwletReading,
    next_reading: OwletReading | None,
) -> int:
    interval = sample_interval_seconds(reading)
    if next_reading is None:
        return interval
    gap = (_as_utc(next_reading.recorded_at) - _as_utc(reading.recorded_at)).total_seconds()
    if gap <= 0:
        return interval
    if gap > READING_GAP_SECONDS:
        return interval
    return int(min(interval, gap))


def _live_monitored_samples(
    readings: list[OwletReading],
) -> list[tuple[OwletReading, int]]:
    ordered = sorted(readings, key=lambda row: _as_utc(row.recorded_at))
    samples: list[tuple[OwletReading, int]] = []
    for index, reading in enumerate(ordered):
        if is_backfill_reading(reading) or is_offline_reading(reading):
            continue
        if reading.oxygen_saturation is None:
            continue
        nxt = ordered[index + 1] if index + 1 < len(ordered) else None
        samples.append((reading, _sample_span_seconds(reading, nxt)))
    return samples


def _seconds_per_monitored_hour(low_seconds: int, monitored_seconds: int) -> float:
    if monitored_seconds <= 0:
        return 0.0
    return low_seconds * SECONDS_PER_HOUR / monitored_seconds


def _percent_of_monitored(low_seconds: int, monitored_seconds: int) -> float:
    if monitored_seconds <= 0:
        return 0.0
    return 100.0 * low_seconds / monitored_seconds


@dataclass
class OxygenDipEpisode:
    start_at: datetime
    end_at: datetime
    dips: list[RawOxygenDip] = field(default_factory=list)
    longest_stretch_seconds: int = 0
    lowest_oxygen: float = 100.0
    seconds_below_warn: int = 0
    seconds_below_critical: int = 0
    recovery_seconds: list[int] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "start_at": _as_utc(self.start_at).isoformat(),
            "end_at": _as_utc(self.end_at).isoformat(),
            "stretch_count": len(self.dips),
            "longest_stretch_seconds": self.longest_stretch_seconds,
            "lowest_oxygen": self.lowest_oxygen,
            "seconds_below_warn": self.seconds_below_warn,
            "seconds_below_critical": self.seconds_below_critical,
            "recovery_seconds": list(self.recovery_seconds),
        }


def group_stretches_into_episodes(
    dips: list[RawOxygenDip],
    *,
    recovery_gap_seconds: int = EPISODE_RECOVERY_GAP_SECONDS,
) -> list[OxygenDipEpisode]:
    """Group live stretches separated by recoveries of at most ``recovery_gap_seconds``."""
    live = live_second_level_dips(dips)
    episodes: list[OxygenDipEpisode] = []
    for dip in live:
        close_at = dip_close_at(dip)
        if episodes:
            previous = episodes[-1]
            gap = (_as_utc(dip.start_at) - _as_utc(previous.end_at)).total_seconds()
            if gap <= recovery_gap_seconds:
                previous.dips.append(dip)
                previous.end_at = close_at
                previous.longest_stretch_seconds = max(
                    previous.longest_stretch_seconds,
                    int(dip.duration_seconds),
                )
                previous.lowest_oxygen = min(previous.lowest_oxygen, dip.lowest_oxygen)
                previous.seconds_below_warn += dip.duration_seconds
                previous.seconds_below_critical += dip.seconds_below_critical
                if dip.recovery_seconds is not None:
                    previous.recovery_seconds.append(dip.recovery_seconds)
                continue
        episode = OxygenDipEpisode(
            start_at=dip.start_at,
            end_at=close_at,
            dips=[dip],
            longest_stretch_seconds=dip.duration_seconds,
            lowest_oxygen=dip.lowest_oxygen,
            seconds_below_warn=dip.duration_seconds,
            seconds_below_critical=dip.seconds_below_critical,
            recovery_seconds=[] if dip.recovery_seconds is None else [dip.recovery_seconds],
        )
        episodes.append(episode)
    return episodes


def _empty_feed_bucket(label: str) -> dict[str, Any]:
    return {
        "label": label,
        "monitored_seconds": 0,
        "monitored_minutes": 0.0,
        "seconds_below_warn": 0,
        "seconds_below_warn_per_monitored_hour": 0.0,
        "percent_monitored_below_warn": 0.0,
        "seconds_below_critical": 0,
        "stretch_count": 0,
        "seconds_below_warn_from_stretches": 0,
    }


def build_feed_cycle_breakdown(
    *,
    readings: list[OwletReading],
    dips: list[RawOxygenDip],
    feed_anchors: list[datetime] | None = None,
    o2_warn: int,
    o2_critical: int,
    suspect_keys: set[str] | None = None,
    feed_windows: list[FeedWindow] | None = None,
    now: datetime | None = None,
) -> list[dict[str, Any]]:
    buckets = [_empty_feed_bucket(label) for label in FEED_CYCLE_BUCKET_LABELS]
    windows = list(feed_windows or [])
    if not windows and feed_anchors:
        windows = _estimated_anchor_windows(list(feed_anchors))
    if not windows:
        return buckets
    ordered_windows = sorted(windows, key=lambda item: item.post_feed_anchor)
    live_dips = _credible_live_dips(dips, suspect_keys)

    def bucket_index_for(moment: datetime) -> int | None:
        stamp = _as_utc(moment)
        for window in ordered_windows:
            if window.end_at is None and not window.in_progress:
                continue
            during_end = feed_window_end_for_overlap(window, now=now)
            if window.start_at <= stamp < during_end:
                return 0
        latest = None
        for window in ordered_windows:
            if window.in_progress:
                continue
            if window.post_feed_anchor <= stamp:
                latest = window
            else:
                break
        if latest is None:
            return None
        elapsed = (stamp - latest.post_feed_anchor).total_seconds()
        if elapsed < 0 or elapsed >= FEED_CYCLE_WINDOW_MINUTES * SECONDS_PER_MINUTE:
            return None
        after_index = min(
            FEED_CYCLE_BUCKET_COUNT - 1,
            int(elapsed // (FEED_CYCLE_BUCKET_MINUTES * SECONDS_PER_MINUTE)),
        )
        return after_index + 1

    for reading, span in _live_monitored_samples(readings):
        index = bucket_index_for(reading.recorded_at)
        if index is None:
            continue
        bucket = buckets[index]
        bucket["monitored_seconds"] += span
        oxygen = float(reading.oxygen_saturation)  # type: ignore[arg-type]
        if oxygen < o2_warn:
            bucket["seconds_below_warn"] += span
        if oxygen < o2_critical:
            bucket["seconds_below_critical"] += span

    if suspect_keys:
        for dip in live_second_level_dips(dips):
            if _as_utc(dip.start_at).isoformat() not in suspect_keys:
                continue
            index = bucket_index_for(dip.start_at)
            if index is None:
                continue
            bucket = buckets[index]
            bucket["seconds_below_warn"] = max(
                0, int(bucket["seconds_below_warn"]) - dip.duration_seconds
            )
            bucket["seconds_below_critical"] = max(
                0, int(bucket["seconds_below_critical"]) - dip.seconds_below_critical
            )

    for dip in live_dips:
        index = bucket_index_for(dip.start_at)
        if index is None:
            continue
        buckets[index]["stretch_count"] += 1
        buckets[index]["seconds_below_warn_from_stretches"] = int(
            buckets[index].get("seconds_below_warn_from_stretches") or 0
        ) + dip.duration_seconds

    for bucket in buckets:
        monitored = int(bucket["monitored_seconds"])
        bucket["monitored_minutes"] = round(monitored / SECONDS_PER_MINUTE, 1)
        bucket["seconds_below_warn_per_monitored_hour"] = round(
            _seconds_per_monitored_hour(int(bucket["seconds_below_warn"]), monitored), 1
        )
        bucket["percent_monitored_below_warn"] = round(
            _percent_of_monitored(int(bucket["seconds_below_warn"]), monitored), 2
        )
    return buckets


def _empty_sleep_row(state_key: str) -> dict[str, Any]:
    return {
        "sleep_state": state_key,
        "label": SLEEP_STATE_DISPLAY_LABELS.get(state_key, sleep_state_display_label(state_key)),
        "monitored_seconds": 0,
        "monitored_minutes": 0.0,
        "seconds_below_warn": 0,
        "seconds_below_warn_per_monitored_hour": 0.0,
        "stretch_count": 0,
        "longest_stretch_seconds": 0,
        "lowest_oxygen": None,
    }


def build_sleep_state_breakdown(
    *,
    readings: list[OwletReading],
    dips: list[RawOxygenDip],
    o2_warn: int,
    suspect_keys: set[str] | None = None,
    suspect_windows: list[tuple[datetime, datetime]] | None = None,
) -> list[dict[str, Any]]:
    rows = {key: _empty_sleep_row(key) for key in SLEEP_STATE_DISPLAY_ORDER}
    windows = list(suspect_windows or [])
    for reading, span in _live_monitored_samples(readings):
        state = None if reading.sleep_state is None else str(reading.sleep_state)
        if state not in rows:
            if state is None:
                continue
            rows[state] = _empty_sleep_row(state)
        row = rows[state]
        row["monitored_seconds"] += span
        oxygen = float(reading.oxygen_saturation)  # type: ignore[arg-type]
        current_low = row["lowest_oxygen"]
        row["lowest_oxygen"] = (
            oxygen if current_low is None else min(float(current_low), oxygen)
        )
        if oxygen < o2_warn:
            row["seconds_below_warn"] += span

    counted_dips = _credible_live_dips(dips, suspect_keys)
    if suspect_keys or windows:
        from app.oxygen_dip_metrics import reading_in_windows, suspect_stretch_windows

        if not windows:
            windows = suspect_stretch_windows(dips, suspect_keys)
        for state_row in rows.values():
            state_row["seconds_below_warn"] = 0
            state_row["lowest_oxygen"] = None
        for reading, span in _live_monitored_samples(readings):
            if reading_in_windows(reading, windows):
                continue
            state = None if reading.sleep_state is None else str(reading.sleep_state)
            if state not in rows:
                if state is None:
                    continue
                rows[state] = _empty_sleep_row(state)
            oxygen = float(reading.oxygen_saturation)  # type: ignore[arg-type]
            current_low = rows[state]["lowest_oxygen"]
            rows[state]["lowest_oxygen"] = (
                oxygen if current_low is None else min(float(current_low), oxygen)
            )
            if oxygen < o2_warn:
                rows[state]["seconds_below_warn"] += span

    for dip in counted_dips:
        present_states = [
            key for key, seconds in dip.sleep_state_seconds.items() if int(seconds) > 0
        ]
        if not present_states:
            continue
        for state in present_states:
            if state not in rows:
                rows[state] = _empty_sleep_row(state)
            row = rows[state]
            row["stretch_count"] += 1
            row["longest_stretch_seconds"] = max(
                int(row["longest_stretch_seconds"]), dip.duration_seconds
            )

    ordered_keys = list(SLEEP_STATE_DISPLAY_ORDER) + [
        key for key in rows if key not in SLEEP_STATE_DISPLAY_ORDER
    ]
    result: list[dict[str, Any]] = []
    for key in ordered_keys:
        row = rows[key]
        monitored = int(row["monitored_seconds"])
        row["monitored_minutes"] = round(monitored / SECONDS_PER_MINUTE, 1)
        row["seconds_below_warn_per_monitored_hour"] = round(
            _seconds_per_monitored_hour(int(row["seconds_below_warn"]), monitored), 1
        )
        result.append(row)
    return result


def _credible_live_dips(
    dips: list[RawOxygenDip],
    suspect_keys: set[str] | None,
) -> list[RawOxygenDip]:
    live = live_second_level_dips(dips)
    if not suspect_keys:
        return live
    return [dip for dip in live if _as_utc(dip.start_at).isoformat() not in suspect_keys]


def build_episode_summary(
    dips: list[RawOxygenDip],
    *,
    suspect_keys: set[str] | None = None,
) -> dict[str, Any]:
    live = _credible_live_dips(dips, suspect_keys)
    episodes = group_stretches_into_episodes(live)
    from app.oxygen_dip_clusters import (
        format_stretch_length_label,
        stretch_ranking_key,
        stretch_significance_seconds,
    )

    longest_stretch = min(live, key=stretch_ranking_key, default=None)
    longest_episode = max(episodes, key=lambda episode: episode.seconds_below_warn, default=None)
    lowest = min((dip.lowest_oxygen for dip in live), default=None)
    recoveries = [dip.recovery_seconds for dip in live if dip.recovery_seconds is not None]
    return {
        "episode_count": len(episodes),
        "stretch_count": len(live),
        "longest_stretch_seconds": 0
        if longest_stretch is None
        else stretch_significance_seconds(longest_stretch),
        "longest_stretch_label": ""
        if longest_stretch is None
        else format_stretch_length_label(longest_stretch),
        "longest_stretch_lowest_oxygen": None if longest_stretch is None else longest_stretch.lowest_oxygen,
        "longest_episode_seconds": 0 if longest_episode is None else longest_episode.seconds_below_warn,
        "lowest_oxygen": lowest,
        "seconds_below_warn": sum(dip.duration_seconds for dip in live),
        "seconds_below_critical": sum(dip.seconds_below_critical for dip in live),
        "median_recovery_seconds": None if not recoveries else sorted(recoveries)[len(recoveries) // 2],
        "longest_recovery_seconds": None if not recoveries else max(recoveries),
        "episodes": [episode.to_dict() for episode in episodes],
        "imported_stretch_count": sum(1 for dip in dips if dip.from_backfill),
        "excluded_suspect_stretch_count": 0
        if not suspect_keys
        else sum(
            1
            for dip in live_second_level_dips(dips)
            if _as_utc(dip.start_at).isoformat() in suspect_keys
        ),
    }


def build_executive_summary(
    *,
    readings: list[OwletReading],
    dips: list[RawOxygenDip],
    listed_dips: list[RawOxygenDip],
    o2_warn: int,
    o2_critical: int,
    care_events: list[dict[str, Any]],
    tz: tzinfo,
    day_start: datetime | None,
    day_end: datetime | None,
    movement_source: str,
    suspect_keys: set[str] | None = None,
    feed_readings: list[OwletReading] | None = None,
) -> dict[str, Any]:
    del listed_dips, movement_source
    windows, source = resolve_feed_windows(
        care_events=care_events,
        day_start=day_start,
        day_end=day_end,
        tz=tz,
    )
    anchors = [window.post_feed_anchor for window in windows]
    monitored_seconds = sum(span for _reading, span in _live_monitored_samples(readings))
    keys = set(suspect_keys or ())
    estimated_end_count = sum(1 for window in windows if window.end_estimated)
    from app.oxygen_dip_metrics import reading_threshold_seconds, suspect_reading_windows

    suspect_windows = suspect_reading_windows(
        readings=readings,
        dips=dips,
        suspect_keys=keys,
        care_events=care_events,
    )
    recorded_seconds = reading_threshold_seconds(
        readings, o2_warn=o2_warn, o2_critical=o2_critical
    )
    excluding_seconds = reading_threshold_seconds(
        readings,
        o2_warn=o2_warn,
        o2_critical=o2_critical,
        exclude_windows=suspect_windows,
    )
    sleep_states = build_sleep_state_breakdown(
        readings=readings,
        dips=dips,
        o2_warn=o2_warn,
    )
    sleep_states_excluding = build_sleep_state_breakdown(
        readings=readings,
        dips=dips,
        o2_warn=o2_warn,
        suspect_keys=keys,
        suspect_windows=suspect_windows,
    )
    feed_sample_readings = readings if feed_readings is None else feed_readings
    feed_events = care_events
    if day_start is not None and day_end is not None:
        from app.feed_window import feed_overlaps_window, resolve_feed_window

        lookback = _as_utc(day_start) - timedelta(minutes=FEED_CYCLE_WINDOW_MINUTES)
        feed_events = []
        for event in care_events:
            if str(event.get("kind") or "") != CARE_EVENT_FEED_KIND:
                feed_events.append(event)
                continue
            window = resolve_feed_window(event)
            if window is None:
                continue
            if feed_overlaps_window(window, _as_utc(day_start), _as_utc(day_end)) or (
                lookback <= window.start_at < _as_utc(day_end)
            ):
                feed_events.append(event)
    return {
        "episode_summary": build_episode_summary(dips),
        "episode_summary_excluding_suspect": build_episode_summary(dips, suspect_keys=keys),
        "feed_anchor_source": source,
        "feed_anchors": [_as_utc(moment).isoformat() for moment in anchors],
        "feed_end_estimated_count": estimated_end_count,
        "feed_window_summaries": build_feed_window_summaries(
            readings=feed_sample_readings,
            care_events=feed_events,
            o2_warn=o2_warn,
            tz=tz,
        ),
        "feed_cycle": build_feed_cycle_breakdown(
            readings=feed_sample_readings,
            dips=dips,
            feed_windows=windows,
            o2_warn=o2_warn,
            o2_critical=o2_critical,
        ),
        "feed_cycle_excluding_suspect": build_feed_cycle_breakdown(
            readings=feed_sample_readings,
            dips=dips,
            feed_windows=windows,
            o2_warn=o2_warn,
            o2_critical=o2_critical,
            suspect_keys=keys,
        ),
        "sleep_states": sleep_states,
        "sleep_states_excluding_suspect": sleep_states_excluding,
        "monitored_seconds": monitored_seconds,
        "monitored_minutes": round(monitored_seconds / SECONDS_PER_MINUTE, 1),
        "seconds_below_warn": int(recorded_seconds["seconds_below_warn"]),
        "seconds_below_critical": int(recorded_seconds["seconds_below_critical"]),
        "seconds_below_warn_excluding_suspect": int(
            excluding_seconds["seconds_below_warn"]
        ),
        "seconds_below_critical_excluding_suspect": int(
            excluding_seconds["seconds_below_critical"]
        ),
        "live_poll_interval_seconds": LIVE_POLL_INTERVAL_SECONDS,
        "episode_recovery_gap_seconds": EPISODE_RECOVERY_GAP_SECONDS,
        "suspect_stretch_count": len(keys),
    }
