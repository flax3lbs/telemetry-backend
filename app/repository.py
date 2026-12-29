"""Storage for telemetry entries. All SQL lives in this file."""

import sqlite3
from threading import Lock

from app.schemas import HealthStatus, Telemetry, TelemetryCreate

# AUTOINCREMENT guarantees that the ID of a deleted entry is never reused.
SCHEMA = """
CREATE TABLE telemetry (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    satelliteId TEXT NOT NULL,
    timestamp   TEXT NOT NULL,
    altitude    REAL NOT NULL,
    velocity    REAL NOT NULL,
    status      TEXT NOT NULL
)
"""


class TelemetryRepository:
    """In-memory SQLite store. Data lasts as long as the process does."""

    def __init__(self) -> None:
        # Each ":memory:" connection is its own database, so every request must share
        # this one. FastAPI runs handlers in several threads, hence the lock.
        self._connection = sqlite3.connect(":memory:", check_same_thread=False)
        self._connection.row_factory = sqlite3.Row
        self._connection.execute(SCHEMA)
        self._lock = Lock()

    def list(
        self,
        satellite_id: str | None = None,
        status: HealthStatus | None = None,
        limit: int | None = None,
        offset: int = 0,
    ) -> tuple[list[Telemetry], int]:
        """Return one page of matching entries, newest first, and the total match count.

        Filters combine with AND. Without a limit, every entry after the offset is returned.
        """
        conditions: list[str] = []
        parameters: list[str] = []
        if satellite_id is not None:
            conditions.append("satelliteId = ?")
            parameters.append(satellite_id)
        if status is not None:
            conditions.append("status = ?")
            parameters.append(status.value)
        # The f-strings below only insert this fixed text. Values are always passed as
        # parameters, so user input never becomes part of the SQL.
        where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
        with self._lock:
            # Both queries run under one lock, so the total always matches the page.
            total = self._connection.execute(
                f"SELECT COUNT(*) FROM telemetry {where}", parameters
            ).fetchone()[0]
            # Sorting by id as well keeps the order stable between pages when timestamps tie.
            rows = self._connection.execute(
                f"SELECT * FROM telemetry {where} ORDER BY timestamp DESC, id DESC"
                " LIMIT ? OFFSET ?",
                # SQLite reads a negative limit as "no limit".
                [*parameters, -1 if limit is None else limit, offset],
            ).fetchall()
        return [_to_telemetry(row) for row in rows], total

    def get(self, telemetry_id: int) -> Telemetry | None:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM telemetry WHERE id = ?", (telemetry_id,)
            ).fetchone()
        return _to_telemetry(row) if row else None

    def add(self, entry: TelemetryCreate) -> Telemetry:
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "INSERT INTO telemetry (satelliteId, timestamp, altitude, velocity, status)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    entry.satelliteId,
                    # Always UTC with a fixed width, so text order equals time order.
                    entry.timestamp.isoformat(timespec="microseconds"),
                    entry.altitude,
                    entry.velocity,
                    entry.status.value,
                ),
            )
        return Telemetry(id=cursor.lastrowid, **entry.model_dump())

    def delete(self, telemetry_id: int) -> bool:
        """Delete an entry. Returns False if it did not exist."""
        with self._lock, self._connection:
            cursor = self._connection.execute(
                "DELETE FROM telemetry WHERE id = ?", (telemetry_id,)
            )
        return cursor.rowcount > 0


def _to_telemetry(row: sqlite3.Row) -> Telemetry:
    return Telemetry(**dict(row))
