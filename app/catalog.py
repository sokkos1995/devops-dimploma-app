from dataclasses import dataclass

LEVEL_RANK = {"ok": 0, "warning": 1, "critical": 2, "offline": 3}


@dataclass(frozen=True, slots=True)
class Threshold:
    warn_low: float | None = None
    warn_high: float | None = None
    crit_low: float | None = None
    crit_high: float | None = None


@dataclass(frozen=True, slots=True)
class Metric:
    key: str
    title: str
    unit: str
    threshold: Threshold | None = None


@dataclass(frozen=True, slots=True)
class Device:
    key: str
    title: str
    place: str
    metrics: tuple[Metric, ...]

    def metric(self, key: str) -> Metric | None:
        for item in self.metrics:
            if item.key == key:
                return item
        return None


@dataclass(frozen=True, slots=True)
class Reading:
    device: str
    metric: str
    value: float
    ts: float


DEVICES: tuple[Device, ...] = (
    Device(
        key="weather",
        title="Метеостанция",
        place="Улица",
        metrics=(
            Metric("temperature", "Температура", "°C"),
            Metric("humidity", "Влажность", "%"),
            Metric("pressure", "Давление", "мм рт. ст."),
            Metric("wind_speed", "Ветер", "м/с"),
        ),
    ),
    Device(
        key="panel",
        title="Электрощит",
        place="Щитовая",
        metrics=(
            Metric(
                "voltage",
                "Напряжение",
                "В",
                Threshold(warn_low=210, warn_high=240, crit_low=200, crit_high=250),
            ),
            Metric("current", "Ток", "А"),
            Metric("power", "Мощность", "Вт"),
        ),
    ),
    Device(
        key="boiler",
        title="Котёл",
        place="Котельная",
        metrics=(
            Metric("supply_temp", "Подача", "°C", Threshold(warn_high=80, crit_high=90)),
            Metric("return_temp", "Обратка", "°C"),
            Metric("pressure", "Давление", "бар"),
        ),
    ),
    Device(
        key="climate",
        title="Климат гостиной",
        place="Гостиная",
        metrics=(
            Metric("temperature", "Температура", "°C"),
            Metric("humidity", "Влажность", "%"),
            Metric("co2", "CO₂", "ppm"),
        ),
    ),
    Device(
        key="leak",
        title="Датчик протечки",
        place="Кухня",
        metrics=(Metric("leak", "Протечка", "", Threshold(crit_high=1)),),
    ),
)

DEVICES_BY_KEY: dict[str, Device] = {device.key: device for device in DEVICES}


def classify(value: float, threshold: Threshold | None) -> str:
    if threshold is None:
        return "ok"
    if threshold.crit_low is not None and value <= threshold.crit_low:
        return "critical"
    if threshold.crit_high is not None and value >= threshold.crit_high:
        return "critical"
    if threshold.warn_low is not None and value <= threshold.warn_low:
        return "warning"
    if threshold.warn_high is not None and value >= threshold.warn_high:
        return "warning"
    return "ok"


def house_level(levels: list[str]) -> str:
    """Авария важнее тишины: нет связи не скрывает критичное показание."""
    if "critical" in levels:
        return "critical"
    if "warning" in levels:
        return "warning"
    if "offline" in levels or not levels:
        return "offline"
    return "ok"


def assemble_status(
    latest: list[Reading],
    *,
    now: float,
    stale_seconds: float,
) -> dict[str, object]:
    by_key = {(item.device, item.metric): item for item in latest}
    devices: list[dict[str, object]] = []
    device_levels: list[str] = []
    for device in DEVICES:
        metrics_out: list[dict[str, object]] = []
        levels: list[str] = []
        updated_at: float | None = None
        for metric in device.metrics:
            reading = by_key.get((device.key, metric.key))
            if reading is None or now - reading.ts > stale_seconds:
                level = "offline"
                value = None if reading is None else reading.value
                ts = None if reading is None else reading.ts
            else:
                level = classify(reading.value, metric.threshold)
                value = reading.value
                ts = reading.ts
            if ts is not None and (updated_at is None or ts > updated_at):
                updated_at = ts
            levels.append(level)
            metrics_out.append(
                {
                    "key": metric.key,
                    "title": metric.title,
                    "unit": metric.unit,
                    "value": value,
                    "level": level,
                    "ts": ts,
                }
            )
        device_level = house_level(levels)
        device_levels.append(device_level)
        devices.append(
            {
                "key": device.key,
                "title": device.title,
                "place": device.place,
                "level": device_level,
                "updated_at": updated_at,
                "metrics": metrics_out,
            }
        )
    return {"level": house_level(device_levels), "now": now, "devices": devices}
