# Satellite Telemetry API

A REST API for storing and querying satellite telemetry, built with Python, FastAPI and in-memory SQLite.

## Run it

Requires Python 3.11 or newer.

```sh
python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
uvicorn app.main:app --reload
```

The API runs at http://localhost:8000, with interactive documentation at http://localhost:8000/docs.

## Run it with Docker

This needs only Docker, not Python. Run these from this folder:

```sh
docker build -t telemetry-api .
docker run --rm -p 8000:8000 telemetry-api
```

The API is at the same address, http://localhost:8000. Press Ctrl+C to stop it. If port 8000 is already in use, pick another one, for example `-p 8080:8000` for http://localhost:8080.

## Endpoints

| Method and path | Purpose | Success | Errors |
| --- | --- | --- | --- |
| `GET /telemetry` | List entries, newest first. Optional `satelliteId` and `status` filters, which combine. Optional `limit` and `offset` for pagination. | 200 | 422 |
| `POST /telemetry` | Add an entry | 201 | 422 |
| `GET /telemetry/:id` | Get one entry | 200 | 404, 422 |
| `DELETE /telemetry/:id` | Delete one entry | 204 | 404, 422 |

```sh
curl -X POST http://localhost:8000/telemetry \
  -H 'Content-Type: application/json' \
  -d '{"satelliteId":"SAT-001","timestamp":"2026-01-31T12:00:00Z","altitude":550,"velocity":7.6,"status":"healthy"}'

curl 'http://localhost:8000/telemetry?satelliteId=SAT-001&status=healthy'
curl http://localhost:8000/telemetry/1
curl -X DELETE http://localhost:8000/telemetry/1
```

### Pagination

`limit` is the page size (1 to 1000) and `offset` is the number of entries to skip. Both work with the filters.

```sh
curl -i 'http://localhost:8000/telemetry?limit=20&offset=20'   # page 2, with 20 entries per page
```

The `X-Total-Count` response header holds the number of matching entries across all pages. Without `limit`, every matching entry is returned.

### Errors

Invalid input returns 422 with a `detail` list. Each item names the field in `loc` and the problem in `msg`.

## Logging

The API prints its log to the terminal, next to Uvicorn's own line for each request:

```
2026-01-31 12:00:00,123 INFO app.routes: Added entry 1 for satellite 'SAT-001' (healthy)
2026-01-31 12:00:05,456 WARNING app.main: Rejected POST '/telemetry': body.altitude: Input should be greater than 0
```

It logs each entry added or deleted (`INFO`), and each invalid request with the reason (`WARNING`). Set `LOG_LEVEL` to see more or less. `DEBUG` also logs how many entries each list request returned:

```sh
LOG_LEVEL=DEBUG uvicorn app.main:app --reload
docker run --rm -p 8000:8000 -e LOG_LEVEL=DEBUG telemetry-api
```

## Test it

With the virtual environment active, run from this folder:

```sh
python -m pytest                      # run every test
python -m pytest -v                   # list each test by name
python -m pytest -v -k rejects        # only the tests that reject invalid input
python -m pytest -v -k pagination     # only the pagination tests
```

Or run them in Docker:

```sh
docker run --rm telemetry-api python -m pytest
```

The server does not need to be running. Each test uses its own empty in-memory database.

### Load test

This is separate from the tests above, because it takes up to a minute:

```sh
python -m tests.load                              # 20 users, 500 operations each
python -m tests.load --users 50 --operations 200  # or choose your own
```

It simulates many users adding, reading and deleting entries at the same time, then reports the speed of each request. It also checks that every response was correct, that no entry was lost or changed, that no ID was reused, and that an entry several users delete at once is deleted exactly once. It stops with `FAILED` and the reason if any check fails.

It starts its own server with an empty database, so it never touches one that is already running. The users and the server share one computer, so the speeds are only a rough guide.

The last table shows how `GET /telemetry` slows down as entries grow, with and without `limit`.

## Approach

- `app/schemas.py` holds the data model and all validation.
- `app/repository.py` holds all SQL. Moving to another database would only change this file.
- `app/routes.py` holds the endpoints.
- `app/main.py` puts the application together.

Data is lost when the server restarts, which the brief allows. Run a single worker process, because each process has its own in-memory database.

## Assumptions

The brief leaves these open:

- **Units:** altitude is in kilometres and velocity in kilometres per second.
- **Status values:** `healthy`, `warning` and `critical`. The brief names only the first and last as examples. Anything else is rejected.
- **Timestamps:** both a date and a time are required. A timestamp without a UTC offset is read as UTC, and all timestamps are returned in UTC.
- **Zero** is not a positive number, so an altitude or velocity of 0 is rejected.
- **IDs** are integers assigned by the server and are never reused.
- **Browser access** is allowed from any localhost port, so a dashboard can call the API during development.
