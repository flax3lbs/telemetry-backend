"""The /telemetry endpoints."""

import logging
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response

from app.repository import TelemetryRepository
from app.schemas import HealthStatus, Telemetry, TelemetryCreate

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/telemetry", tags=["telemetry"])


def get_repository(request: Request) -> TelemetryRepository:
    return request.app.state.repository


Repository = Annotated[TelemetryRepository, Depends(get_repository)]
# SQLite's largest integer; anything above it would raise an error.
MAX_INTEGER = 2**63 - 1
MAX_PAGE_SIZE = 1000
TelemetryId = Annotated[int, Path(ge=1, le=MAX_INTEGER)]


@router.get("")
def list_telemetry(
    repository: Repository,
    response: Response,
    satelliteId: Annotated[
        str | None, Query(description="Optional. Filter by satellite ID (exact match).")
    ] = None,
    status: Annotated[
        HealthStatus | None,
        Query(description="Optional. Filter by health status: healthy, warning or critical."),
    ] = None,
    limit: Annotated[
        int | None,
        Query(
            ge=1,
            le=MAX_PAGE_SIZE,
            description="Optional. Maximum number of entries to return. Omit to get every entry.",
        ),
    ] = None,
    offset: Annotated[
        int,
        Query(ge=0, le=MAX_INTEGER, description="Optional. Number of entries to skip."),
    ] = 0,
) -> list[Telemetry]:
    """Retrieve all telemetry, newest first.

    All query parameters are optional. Use `satelliteId` and `status` to filter, and
    `limit` and `offset` to paginate. They can be combined.

    The `X-Total-Count` response header holds the number of matching entries across all pages.
    """
    # The total goes in a header so the body stays a plain list, with or without paging.
    entries, total = repository.list(satelliteId, status, limit, offset)
    response.headers["X-Total-Count"] = str(total)
    logger.debug("Listed %d of %d matching entries", len(entries), total)
    return entries


@router.post("", status_code=201)
def add_telemetry(
    entry: TelemetryCreate, repository: Repository, response: Response
) -> Telemetry:
    """Add a telemetry entry."""
    created = repository.add(entry)
    # %r escapes line breaks, so a satellite ID can't fake extra log lines.
    logger.info(
        "Added entry %d for satellite %r (%s)", created.id, created.satelliteId, created.status
    )
    response.headers["Location"] = f"/telemetry/{created.id}"
    return created


@router.get("/{id}", responses={404: {"description": "Entry not found"}})
def get_telemetry(id: TelemetryId, repository: Repository) -> Telemetry:
    """Retrieve one telemetry entry."""
    entry = repository.get(id)
    if entry is None:
        raise HTTPException(404, f"Telemetry entry {id} not found")
    return entry


@router.delete("/{id}", status_code=204, responses={404: {"description": "Entry not found"}})
def delete_telemetry(id: TelemetryId, repository: Repository) -> None:
    """Delete one telemetry entry."""
    if not repository.delete(id):
        raise HTTPException(404, f"Telemetry entry {id} not found")
    logger.info("Deleted entry %d", id)
