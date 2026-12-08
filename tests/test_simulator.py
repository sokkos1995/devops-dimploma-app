import math
import random

from app.catalog import DEVICES
from app.simulator import base_reading, build_points, fresh_state


def test_base_readings_stay_in_a_sane_range() -> None:
    now = 1_700_000_000.0
    for device in DEVICES:
        for metric in device.metrics:
            value = base_reading(device.key, metric.key, now)
            assert math.isfinite(value)
    assert 0 <= base_reading("weather", "temperature", now) <= 30
    assert 40 <= base_reading("weather", "humidity", now) <= 100
    assert base_reading("panel", "voltage", now) == 230
    assert 60 <= base_reading("boiler", "supply_temp", now) <= 80
    assert base_reading("leak", "leak", now) == 0


def test_build_points_covers_every_metric_without_immediate_alarm() -> None:
    now = 1_700_000_000.0
    rng = random.Random(3)
    points = build_points(now, rng, fresh_state(now, random.Random(3)))
    keys = {(point.device, point.metric) for point in points}
    expected = {(device.key, metric.key) for device in DEVICES for metric in device.metrics}
    assert keys == expected
    values = {(point.device, point.metric): point.value for point in points}
    assert values["panel", "voltage"] > 220
    assert values["leak", "leak"] == 0
    assert values["boiler", "supply_temp"] < 80


def test_scheduled_events_change_voltage_leak_and_supply() -> None:
    now = 1_800_000_000.0
    state = fresh_state(now, random.Random(1))
    state.dip_until = now + 10
    state.leak_until = now + 10
    state.supply_until = now + 10
    state.supply_value = 93
    state.next_dip = now + 10_000
    state.next_leak = now + 10_000
    state.next_supply = now + 10_000
    points = build_points(now, random.Random(1), state)
    values = {(point.device, point.metric): point.value for point in points}
    assert values["panel", "voltage"] == 198
    assert values["leak", "leak"] == 1
    assert values["boiler", "supply_temp"] == 93
    assert values["boiler", "return_temp"] == 81
