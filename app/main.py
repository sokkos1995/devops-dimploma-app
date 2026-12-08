import asyncio
import logging
import math
import secrets
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, ConfigDict, Field

from app.catalog import DEVICES, DEVICES_BY_KEY, Metric, Reading, assemble_status
from app.settings import TOKEN_HEADER, Settings
from app.simulator import run_local
from app.store import Store
from app.telemetry import Telemetry

log = logging.getLogger("home")
_PACKAGE = Path(__file__).parent
templates = Jinja2Templates(directory=_PACKAGE / "templates")


class PointIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    device: str
    metric: str
    value: float
    ts: float | None = None


class ReadingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    points: list[PointIn] = Field(min_length=1, max_length=500)


@asynccontextmanager
async def _lifespan(application: FastAPI) -> AsyncIterator[None]:
    settings: Settings = application.state.settings
    store = Store(settings.data_dir / "home.db")
    application.state.store = store
    stop = asyncio.Event()
    task: asyncio.Task[None] | None = None
    if settings.simulator_enabled:
        task = asyncio.create_task(run_local(settings, store, application.state.telemetry, stop))
        log.info("simulator is running in the app process")
    yield
    stop.set()
    if task is not None:
        await task
    store.close()


def _thin(rows: list[tuple[float, float]], limit: int = 400) -> list[tuple[float, float]]:
    if len(rows) <= limit:
        return rows
    step = math.ceil(len(rows) / limit)
    thinned = rows[::step]
    if thinned[-1] != rows[-1]:
        thinned.append(rows[-1])
    return thinned


def _series(store: Store, device: str, metric: Metric, since: float) -> dict[str, object]:
    rows = _thin(store.series(device, metric.key, since))
    return {
        "metric": metric.key,
        "title": metric.title,
        "unit": metric.unit,
        "points": [{"ts": ts, "value": value} for ts, value in rows],
    }


def create_app(settings: Settings | None = None) -> FastAPI:
    current = settings if settings is not None else Settings.from_env()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    application = FastAPI(title="Умный дом", lifespan=_lifespan)
    application.state.settings = current
    application.state.telemetry = Telemetry()
    application.mount("/static", StaticFiles(directory=_PACKAGE / "static"), name="static")

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/metrics")
    def metrics(request: Request) -> Response:
        telemetry: Telemetry = request.app.state.telemetry
        return Response(content=telemetry.payload(), media_type=telemetry.media_type)

    @application.get("/")
    def charts(request: Request) -> Response:
        return templates.TemplateResponse(request, "charts.html", {"page": "charts"})

    @application.get("/status")
    def status_page(request: Request) -> Response:
        return templates.TemplateResponse(request, "status.html", {"page": "status"})

    @application.get("/api/devices")
    def devices() -> list[dict[str, object]]:
        return [
            {
                "key": device.key,
                "title": device.title,
                "place": device.place,
                "metrics": [
                    {"key": metric.key, "title": metric.title, "unit": metric.unit}
                    for metric in device.metrics
                ],
            }
            for device in DEVICES
        ]

    @application.get("/api/readings")
    def readings(
        request: Request,
        device: str,
        metric: str | None = None,
        minutes: float | None = Query(default=None, ge=1, le=24 * 60),
        hours: float | None = Query(default=None, ge=0.1, le=24),
    ) -> dict[str, object]:
        if device not in DEVICES_BY_KEY:
            raise HTTPException(status_code=404, detail="источник не найден")
        source = DEVICES_BY_KEY[device]
        if metric is None:
            chosen = list(source.metrics)
        else:
            found = source.metric(metric)
            if found is None:
                raise HTTPException(status_code=404, detail="метрика не найдена")
            chosen = [found]
        if minutes is not None:
            span_minutes = minutes
        elif hours is not None:
            span_minutes = hours * 60
        else:
            span_minutes = 6 * 60
        store: Store = request.app.state.store
        since = time.time() - span_minutes * 60
        return {
            "device": source.key,
            "title": source.title,
            "minutes": span_minutes,
            "hours": span_minutes / 60,
            "series": [_series(store, source.key, item, since) for item in chosen],
        }

    @application.get("/api/status")
    def status_api(request: Request) -> dict[str, object]:
        settings: Settings = request.app.state.settings
        store: Store = request.app.state.store
        return assemble_status(
            store.latest(),
            now=time.time(),
            stale_seconds=settings.stale_seconds,
        )

    @application.post("/api/readings")
    def ingest(body: ReadingsIn, request: Request) -> dict[str, int]:
        settings: Settings = request.app.state.settings
        provided = request.headers.get(TOKEN_HEADER, "")
        expected = settings.simulator_token
        if provided == "" or not secrets.compare_digest(provided, expected):
            raise HTTPException(status_code=401, detail="неверный токен")
        now = time.time()
        cleaned: list[Reading] = []
        for point in body.points:
            if point.device not in DEVICES_BY_KEY:
                raise HTTPException(status_code=422, detail=f"неизвестный источник: {point.device}")
            source = DEVICES_BY_KEY[point.device]
            if source.metric(point.metric) is None:
                raise HTTPException(status_code=422, detail=f"неизвестная метрика: {point.metric}")
            if not math.isfinite(point.value):
                raise HTTPException(status_code=422, detail="значение должно быть конечным числом")
            ts = now if point.ts is None else point.ts
            if not math.isfinite(ts):
                raise HTTPException(status_code=422, detail="время должно быть конечным числом")
            cleaned.append(Reading(device=point.device, metric=point.metric, value=point.value, ts=ts))
        store: Store = request.app.state.store
        store.insert(cleaned, now, settings.retention_seconds)
        telemetry: Telemetry = request.app.state.telemetry
        telemetry.observe(cleaned)
        return {"accepted": len(cleaned)}

    return application


app = create_app()
