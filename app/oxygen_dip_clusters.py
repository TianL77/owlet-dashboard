"""Nearby raw dips grouped into stretches, with cluster vs single-dip labels.

A raw dip is one contiguous run below the warning threshold. Nearby dips
whose recovery-to-next-start gap is at most ``CLUSTER_NEARBY_GAP_SECONDS``
form one stretch. A stretch with one dip is a single dip. A stretch with
two or more dips is a cluster: the span is not one continuous desaturation.
Ranking uses time actually below the warning threshold, then the longest
single dip, not the span alone.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.oxygen_dip_labels import (
    CLUSTER_LABEL_PREFIX,
    SINGLE_DIP_LABEL_PREFIX,
)
from app.oxygen_dips import (
    RawOxygenDip,
    _as_utc,
    dip_close_at,
    format_sleep_state_summary,
)

# Nearby dips closer than this recovery gap form one stretch/cluster.
CLUSTER_NEARBY_GAP_SECONDS = 15
CLUSTER_SHORT_DIP_MAX_SECONDS = 20


@dataclass
class OxygenDipStretch:
    """One listed stretch: a single dip, or a cluster of nearby dips."""

    start_at: datetime
    last_low_at: datetime
    recovery_at: datetime | None
    status: str
    duration_seconds: int
    lowest_oxygen: float
    lowest_oxygen_at: datetime
    heart_rate_at_lowest: float | None
    min_heart_rate: float | None
    max_heart_rate: float | None
    peak_movement: float | None
    movement_elevated: bool
    from_backfill: bool
    sample_count: int
    gap_before_next_seconds: int | None = None
    device_serial: str = ""
    ended_at_motion: bool = False
    motion_at: datetime | None = None
    sleep_state_seconds: dict[str, int] = field(default_factory=dict)
    sleep_state_summary: str = "Unknown"
    seconds_below_critical: int = 0
    recovery_seconds: int | None = None
    elevated_movement_seconds: int = 0
    quiet_low_seconds: int = 0
    span_seconds: int = 0
    dip_count: int = 1
    longest_single_dip_seconds: int = 0
    seconds_below_warn: int = 0
    member_dips: list[RawOxygenDip] = field(default_factory=list)

    @property
    def is_cluster(self) -> bool:
        return self.dip_count > 1

    def to_dict(self) -> dict[str, Any]:
        payload = {
            "start_at": _as_utc(self.start_at).isoformat(),
            "last_low_at": _as_utc(self.last_low_at).isoformat(),
            "recovery_at": None if self.recovery_at is None else _as_utc(self.recovery_at).isoformat(),
            "status": self.status,
            "duration_seconds": self.duration_seconds,
            "lowest_oxygen": self.lowest_oxygen,
            "lowest_oxygen_at": _as_utc(self.lowest_oxygen_at).isoformat(),
            "heart_rate_at_lowest": self.heart_rate_at_lowest,
            "min_heart_rate": self.min_heart_rate,
            "max_heart_rate": self.max_heart_rate,
            "peak_movement": self.peak_movement,
            "movement_elevated": self.movement_elevated,
            "from_backfill": self.from_backfill,
            "sample_count": self.sample_count,
            "gap_before_next_seconds": self.gap_before_next_seconds,
            "device_serial": self.device_serial,
            "ended_at_motion": self.ended_at_motion,
            "motion_trimmed": self.ended_at_motion,
            "motion_at": None if self.motion_at is None else _as_utc(self.motion_at).isoformat(),
            "sleep_state_seconds": dict(self.sleep_state_seconds),
            "sleep_state_summary": self.sleep_state_summary,
            "seconds_below_critical": self.seconds_below_critical,
            "recovery_seconds": self.recovery_seconds,
            "elevated_movement_seconds": self.elevated_movement_seconds,
            "quiet_low_seconds": self.quiet_low_seconds,
            "span_seconds": self.span_seconds,
            "dip_count": self.dip_count,
            "longest_single_dip_seconds": self.longest_single_dip_seconds,
            "seconds_below_warn": self.seconds_below_warn,
            "is_cluster": self.is_cluster,
            "stretch_length_label": format_stretch_length_label(self),
        }
        return payload


def _member_close(dip: RawOxygenDip) -> datetime:
    return dip_close_at(dip)


def stretch_from_dips(dips: list[RawOxygenDip]) -> OxygenDipStretch:
    if not dips:
        raise ValueError("A stretch needs at least one dip")
    first = dips[0]
    last = dips[-1]
    lowest = min(dips, key=lambda dip: (dip.lowest_oxygen, _as_utc(dip.lowest_oxygen_at)))
    sleep_seconds: dict[str, int] = {}
    for dip in dips:
        for state, seconds in (dip.sleep_state_seconds or {}).items():
            sleep_seconds[state] = sleep_seconds.get(state, 0) + int(seconds)
    span_seconds = int(
        max(0, (_as_utc(_member_close(last)) - _as_utc(first.start_at)).total_seconds())
    )
    seconds_below_warn = sum(int(dip.duration_seconds) for dip in dips)
    longest_single = max(int(dip.duration_seconds) for dip in dips)
    heart_values = [
        value
        for dip in dips
        for value in (dip.min_heart_rate, dip.max_heart_rate)
        if value is not None
    ]
    peak_movement = None
    for dip in dips:
        if dip.peak_movement is None:
            continue
        peak_movement = (
            dip.peak_movement
            if peak_movement is None
            else max(peak_movement, dip.peak_movement)
        )
    recoveries = [dip.recovery_seconds for dip in dips if dip.recovery_seconds is not None]
    return OxygenDipStretch(
        start_at=first.start_at,
        last_low_at=last.last_low_at,
        recovery_at=last.recovery_at,
        status=last.status,
        duration_seconds=seconds_below_warn,
        lowest_oxygen=lowest.lowest_oxygen,
        lowest_oxygen_at=lowest.lowest_oxygen_at,
        heart_rate_at_lowest=lowest.heart_rate_at_lowest,
        min_heart_rate=min(heart_values) if heart_values else None,
        max_heart_rate=max(heart_values) if heart_values else None,
        peak_movement=peak_movement,
        movement_elevated=any(dip.movement_elevated for dip in dips),
        from_backfill=any(dip.from_backfill for dip in dips),
        sample_count=sum(dip.sample_count for dip in dips),
        device_serial=first.device_serial,
        ended_at_motion=last.ended_at_motion,
        motion_at=last.motion_at,
        sleep_state_seconds=sleep_seconds,
        sleep_state_summary=format_sleep_state_summary(sleep_seconds),
        seconds_below_critical=sum(int(dip.seconds_below_critical) for dip in dips),
        recovery_seconds=None if not recoveries else max(recoveries),
        elevated_movement_seconds=sum(int(dip.elevated_movement_seconds) for dip in dips),
        quiet_low_seconds=sum(int(dip.quiet_low_seconds) for dip in dips),
        span_seconds=span_seconds if span_seconds else seconds_below_warn,
        dip_count=len(dips),
        longest_single_dip_seconds=longest_single,
        seconds_below_warn=seconds_below_warn,
        member_dips=list(dips),
    )


def group_dips_into_stretches(
    dips: list[RawOxygenDip],
    *,
    nearby_gap_seconds: int = CLUSTER_NEARBY_GAP_SECONDS,
) -> list[OxygenDipStretch]:
    """Merge nearby live dips into stretches. Imported rows stay unmerged."""
    stretches: list[OxygenDipStretch] = []
    current: list[RawOxygenDip] = []

    def flush() -> None:
        nonlocal current
        if current:
            stretches.append(stretch_from_dips(current))
            current = []

    for dip in dips:
        if dip.from_backfill:
            flush()
            stretches.append(stretch_from_dips([dip]))
            continue
        if not current:
            current = [dip]
            continue
        previous = current[-1]
        gap = int(
            max(
                0,
                (_as_utc(dip.start_at) - _as_utc(_member_close(previous))).total_seconds(),
            )
        )
        if previous.from_backfill or gap > nearby_gap_seconds:
            flush()
            current = [dip]
            continue
        current.append(dip)
    flush()
    for index, stretch in enumerate(stretches):
        if index == len(stretches) - 1:
            stretch.gap_before_next_seconds = None
            continue
        nxt = stretches[index + 1]
        stretch.gap_before_next_seconds = int(
            max(
                0,
                (_as_utc(nxt.start_at) - _as_utc(dip_close_at(stretch))).total_seconds(),
            )
        )
    return stretches


def stretch_significance_seconds(stretch: OxygenDipStretch | RawOxygenDip) -> int:
    below = getattr(stretch, "seconds_below_warn", None)
    if below is not None:
        return int(below)
    return int(stretch.duration_seconds)


def stretch_longest_single_seconds(stretch: OxygenDipStretch | RawOxygenDip) -> int:
    longest = getattr(stretch, "longest_single_dip_seconds", None)
    if longest:
        return int(longest)
    return int(stretch.duration_seconds)


def stretch_meets_min_duration(
    stretch: OxygenDipStretch | RawOxygenDip, min_duration_seconds: int
) -> bool:
    if min_duration_seconds <= 0:
        return True
    return (
        stretch_significance_seconds(stretch) >= min_duration_seconds
        or stretch_longest_single_seconds(stretch) >= min_duration_seconds
    )


def stretch_ranking_key(stretch: OxygenDipStretch | RawOxygenDip) -> tuple:
    return (
        -stretch_significance_seconds(stretch),
        -stretch_longest_single_seconds(stretch),
        float(stretch.lowest_oxygen),
        _as_utc(stretch.start_at),
    )


def format_stretch_length_label(
    stretch: OxygenDipStretch | RawOxygenDip | dict[str, Any] | None,
    *,
    warn: int = 90,
) -> str:
    """Plain-language stretch length: cluster vs one continuous dip."""
    if stretch is None:
        return ""
    if isinstance(stretch, dict):
        dip_count = int(stretch.get("dip_count") or 1)
        span = int(stretch.get("span_seconds") or stretch.get("duration_seconds") or 0)
        longest = int(
            stretch.get("longest_single_dip_seconds")
            or stretch.get("duration_seconds")
            or 0
        )
        below = int(
            stretch.get("seconds_below_warn") or stretch.get("duration_seconds") or 0
        )
        is_cluster = bool(stretch.get("is_cluster")) or dip_count > 1
        warn_value = int(stretch.get("o2_warn") or warn)
    else:
        dip_count = int(getattr(stretch, "dip_count", 1) or 1)
        span = int(getattr(stretch, "span_seconds", 0) or stretch.duration_seconds)
        longest = stretch_longest_single_seconds(stretch)
        below = stretch_significance_seconds(stretch)
        is_cluster = bool(getattr(stretch, "is_cluster", False)) or dip_count > 1
        warn_value = warn
    if is_cluster:
        dip_word = "dip" if dip_count == 1 else "dips"
        short_word = "short " if longest <= CLUSTER_SHORT_DIP_MAX_SECONDS else ""
        return (
            f"{CLUSTER_LABEL_PREFIX} {dip_count} {short_word}{dip_word} over {span} s "
            f"(longest single dip {longest} s, {below} s below {warn_value}% in total)"
        )
    single_seconds = span or below
    return f"{SINGLE_DIP_LABEL_PREFIX}, {single_seconds} s"


def overlay_dip_for_stretch(stretch: OxygenDipStretch) -> RawOxygenDip:
    """A RawOxygenDip covering the stretch window so graphs can show recoveries."""
    if len(stretch.member_dips) == 1:
        return stretch.member_dips[0]
    first = stretch.member_dips[0]
    last = stretch.member_dips[-1]
    return RawOxygenDip(
        start_at=stretch.start_at,
        last_low_at=stretch.last_low_at,
        recovery_at=stretch.recovery_at,
        status=last.status,  # type: ignore[arg-type]
        duration_seconds=stretch.span_seconds,
        lowest_oxygen=stretch.lowest_oxygen,
        lowest_oxygen_at=stretch.lowest_oxygen_at,
        heart_rate_at_lowest=stretch.heart_rate_at_lowest,
        min_heart_rate=stretch.min_heart_rate,
        max_heart_rate=stretch.max_heart_rate,
        peak_movement=stretch.peak_movement,
        movement_elevated=stretch.movement_elevated,
        from_backfill=stretch.from_backfill,
        sample_count=stretch.sample_count,
        gap_before_next_seconds=stretch.gap_before_next_seconds,
        device_serial=stretch.device_serial,
        ended_at_motion=stretch.ended_at_motion,
        motion_at=stretch.motion_at,
        sleep_state_seconds=dict(stretch.sleep_state_seconds),
        sleep_state_summary=stretch.sleep_state_summary,
        seconds_below_critical=stretch.seconds_below_critical,
        recovery_seconds=stretch.recovery_seconds,
        elevated_movement_seconds=stretch.elevated_movement_seconds,
        quiet_low_seconds=stretch.quiet_low_seconds,
    )


def attach_cluster_fields_to_dip_dicts(
    dip_payloads: list[dict[str, Any]],
    stretches: list[OxygenDipStretch],
    *,
    warn: int,
) -> list[dict[str, Any]]:
    """Copy cluster vs single-dip labels onto each raw-dip payload."""
    by_start: dict[str, OxygenDipStretch] = {}
    for stretch in stretches:
        for dip in stretch.member_dips:
            by_start[_as_utc(dip.start_at).isoformat()] = stretch
    labelled: list[dict[str, Any]] = []
    for payload in dip_payloads:
        item = dict(payload)
        start_key = str(item.get("start_at") or "")
        stretch = by_start.get(start_key)
        if stretch is None:
            item["dip_count"] = 1
            item["is_cluster"] = False
            item["span_seconds"] = int(item.get("duration_seconds") or 0)
            item["longest_single_dip_seconds"] = int(item.get("duration_seconds") or 0)
            item["seconds_below_warn"] = int(item.get("duration_seconds") or 0)
            item["stretch_length_label"] = format_stretch_length_label(item, warn=warn)
            item["member_stretch_length_label"] = item["stretch_length_label"]
        else:
            item["dip_count"] = stretch.dip_count
            item["is_cluster"] = stretch.is_cluster
            item["span_seconds"] = stretch.span_seconds
            item["longest_single_dip_seconds"] = stretch.longest_single_dip_seconds
            item["seconds_below_warn"] = stretch.seconds_below_warn
            item["member_stretch_length_label"] = format_stretch_length_label(
                {
                    "dip_count": 1,
                    "span_seconds": int(item.get("duration_seconds") or 0),
                    "duration_seconds": int(item.get("duration_seconds") or 0),
                    "is_cluster": False,
                },
                warn=warn,
            )
            item["stretch_length_label"] = format_stretch_length_label(stretch, warn=warn)
        labelled.append(item)
    return labelled
