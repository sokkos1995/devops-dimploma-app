from collections.abc import Sequence

from prometheus_client import CONTENT_TYPE_LATEST, CollectorRegistry, Counter, Gauge, generate_latest

from app.catalog import Reading


class Telemetry:
    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        self._ingested = Counter(
            "home_readings_ingested_total",
            "Number of accepted sensor readings",
            registry=self.registry,
        )
        self._last = Gauge(
            "home_reading_value",
            "Last accepted reading",
            ["device", "metric"],
            registry=self.registry,
        )

    def observe(self, points: Sequence[Reading]) -> None:
        if not points:
            return
        self._ingested.inc(len(points))
        for point in points:
            self._last.labels(device=point.device, metric=point.metric).set(point.value)

    def payload(self) -> bytes:
        return generate_latest(self.registry)

    @property
    def media_type(self) -> str:
        return CONTENT_TYPE_LATEST
