"""Heart-rate and movement axis steps for PDF dip graphs."""

from __future__ import annotations

from app.oxygen_dip_report import nice_hr_axis, nice_movement_axis


def _label_count(lo: float, hi: float, step: float) -> int:
    return int(round((hi - lo) / step)) + 1


def test_narrow_heart_rate_range_uses_five_bpm_steps():
    lo, hi, step = nice_hr_axis([140.0, 148.0, 155.0])
    assert step == 5
    assert lo % 5 == 0
    assert hi % 5 == 0
    assert lo <= 140
    assert hi >= 155
    assert 5 <= _label_count(lo, hi, step) <= 8


def test_wide_heart_rate_range_uses_ten_bpm_or_wider_round_steps():
    lo, hi, step = nice_hr_axis([90.0, 160.0])
    assert step in {10, 20}
    assert lo % step == 0
    assert hi % step == 0
    assert _label_count(lo, hi, step) <= 8


def test_small_movement_range_starts_at_zero_and_steps_by_one():
    lo, hi, step = nice_movement_axis([0.0, 1.0, 2.0])
    assert lo == 0
    assert step == 1
    assert hi >= 2
    assert _label_count(lo, hi, step) <= 8


def test_larger_movement_range_uses_whole_number_steps():
    lo, hi, step = nice_movement_axis([0.0, 8.0, 18.0])
    assert lo == 0
    assert step in {2, 5}
    assert hi >= 18
    assert hi % step == 0
    assert _label_count(lo, hi, step) <= 8
