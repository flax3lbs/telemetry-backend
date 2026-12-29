import pytest
from fastapi.testclient import TestClient

from app.main import create_app

VALID = {
    "satelliteId": "SAT-001",
    "timestamp": "2026-01-31T12:00:00Z",
    "altitude": 550,
    "velocity": 7.6,
    "status": "healthy",
}


@pytest.fixture
def client():
    return TestClient(create_app())


def add(client, **changes):
    response = client.post("/telemetry", json=VALID | changes)
    assert response.status_code == 201, response.text
    return response.json()


def test_list_is_empty_at_first(client):
    response = client.get("/telemetry")
    assert (response.status_code, response.json()) == (200, [])


def test_add_then_get(client):
    response = client.post("/telemetry", json=VALID)
    assert response.status_code == 201
    created = response.json()
    assert created == VALID | {"id": 1}
    assert client.get(response.headers["Location"]).json() == created


def test_list_filters(client):
    a = add(client)
    b = add(client, status="critical")
    c = add(client, satelliteId="SAT-002", status="critical")

    def ids(**params):
        return {entry["id"] for entry in client.get("/telemetry", params=params).json()}

    assert ids() == {a["id"], b["id"], c["id"]}
    assert ids(satelliteId="SAT-001") == {a["id"], b["id"]}
    assert ids(status="critical") == {b["id"], c["id"]}
    assert ids(satelliteId="SAT-001", status="critical") == {b["id"]}
    assert ids(satelliteId="NOPE") == set()
    assert ids(satelliteId="' OR 1=1 --") == set()


def test_list_is_newest_first(client):
    add(client, timestamp="2026-01-31T12:00:00Z")
    add(client, timestamp="2026-01-31T12:00:00.5Z")
    add(client, timestamp="2026-01-31T13:00:00+02:00")  # 11:00 UTC, so the oldest
    assert [entry["id"] for entry in client.get("/telemetry").json()] == [2, 1, 3]


def test_pagination(client):
    for _ in range(5):
        add(client)  # equal timestamps, so this also checks that the order is stable

    def page(**params):
        response = client.get("/telemetry", params=params)
        assert response.headers["X-Total-Count"] == "5"
        return [entry["id"] for entry in response.json()]

    assert page() == [5, 4, 3, 2, 1]
    assert page(limit=2) == [5, 4]
    assert page(limit=2, offset=2) == [3, 2]
    assert page(limit=2, offset=4) == [1]
    assert page(limit=2, offset=99) == []
    assert page(offset=3) == [2, 1]


def test_pagination_counts_only_filtered_entries(client):
    for status in ("healthy", "critical", "healthy", "healthy"):
        add(client, status=status)
    response = client.get("/telemetry", params={"status": "healthy", "limit": 2, "offset": 1})
    assert [entry["id"] for entry in response.json()] == [3, 1]
    assert response.headers["X-Total-Count"] == "3"


@pytest.mark.parametrize(
    "params",
    [
        {"limit": 0},
        {"limit": -1},
        {"limit": 1001},
        {"limit": "ten"},
        {"offset": -1},
        {"offset": "ten"},
        {"offset": 2**63},  # one above SQLite's largest integer
    ],
)
def test_rejects_invalid_pagination(client, params):
    response = client.get("/telemetry", params=params)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["query", *params]


def test_delete(client):
    first = add(client)
    assert client.delete(f"/telemetry/{first['id']}").status_code == 204
    assert client.get(f"/telemetry/{first['id']}").status_code == 404
    assert client.delete(f"/telemetry/{first['id']}").status_code == 404
    assert add(client)["id"] != first["id"]  # a deleted entry's ID is never reused


@pytest.mark.parametrize(
    ("sent", "stored"),
    [
        ("2026-01-31T12:00:00", "2026-01-31T12:00:00Z"),  # no offset means UTC
        ("2026-01-31T12:00:00+02:00", "2026-01-31T10:00:00Z"),
        ("20260131T120000Z", "2026-01-31T12:00:00Z"),
    ],
)
def test_timestamps_are_normalised_to_utc(client, sent, stored):
    assert add(client, timestamp=sent)["timestamp"] == stored


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("satelliteId", ""),
        ("satelliteId", "   "),
        ("satelliteId", 42),
        ("timestamp", "yesterday"),
        ("timestamp", "2026-02-30T12:00:00Z"),
        ("timestamp", "2026-01-31"),
        ("timestamp", "2026-01-31 12:00:00"),
        ("timestamp", "0001-01-01T00:00:00+14:00"),  # overflows when converted to UTC
        ("timestamp", 1769860800),
        ("altitude", 0),
        ("altitude", -1),
        ("altitude", "550"),
        ("altitude", True),
        ("velocity", 0),
        ("velocity", -7.6),
        ("velocity", None),
        ("status", "on fire"),
        ("status", "HEALTHY"),
    ],
)
def test_rejects_invalid_field(client, field, value):
    response = client.post("/telemetry", json=VALID | {field: value})
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]
    assert client.get("/telemetry").json() == []


@pytest.mark.parametrize("field", VALID)
def test_rejects_missing_field(client, field):
    body = {key: value for key, value in VALID.items() if key != field}
    response = client.post("/telemetry", json=body)
    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", field]


# 1e999 and the 401-digit number are too large for a float: they must not be stored as infinity.
@pytest.mark.parametrize("number", ["NaN", "Infinity", "1e999", "1" + "0" * 400])
def test_rejects_non_finite_numbers(client, number):
    body = (
        '{"satelliteId": "SAT-001", "timestamp": "2026-01-31T12:00:00Z",'
        f' "altitude": {number}, "velocity": 7.6, "status": "healthy"}}'
    )
    response = client.post(
        "/telemetry", content=body, headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422


def test_validation_errors_leave_out_the_rejected_value(client):
    response = client.post("/telemetry", json=VALID | {"status": "REJECTED-VALUE"})
    assert response.status_code == 422
    assert "REJECTED-VALUE" not in response.text
    # FastAPI's default error would also have an "input" key holding the value.
    assert [set(item) for item in response.json()["detail"]] == [{"type", "loc", "msg"}]


def test_rejects_malformed_json(client):
    response = client.post(
        "/telemetry", content="{oops", headers={"Content-Type": "application/json"}
    )
    assert response.status_code == 422


def test_rejects_unknown_status_filter(client):
    assert client.get("/telemetry", params={"status": "nope"}).status_code == 422


@pytest.mark.parametrize("method", ["GET", "DELETE"])
@pytest.mark.parametrize(
    ("id", "expected"), [("999", 404), ("abc", 422), ("0", 422), (str(2**63), 422)]
)  # 2**63 is one above SQLite's largest integer
def test_bad_ids(client, method, id, expected):
    assert client.request(method, f"/telemetry/{id}").status_code == expected


def test_local_dashboard_may_call_the_api(client):
    response = client.get("/telemetry", headers={"Origin": "http://localhost:5173"})
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"
    assert response.headers["access-control-expose-headers"] == "X-Total-Count"


def test_logs_changes_and_rejections(client, caplog):
    caplog.set_level("INFO", logger="app")  # whatever LOG_LEVEL is set to
    entry = add(client, satelliteId="SAT-1\nFAKE LINE")
    client.delete(f"/telemetry/{entry['id']}")
    client.post("/telemetry", json=VALID | {"altitude": -987})

    messages = [r.getMessage() for r in caplog.records if r.name.startswith("app.")]
    assert messages == [
        "Added entry 1 for satellite 'SAT-1\\nFAKE LINE' (healthy)",
        "Deleted entry 1",
        "Rejected POST '/telemetry': body.altitude: Input should be greater than 0",
    ]
