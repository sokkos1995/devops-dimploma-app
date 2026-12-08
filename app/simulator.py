import asyncio
import logging
import math
import random
import sqlite3
import time
from dataclasses import dataclass

import httpx

from app.catalog import DEVICES, Reading
from app.settings import TOKEN_HEADER, Settings
from app.store import Store
from app.telemetry import Telemetry

log = logging.getLogger("home.simulator")

_NOISE = {
    "temperature": 0.15,
    "humidity": 0.4,
    "pressure": 0.25,
    "wind_speed": 0.2,
    "voltage": 0.4,
    "current": 0.05,
    "supply_temp": 0.15,
    "return_temp": 0.15,
    "co2": 6.0,
}


@dataclass(slots=True)
class SimState:
    leak_until: float = 0.0
    dip_until: float = 0.0
    supply_until: float = 0.0
    supply_value: float = 86.0
    next_leak: float = 0.0
    next_dip: float = 0.0
    next_supply: float = 0.0


def fresh_state(now: float, rng: random.Random) -> SimState:
    return SimState(
        next_leak=now + rng.uniform(50, 110),
        next_dip=now + rng.uniform(40, 90),
        next_supply=now + rng.uniform(70, 140),
    )


def _clock(now: float) -> float:
    local = time.localtime(now)
    return local.tm_hour + local.tm_min / 60 + local.tm_sec / 3600


def _wave(hour: float, peak_hour: float) -> float:
    return math.sin((hour - peak_hour) / 24 * math.tau)


def base_reading(device: str, metric: str, now: float) -> float:
    hour = _clock(now)
    outdoor = 12 + 6 * _wave(hour, 15)
    evening = math.exp(-((hour - 20) ** 2) / 10)
    morning = math.exp(-((hour - 8) ** 2) / 6)
    if device == "weather" and metric == "temperature":
        return outdoor
    if device == "weather" and metric == "humidity":
        return 68 - 14 * _wave(hour, 15)
    if device == "weather" and metric == "pressure":
        return 752 + 5 * _wave(hour, 4)
    if device == "weather" and metric == "wind_speed":
        return 2.2 + 1.8 * abs(_wave(hour, 18))
    if device == "panel" and metric == "voltage":
        return 230.0
    if device == "panel" and metric == "current":
        return 1.2 + 7.5 * evening + 3.5 * morning
    if device == "panel" and metric == "power":
        return 230.0 * base_reading("panel", "current", now)
    if device == "boiler" and metric == "supply_temp":
        return 70 - 0.6 * (outdoor - 12)
    if device == "boiler" and metric == "return_temp":
        return base_reading("boiler", "supply_temp", now) - 14
    if device == "boiler" and metric == "pressure":
        return 1.55
    if device == "climate" and metric == "temperature":
        return 22.0 + 0.4 * _wave(hour, 16)
    if device == "climate" and metric == "humidity":
        return 45 - 4 * _wave(hour, 16)
    if device == "climate" and metric == "co2":
        people = math.exp(-((hour - 21) ** 2) / 8)
        return 620 + 500 * people
    if device == "leak" and metric == "leak":
        return 0.0
    return 0.0


def advance_events(state: SimState, now: float, rng: random.Random) -> None:
    if now >= state.next_dip:
        state.dip_until = now + 20
        state.next_dip = now + rng.uniform(150, 280)
    if now >= state.next_leak:
        state.leak_until = now + 25
        state.next_leak = now + rng.uniform(180, 360)
    if now >= state.next_supply:
        state.supply_until = now + 30
        state.supply_value = 86.0 if rng.random() < 0.7 else 93.0
        state.next_supply = now + rng.uniform(200, 400)


def _clamp(metric: str, value: float) -> float:
    if metric in {"humidity"}:
        return min(100.0, max(0.0, value))
    if metric in {"wind_speed", "current", "power"}:
        return max(0.0, value)
    if metric == "co2":
        return max(400.0, value)
    if metric == "leak":
        return 1.0 if value >= 1 else 0.0
    return value


def readings_payload(points: list[Reading]) -> dict[str, list[dict[str, float | str]]]:
    return {
        "points": [
            {
                "device": point.device,
                "metric": point.metric,
                "value": point.value,
                "ts": point.ts,
            }
            for point in points
        ]
    }


def build_points(now: float, rng: random.Random, state: SimState) -> list[Reading]:
    advance_events(state, now, rng)
    voltage = base_reading("panel", "voltage", now)
    if now < state.dip_until:
        voltage = 198.0
    else:
        voltage += rng.uniform(-0.8, 0.8)
    current = _clamp(
        "current",
        base_reading("panel", "current", now) + rng.uniform(-0.08, 0.08),
    )
    power = voltage * current
    points: list[Reading] = []
    for device in DEVICES:
        for metric in device.metrics:
            if device.key == "panel" and metric.key == "voltage":
                value = voltage
            elif device.key == "panel" and metric.key == "current":
                value = current
            elif device.key == "panel" and metric.key == "power":
                value = power
            elif device.key == "leak" and metric.key == "leak":
                value = 1.0 if now < state.leak_until else 0.0
            elif device.key == "boiler" and metric.key == "supply_temp" and now < state.supply_until:
                value = state.supply_value
            elif device.key == "boiler" and metric.key == "return_temp" and now < state.supply_until:
                value = state.supply_value - 12
            else:
                span = _NOISE.get(metric.key, 0.0)
                value = base_reading(device.key, metric.key, now)
                if span:
                    value += rng.uniform(-span, span)
            points.append(
                Reading(
                    device=device.key,
                    metric=metric.key,
                    value=round(_clamp(metric.key, value), 3),
                    ts=now,
                )
            )
    return points


async def run_local(
    settings: Settings,
    store: Store,
    telemetry: Telemetry,
    stop: asyncio.Event,
) -> None:
    rng = random.Random()
    state = fresh_state(time.time(), rng)
    while not stop.is_set():
        now = time.time()
        points = build_points(now, rng, state)
        try:
            await asyncio.to_thread(store.insert, points, now, settings.retention_seconds)
        except sqlite3.Error:
            log.exception("failed to store generated readings")
        else:
            telemetry.observe(points)
        try:
            await asyncio.wait_for(stop.wait(), timeout=settings.simulator_interval)
        except TimeoutError:
            continue


async def run_http(settings: Settings) -> None:
    rng = random.Random()
    state = fresh_state(time.time(), rng)
    url = settings.app_url.rstrip("/") + "/api/readings"
    timeout = httpx.Timeout(10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        while True:
            points = build_points(time.time(), rng, state)
            try:
                response = await client.post(
                    url,
                    json=readings_payload(points),
                    headers={TOKEN_HEADER: settings.simulator_token},
                )
            except httpx.HTTPError:
                log.warning("simulator could not reach %s", url)
            else:
                if response.status_code != 200:
                    log.warning("simulator post to %s returned %s", url, response.status_code)
            await asyncio.sleep(settings.simulator_interval)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    settings = Settings.from_env()
    log.info("simulator posts to %s", settings.app_url)
    asyncio.run(run_http(settings))


if __name__ == "__main__":
    main()
