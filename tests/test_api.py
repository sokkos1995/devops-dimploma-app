import random
import time

from fastapi.testclient import TestClient

from app.catalog import DEVICES, Reading, Threshold, classify
from app.settings import TOKEN_HEADER
from app.simulator import build_points, fresh_state


def _payload(points: list[Reading]) -> dict[str, object]:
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


def _post(client: TestClient, points: list[Reading], token: str = "test-token") -> object:
    return client.post("/api/readings", headers={TOKEN_HEADER: token}, json=_payload(points))


def _calm_points(now: float | None = None) -> list[Reading]:
    moment = time.time() if now is None else now
    rng = random.Random(1)
    return build_points(moment, rng, fresh_state(moment, rng))


def test_health_and_pages(client: TestClient) -> None:
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json() == {"status": "ok"}
    charts = client.get("/")
    status = client.get("/status")
    assert charts.status_code == 200
    assert "Графики" in charts.text
    assert status.status_code == 200
    assert "Состояние системы" in status.text
    assert client.get("/static/style.css").status_code == 200
    assert client.get("/static/chart.umd.min.js").status_code == 200


def test_ingest_requires_token(client: TestClient) -> None:
    points = _calm_points()
    assert _post(client, points, token="").status_code == 401
    missing = client.post("/api/readings", json=_payload(points))
    assert missing.status_code == 401
    assert _post(client, points, token="wrong").status_code == 401


def test_ingest_and_query(client: TestClient) -> None:
    points = _calm_points()
    response = _post(client, points)
    assert response.status_code == 200
    assert response.json() == {"accepted": len(points)}
    readings = client.get("/api/readings", params={"device": "weather", "metric": "temperature", "hours": 1})
    assert readings.status_code == 200
    body = readings.json()
    assert body["series"][0]["points"]
    assert body["series"][0]["unit"] == "°C"
    metrics = client.get("/metrics")
    assert metrics.status_code == 200
    assert "home_readings_ingested_total" in metrics.text


def test_unknown_source_is_rejected(client: TestClient) -> None:
    response = _post(client, [Reading("garage", "temperature", 1, time.time())])
    assert response.status_code == 422
    missing = client.get("/api/readings", params={"device": "garage"})
    assert missing.status_code == 404


def test_non_finite_value_is_rejected(client: TestClient) -> None:
    response = client.post(
        "/api/readings",
        headers={TOKEN_HEADER: "test-token", "content-type": "application/json"},
        content=b'{"points":[{"device":"weather","metric":"temperature","value":NaN}]}',
    )
    assert response.status_code == 422


def test_minute_window_is_accepted(client: TestClient) -> None:
    now = time.time()
    assert _post(client, [Reading("weather", "temperature", 3.5, now)]).status_code == 200
    body = client.get(
        "/api/readings",
        params={"device": "weather", "metric": "temperature", "minutes": 1},
    ).json()
    assert body["minutes"] == 1
    assert body["series"][0]["points"][-1]["value"] == 3.5
    rejected = client.get("/api/readings", params={"device": "weather", "minutes": 0})
    assert rejected.status_code == 422


def test_long_series_is_thinned(client: TestClient) -> None:
    now = time.time()
    points = [Reading("weather", "temperature", float(index), now - 3000 + index) for index in range(800)]
    client.app.state.store.insert(points, now, 86_400)
    body = client.get(
        "/api/readings",
        params={"device": "weather", "metric": "temperature", "hours": 1},
    ).json()
    series = body["series"][0]["points"]
    assert len(series) <= 401
    assert series[-1]["value"] == 799


def test_status_ok_warning_and_critical(client: TestClient) -> None:
    calm = _calm_points()
    assert _post(client, calm).status_code == 200
    assert client.get("/api/status").json()["level"] == "ok"

    warning = [
        Reading(
            point.device,
            point.metric,
            205.0 if point.device == "panel" and point.metric == "voltage" else point.value,
            point.ts + 1,
        )
        for point in calm
    ]
    assert _post(client, warning).status_code == 200
    warned = client.get("/api/status").json()
    assert warned["level"] == "warning"
    panel = next(item for item in warned["devices"] if item["key"] == "panel")
    assert panel["level"] == "warning"

    leak = [Reading("leak", "leak", 1, calm[0].ts + 10)]
    assert _post(client, leak).status_code == 200
    assert client.get("/api/status").json()["level"] == "critical"


def test_status_offline_when_stale(client: TestClient) -> None:
    old = time.time() - 120
    assert _post(client, _calm_points(old)).status_code == 200
    body = client.get("/api/status").json()
    assert body["level"] == "offline"
    assert all(device["level"] == "offline" for device in body["devices"])


def test_devices_match_catalog(client: TestClient) -> None:
    payload = client.get("/api/devices").json()
    assert [item["key"] for item in payload] == [device.key for device in DEVICES]


def test_old_points_are_pruned(client: TestClient) -> None:
    store = client.app.state.store
    fresh = time.time()
    old = fresh - 90_000
    store.insert([Reading("weather", "temperature", 1, old)], old, 86_400)
    store.insert([Reading("weather", "temperature", 2, fresh)], fresh, 86_400)
    series = store.series("weather", "temperature", fresh - 100_000)
    assert series == [(fresh, 2.0)]


def test_voltage_thresholds() -> None:
    threshold = Threshold(warn_low=210, warn_high=240, crit_low=200, crit_high=250)
    assert classify(230, threshold) == "ok"
    assert classify(205, threshold) == "warning"
    assert classify(245, threshold) == "warning"
    assert classify(198, threshold) == "critical"
    assert classify(255, threshold) == "critical"
    assert classify(1, Threshold(crit_high=1)) == "critical"
    assert classify(86, Threshold(warn_high=80, crit_high=90)) == "warning"
    assert classify(93, Threshold(warn_high=80, crit_high=90)) == "critical"
