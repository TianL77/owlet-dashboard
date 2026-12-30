"""Fixed episode-graph windows and compact time-axis labels."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from app.models import OwletReading
from app.oxygen_dip_time_axis import (
    EPISODE_GRAPH_GRID_SECONDS,
    choose_episode_label_step_seconds,
    choose_episode_window_seconds,
    episode_graph_window,
    format_episode_tick_label,
    format_episode_time_caption,
    is_full_clock_tick,
    iter_aligned_ticks,
)
from app.oxygen_dips import RawOxygenDip, find_raw_oxygen_dips

TZ = ZoneInfo("Africa/Johannesburg")


def _reading(offset: int, oxygen: float) -> OwletReading:
    stamp = datetime(2026, 12, 29, 1, 52, tzinfo=UTC) + timedelta(seconds=offset)
    return OwletReading(
        device_serial="SOCK1",
        recorded_at=stamp,
        heart_rate=140,
        oxygen_saturation=oxygen,
        movement=1,
        sleep_state="8",
    )


def _dip(start_offset: int, duration_seconds: int) -> RawOxygenDip:
    rows = [_reading(start_offset - 5, 97)]
    for offset in range(0, duration_seconds, 5):
        rows.append(_reading(start_offset + offset, 87))
    rows.append(_reading(start_offset + duration_seconds, 95))
    return find_raw_oxygen_dips(rows, o2_warn=90)[0]


def test_short_episodes_share_the_same_two_minute_window():
    first = episode_graph_window(_dip(0, 20), TZ)
    second = episode_graph_window(_dip(80, 15), TZ)
    assert first[2] == 120
    assert second[2] == 120
    assert (first[1] - first[0]).total_seconds() == 120
    assert (second[1] - second[0]).total_seconds() == 120
    assert first[0].astimezone(TZ).second in {0, 30}
    assert second[0].astimezone(TZ).second in {0, 30}


def test_longer_episode_steps_up_to_the_next_standard_window():
    assert choose_episode_window_seconds(90) == 120
    assert choose_episode_window_seconds(150) == 300
    assert choose_episode_window_seconds(301) == 600
    start, end, window_seconds = episode_graph_window(_dip(0, 160), TZ)
    assert window_seconds == 300
    assert (end - start).total_seconds() == 300


def test_two_minute_window_labels_every_five_seconds_with_full_clocks_on_half_minutes():
    start, end, window_seconds = episode_graph_window(_dip(0, 20), TZ)
    ticks = iter_aligned_ticks(start, end, TZ, EPISODE_GRAPH_GRID_SECONDS)
    assert ticks[0] == start
    assert ticks[-1] == end
    labels = [
        format_episode_tick_label(tick, TZ, full_clock=is_full_clock_tick(tick, TZ))
        for tick in ticks
    ]
    assert any(label.endswith(":00") and len(label) == 8 for label in labels)
    assert ":05" in labels
    assert ":15" in labels
    step, rotate = choose_episode_label_step_seconds(
        window_seconds,
        150,
        short_label_width_mm=4.2,
        full_label_width_mm=12.5,
    )
    assert step == 5
    assert rotate is True
    assert format_episode_time_caption("SAST", 120, 5) == "Time (SAST), 2-min window"


def test_longer_window_keeps_five_second_grid_and_thins_labels():
    step, rotate = choose_episode_label_step_seconds(
        300,
        150,
        short_label_width_mm=4.2,
        full_label_width_mm=12.5,
    )
    assert step > 5
    assert rotate is False
    caption = format_episode_time_caption("SAST", 300, step)
    assert "5-min window" in caption
    assert "5 s gridlines" in caption
    assert f"labels every {step} s" in caption
