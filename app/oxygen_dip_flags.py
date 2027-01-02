"""Deterministic suspect-reading flags for oxygen-dip stretches.

Flags never delete or rewrite stored readings. They mark stretches whose
shape, timing, or nearby care notes suggest the sock may not have been
reading a true desaturation. Rules are conservative: a stretch is flagged
only when a documented threshold is met, and every flagged stretch stays
in the report with a ``Suspect: reason`` tag.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from app.feed_window import feed_window_end_for_overlap, resolve_feed_window
from app.dip_notes import (
    CARE_EVENT_DIP_NOTE_KIND,
    NOTE_MATCH_TOLERANCE_SECONDS,
    dip_notes_only,
    match_notes_to_dips,
    parse_note_time,
)
from app.models import OwletReading
from app.oxygen_dips import (
    CARE_EVENT_FEED_KIND,
    MOVEMENT_ARTIFACT_THRESHOLD,
    READING_GAP_SECONDS,
    RawOxygenDip,
    _as_utc,
    dip_close_at,
    is_motion_artifact,
    movement_value,
)
from app.quality import is_offline_reading

# Frozen vitals: oxygen and heart rate stay nearly unchanged for most of a stretch.
FROZEN_MIN_DURATION_SECONDS = 45
FROZEN_MIN_SAMPLE_COUNT = 4
FROZEN_OXYGEN_RANGE_MAX = 0.5
FROZEN_HEART_RATE_RANGE_MAX = 3.0
FROZEN_MAJORITY_FRACTION = 0.80

# A stretch that opens soon after charging, offline, or missing vitals.
SOCK_RETURN_WINDOW_SECONDS = 120

# Long, nearly flat low-oxygen run while movement stays high.
FLAT_MOTION_MIN_DURATION_SECONDS = 90
FLAT_MOTION_OXYGEN_RANGE_MAX = 1.0
FLAT_MOTION_ELEVATED_FRACTION = 0.50

# Heart-rate step that is unlikely as a true beat-to-beat change on a 5 s poll.
HR_JUMP_BPM = 40.0
HR_JUMP_LOW_BPM = 80.0
HR_JUMP_HIGH_BPM = 140.0

HANDLING_NOTE_KEYWORDS = (
    "nappy",
    "diaper",
    "sock",
    "refit",
    "clothes",
    "clothing",
    "picking",
    "picked",
    "pick up",
    "picking him",
    "picking her",
    "handling",
    "handled",
    "charging",
    "charger",
    "unplugged",
    "took off",
    "taken off",
    "removed the sock",
    "adjusted the sock",
    "moved him",
    "moved her",
    "moved the baby",
)
# Notes that say the sock reading itself is distorted or unreliable.
DISTORTION_NOTE_KEYWORDS = (
    "distort",
    "inaccurate",
    "unreliable",
    "false reading",
    "not accurate",
    "not be accurate",
)
FEED_CONTEXT_NOTE_KEYWORDS = (
    "feed",
    "feeding",
    "bottle",
    "nursing",
    "burp",
    "burping",
    "spit up",
    "spit-up",
    "spitup",
)

SUSPECT_RULE_FROZEN = "frozen"
SUSPECT_RULE_POST_GAP = "post_gap"
SUSPECT_RULE_FLAT_MOTION = "flat_motion"
SUSPECT_RULE_HR_JUMP = "hr_jump"
SUSPECT_RULE_HANDLING = "handling"

SUSPECT_REASON_FROZEN = "oxygen and heart rate stayed nearly unchanged"
SUSPECT_REASON_POST_GAP = "started shortly after charging, offline, or missing vitals"
SUSPECT_REASON_FLAT_MOTION = "long flat low oxygen with heavy movement"
SUSPECT_REASON_HR_JUMP = "heart rate jumped by an implausible amount"
SUSPECT_REASON_HANDLING = "parent note indicates handling"
SUSPECT_REASON_DISTORTED = "parent note says the reading may be distorted"

SUSPECT_TAG_PREFIX = "Suspect: "
PDF_SUSPECT_KEPT_NOTE = (
    "Suspect stretches stay in the tables. They are marked, not deleted."
)


@dataclass
class SuspectFlag:
    rule: str
    reason: str

    def to_dict(self) -> dict[str, str]:
        return {"rule": self.rule, "reason": self.reason}


@dataclass
class DipSuspectAssessment:
    start_at: datetime
    flags: list[SuspectFlag] = field(default_factory=list)

    @property
    def suspect(self) -> bool:
        return bool(self.flags)

    @property
    def reasons(self) -> list[str]:
        return [flag.reason for flag in self.flags]

    @property
    def tag(self) -> str:
        if not self.flags:
            return ""
        reasons = "; ".join(self.reasons)
        return f"{SUSPECT_TAG_PREFIX}{reasons}"

    def to_dict(self) -> dict[str, Any]:
        return {
            "start_at": _as_utc(self.start_at).isoformat(),
            "suspect": self.suspect,
            "tag": self.tag,
            "flags": [flag.to_dict() for flag in self.flags],
            "rules": [flag.rule for flag in self.flags],
            "reasons": [flag.reason for flag in self.flags],
        }


def is_charging_or_unreliable(reading: OwletReading) -> bool:
    """True when the sock is charging, offline, or missing live vitals."""
    if bool(reading.charging):
        return True
    if is_offline_reading(reading):
        return True
    if reading.oxygen_saturation is None or reading.heart_rate is None:
        return True
    return False


def _live_samples_in_dip(
    dip: RawOxygenDip,
    readings: list[OwletReading],
) -> list[OwletReading]:
    start = _as_utc(dip.start_at)
    end = _as_utc(dip.last_low_at)
    samples: list[OwletReading] = []
    for reading in readings:
        recorded_at = _as_utc(reading.recorded_at)
        if recorded_at < start or recorded_at > end:
            continue
        if is_offline_reading(reading):
            continue
        if reading.oxygen_saturation is None:
            continue
        samples.append(reading)
    samples.sort(key=lambda row: _as_utc(row.recorded_at))
    return samples


def _numeric_values(samples: list[OwletReading], getter) -> list[float]:
    values: list[float] = []
    for sample in samples:
        value = getter(sample)
        if value is None:
            continue
        number = float(value)
        if number <= 0:
            continue
        values.append(number)
    return values


def _majority_near(values: list[float], centre: float, tolerance: float) -> bool:
    if not values:
        return False
    close = sum(1 for value in values if abs(value - centre) <= tolerance)
    return close / len(values) >= FROZEN_MAJORITY_FRACTION


def flag_frozen_vitals(
    dip: RawOxygenDip,
    samples: list[OwletReading],
) -> SuspectFlag | None:
    """Flag a stretch whose oxygen and heart rate barely change."""
    if dip.duration_seconds < FROZEN_MIN_DURATION_SECONDS:
        return None
    if len(samples) < FROZEN_MIN_SAMPLE_COUNT:
        return None
    oxygen_values = _numeric_values(samples, lambda row: row.oxygen_saturation)
    heart_values = _numeric_values(samples, lambda row: row.heart_rate)
    if len(oxygen_values) < FROZEN_MIN_SAMPLE_COUNT or len(heart_values) < FROZEN_MIN_SAMPLE_COUNT:
        return None
    oxygen_range = max(oxygen_values) - min(oxygen_values)
    heart_range = max(heart_values) - min(heart_values)
    oxygen_median = sorted(oxygen_values)[len(oxygen_values) // 2]
    heart_median = sorted(heart_values)[len(heart_values) // 2]
    oxygen_frozen = oxygen_range <= FROZEN_OXYGEN_RANGE_MAX or _majority_near(
        oxygen_values, oxygen_median, FROZEN_OXYGEN_RANGE_MAX
    )
    heart_frozen = heart_range <= FROZEN_HEART_RATE_RANGE_MAX or _majority_near(
        heart_values, heart_median, FROZEN_HEART_RATE_RANGE_MAX
    )
    if oxygen_frozen and heart_frozen:
        return SuspectFlag(SUSPECT_RULE_FROZEN, SUSPECT_REASON_FROZEN)
    return None


def _return_to_live_moments(readings: list[OwletReading]) -> list[datetime]:
    """Times when live vitals resume after charging, offline, or a long gap."""
    ordered = sorted(readings, key=lambda row: _as_utc(row.recorded_at))
    returns: list[datetime] = []
    previous: OwletReading | None = None
    previous_unreliable = False
    for reading in ordered:
        recorded_at = _as_utc(reading.recorded_at)
        unreliable = is_charging_or_unreliable(reading)
        if previous is not None:
            gap = (recorded_at - _as_utc(previous.recorded_at)).total_seconds()
            if gap > READING_GAP_SECONDS:
                previous_unreliable = True
        if not unreliable and previous_unreliable:
            returns.append(recorded_at)
        previous = reading
        previous_unreliable = unreliable
    return returns


def flag_post_return_from_gap(
    dip: RawOxygenDip,
    readings: list[OwletReading],
) -> SuspectFlag | None:
    """Flag a stretch that starts within two minutes of the sock returning."""
    start = _as_utc(dip.start_at)
    window = timedelta(seconds=SOCK_RETURN_WINDOW_SECONDS)
    for moment in _return_to_live_moments(readings):
        if timedelta(0) <= start - moment <= window:
            return SuspectFlag(SUSPECT_RULE_POST_GAP, SUSPECT_REASON_POST_GAP)
    return None


def flag_flat_low_with_movement(
    dip: RawOxygenDip,
    samples: list[OwletReading],
    *,
    movement_source: str,
) -> SuspectFlag | None:
    """Flag a long, nearly flat low-oxygen stretch with heavy movement."""
    if dip.duration_seconds < FLAT_MOTION_MIN_DURATION_SECONDS:
        return None
    oxygen_values = _numeric_values(samples, lambda row: row.oxygen_saturation)
    if len(oxygen_values) < FROZEN_MIN_SAMPLE_COUNT:
        return None
    if max(oxygen_values) - min(oxygen_values) > FLAT_MOTION_OXYGEN_RANGE_MAX:
        return None
    elevated_seconds = int(dip.elevated_movement_seconds or 0)
    if dip.duration_seconds > 0 and elevated_seconds / dip.duration_seconds >= FLAT_MOTION_ELEVATED_FRACTION:
        return SuspectFlag(SUSPECT_RULE_FLAT_MOTION, SUSPECT_REASON_FLAT_MOTION)
    elevated_samples = 0
    counted = 0
    for sample in samples:
        counted += 1
        move = movement_value(sample, movement_source)
        if is_motion_artifact(sample) or (
            move is not None and move >= MOVEMENT_ARTIFACT_THRESHOLD
        ):
            elevated_samples += 1
    if counted and elevated_samples / counted >= FLAT_MOTION_ELEVATED_FRACTION:
        return SuspectFlag(SUSPECT_RULE_FLAT_MOTION, SUSPECT_REASON_FLAT_MOTION)
    return None


def flag_implausible_hr_jump(samples: list[OwletReading]) -> SuspectFlag | None:
    """Flag a sudden heart-rate step that a 5-second poll should not show as physiology."""
    heart_values = _numeric_values(samples, lambda row: row.heart_rate)
    if len(heart_values) < 2:
        return None
    for previous, current in zip(heart_values, heart_values[1:], strict=False):
        if abs(current - previous) >= HR_JUMP_BPM:
            return SuspectFlag(SUSPECT_RULE_HR_JUMP, SUSPECT_REASON_HR_JUMP)
    lowest = min(heart_values)
    highest = max(heart_values)
    if lowest <= HR_JUMP_LOW_BPM and highest >= HR_JUMP_HIGH_BPM:
        return SuspectFlag(SUSPECT_RULE_HR_JUMP, SUSPECT_REASON_HR_JUMP)
    return None


def note_indicates_feed_context(text: str) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered:
        return False
    return any(keyword in lowered for keyword in FEED_CONTEXT_NOTE_KEYWORDS)


def note_indicates_distorted_reading(text: str) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered:
        return False
    return any(keyword in lowered for keyword in DISTORTION_NOTE_KEYWORDS)


def note_indicates_handling(text: str) -> bool:
    lowered = str(text or "").strip().lower()
    if not lowered:
        return False
    if note_indicates_feed_context(lowered) and not any(
        keyword in lowered for keyword in HANDLING_NOTE_KEYWORDS
    ):
        return False
    return any(keyword in lowered for keyword in HANDLING_NOTE_KEYWORDS)


def _event_text(event: dict[str, Any]) -> str:
    parts = [
        str(event.get("kind") or ""),
        str(event.get("note") or ""),
        str(event.get("method") or ""),
    ]
    return " ".join(part for part in parts if part).strip()


def _handling_events(care_events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    handling: list[dict[str, Any]] = []
    for event in care_events:
        kind = str(event.get("kind") or "")
        if kind == CARE_EVENT_FEED_KIND:
            if note_indicates_distorted_reading(str(event.get("note") or "")):
                handling.append(event)
            continue
        text = _event_text(event)
        note = str(event.get("note") or "")
        if note_indicates_handling(text) or note_indicates_distorted_reading(note):
            handling.append(event)
        elif kind == CARE_EVENT_DIP_NOTE_KIND and (
            note_indicates_handling(note) or note_indicates_distorted_reading(note)
        ):
            handling.append(event)
    return handling


def flag_handling_overlap(
    dip: RawOxygenDip,
    care_events: list[dict[str, Any]],
    *,
    matched_notes: list[dict[str, Any]] | None = None,
) -> SuspectFlag | None:
    """Flag a stretch that overlaps a parent note or feed indicating handling."""
    def handling_flag(text: str) -> SuspectFlag:
        if not note_indicates_handling(text) and note_indicates_distorted_reading(text):
            return SuspectFlag(SUSPECT_RULE_HANDLING, SUSPECT_REASON_DISTORTED)
        return SuspectFlag(SUSPECT_RULE_HANDLING, SUSPECT_REASON_HANDLING)

    for note in matched_notes or []:
        note_text = str(note.get("note") or "")
        if note_indicates_handling(note_text) or note_indicates_distorted_reading(note_text):
            return handling_flag(note_text)
    start = _as_utc(dip.start_at)
    end = _as_utc(dip_close_at(dip))
    pad = timedelta(seconds=NOTE_MATCH_TOLERANCE_SECONDS)
    for event in _handling_events(care_events):
        moment = parse_note_time(event.get("at"))
        if moment is None:
            continue
        if start - pad <= moment <= end + pad:
            return handling_flag(str(event.get("note") or "")) if str(event.get("kind") or "") == CARE_EVENT_FEED_KIND else (
                SuspectFlag(SUSPECT_RULE_HANDLING, SUSPECT_REASON_HANDLING)
                if note_indicates_handling(_event_text(event))
                else handling_flag(str(event.get("note") or ""))
            )
        if str(event.get("kind") or "") == CARE_EVENT_FEED_KIND:
            continue
        window = resolve_feed_window(event)
        if window is None:
            continue
        feed_end = feed_window_end_for_overlap(window)
        if window.start_at <= end + pad and feed_end >= start - pad:
            return SuspectFlag(SUSPECT_RULE_HANDLING, SUSPECT_REASON_HANDLING)
    return None


def assess_dip_suspect_flags(
    dip: RawOxygenDip,
    *,
    readings: list[OwletReading],
    care_events: list[dict[str, Any]],
    movement_source: str,
    matched_notes: list[dict[str, Any]] | None = None,
) -> DipSuspectAssessment:
    samples = _live_samples_in_dip(dip, readings)
    flags: list[SuspectFlag] = []
    for flag in (
        flag_frozen_vitals(dip, samples),
        flag_post_return_from_gap(dip, readings),
        flag_flat_low_with_movement(dip, samples, movement_source=movement_source),
        flag_implausible_hr_jump(samples),
        flag_handling_overlap(dip, care_events, matched_notes=matched_notes),
    ):
        if flag is not None:
            flags.append(flag)
    return DipSuspectAssessment(start_at=dip.start_at, flags=flags)


def assess_dips_suspect_flags(
    dips: list[RawOxygenDip],
    *,
    readings: list[OwletReading],
    care_events: list[dict[str, Any]],
    movement_source: str,
) -> list[DipSuspectAssessment]:
    notes = dip_notes_only(care_events)
    attached, _unmatched = match_notes_to_dips(notes, dips)
    assessments: list[DipSuspectAssessment] = []
    for dip, matched in zip(dips, attached, strict=True):
        assessments.append(
            assess_dip_suspect_flags(
                dip,
                readings=readings,
                care_events=care_events,
                movement_source=movement_source,
                matched_notes=matched,
            )
        )
    return assessments


def suspect_start_keys(assessments: list[DipSuspectAssessment]) -> set[str]:
    return {
        _as_utc(item.start_at).isoformat()
        for item in assessments
        if item.suspect
    }


def dip_is_suspect(dip: RawOxygenDip, suspect_keys: set[str]) -> bool:
    return _as_utc(dip.start_at).isoformat() in suspect_keys


def credible_dips(
    dips: list[RawOxygenDip],
    assessments: list[DipSuspectAssessment],
) -> list[RawOxygenDip]:
    keys = suspect_start_keys(assessments)
    return [dip for dip in dips if not dip_is_suspect(dip, keys)]


def assessment_for_dip(
    dip: RawOxygenDip,
    assessments: list[DipSuspectAssessment],
) -> DipSuspectAssessment | None:
    key = _as_utc(dip.start_at).isoformat()
    for item in assessments:
        if _as_utc(item.start_at).isoformat() == key:
            return item
    return None


