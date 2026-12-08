import sqlite3
import threading
from collections.abc import Sequence
from pathlib import Path

from app.catalog import Reading


class Store:
    def __init__(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._lock = threading.Lock()
        self._last_prune = 0.0
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute(
                """
                CREATE TABLE IF NOT EXISTS readings (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ts REAL NOT NULL,
                    device TEXT NOT NULL,
                    metric TEXT NOT NULL,
                    value REAL NOT NULL
                )
                """
            )
            self._conn.execute(
                """
                CREATE INDEX IF NOT EXISTS idx_readings_lookup
                ON readings (device, metric, ts)
                """
            )
            self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def insert(self, points: Sequence[Reading], now: float, retention_seconds: float) -> None:
        if not points:
            return
        rows = [(point.ts, point.device, point.metric, point.value) for point in points]
        with self._lock:
            self._conn.executemany(
                "INSERT INTO readings (ts, device, metric, value) VALUES (?, ?, ?, ?)",
                rows,
            )
            if now - self._last_prune >= 60:
                self._conn.execute(
                    "DELETE FROM readings WHERE ts < ?",
                    (now - retention_seconds,),
                )
                self._last_prune = now
            self._conn.commit()

    def series(self, device: str, metric: str, since: float) -> list[tuple[float, float]]:
        with self._lock:
            cursor = self._conn.execute(
                """
                SELECT ts, value FROM readings
                WHERE device = ? AND metric = ? AND ts >= ?
                ORDER BY ts ASC
                """,
                (device, metric, since),
            )
            return [(float(row[0]), float(row[1])) for row in cursor]

    def latest(self) -> list[Reading]:
        with self._lock:
            cursor = self._conn.execute(
                """
                SELECT r.device, r.metric, r.ts, r.value
                FROM readings AS r
                JOIN (
                    SELECT device, metric, MAX(ts) AS ts
                    FROM readings
                    GROUP BY device, metric
                ) AS newest
                  ON newest.device = r.device
                 AND newest.metric = r.metric
                 AND newest.ts = r.ts
                """
            )
            return [
                Reading(
                    device=str(row[0]),
                    metric=str(row[1]),
                    ts=float(row[2]),
                    value=float(row[3]),
                )
                for row in cursor
            ]
