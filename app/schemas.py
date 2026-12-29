"""Request and response models, including all input validation."""

from datetime import datetime, timezone
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field, StringConstraints


class HealthStatus(StrEnum):
    """Allowed health statuses.

    ASSUMPTION: the brief only gives "healthy" and "critical" as examples.
    "warning" is our addition, for a satellite that is degraded but not failing.
    """

    HEALTHY = "healthy"
    WARNING = "warning"
    CRITICAL = "critical"


def parse_iso_datetime(value: object) -> datetime:
    """Parse an ISO 8601 datetime and normalise it to UTC.

    Pydantic's own datetime type is too lenient for the brief: it also accepts
    Unix timestamps and bare dates, so we parse the string ourselves.
    """
    if isinstance(value, datetime):  # already parsed: add() in repository.py passes one
        return value
    message = "must be a valid ISO 8601 datetime, e.g. 2026-01-31T12:00:00Z"
    # fromisoformat() allows bare dates and any separator; requiring "T" rules those out.
    if not isinstance(value, str) or "T" not in value:
        raise ValueError(message)
    try:
        parsed = datetime.fromisoformat(value)
        # ASSUMPTION: a timestamp without an offset is UTC, the usual ground-segment convention.
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=timezone.utc)
        return parsed.astimezone(timezone.utc)
    except (ValueError, OverflowError) as error:
        raise ValueError(message) from error


# strict=True rejects numbers sent as strings ("550") and booleans.
PositiveNumber = Annotated[float, Field(gt=0, strict=True, allow_inf_nan=False)]


class TelemetryCreate(BaseModel):
    """Body of POST /telemetry. Field names are camelCase to match the brief's JSON."""

    satelliteId: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ] = Field(examples=["SAT-001"])
    timestamp: Annotated[datetime, BeforeValidator(parse_iso_datetime)] = Field(
        examples=["2026-01-31T12:00:00Z"]
    )
    # ASSUMPTION: the brief gives no units, so we use kilometres and kilometres per second.
    altitude: PositiveNumber = Field(description="Altitude in km", examples=[550.0])
    velocity: PositiveNumber = Field(description="Velocity in km/s", examples=[7.6])
    status: HealthStatus


class Telemetry(TelemetryCreate):
    """A stored telemetry entry."""

    id: int
