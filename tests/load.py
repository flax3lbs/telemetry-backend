"""Load test: many simulated users add, read and delete entries at the same time.

Run from the backend folder with: python -m tests.load

It starts its own server with an empty database on a free port and stops it at the end,
so it never touches a server that is already running. pytest doesn't collect this file,
which keeps the normal test run quick.
"""

import argparse
import json
import os
import random
import socket
import subprocess
import sys
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from http.client import HTTPConnection
from pathlib import Path
from statistics import median, quantiles

BACKEND = Path(__file__).resolve().parent.parent
HOST = "127.0.0.1"
STATUSES = ("healthy", "warning", "critical")
START = datetime(2026, 1, 1, tzinfo=timezone.utc)
CONTESTED_ENTRIES = 100
PAGE_SIZE = 100


class User:
    """One simulated user, with its own connection and its own satellite.

    Nobody else writes to that satellite, so the user always knows exactly what the API
    should return for it, even while everyone else is making changes.
    """

    def __init__(self, port: int, number: int) -> None:
        self.connection = HTTPConnection(HOST, port, timeout=60)
        self.random = random.Random(number)  # seeded, so every run sends the same operations
        self.satellite = f"SAT-{number:03}"
        self.entries: dict[int, dict] = {}  # what the API should hold for this user
        self.added: list[int] = []  # every ID ever received, including deleted ones
        self.seconds: dict[str, list[float]] = defaultdict(list)

    def call(self, name: str, method: str, path: str, body: dict | None = None):
        """Send a request, record how long it took, and return the status and parsed body."""
        content = None if body is None else json.dumps(body)
        started = time.perf_counter()
        self.connection.request(method, path, content, {"Content-Type": "application/json"})
        response = self.connection.getresponse()
        data = response.read()
        self.seconds[name].append(time.perf_counter() - started)
        return response.status, json.loads(data) if data else None

    def add(self) -> None:
        moment = START + timedelta(seconds=self.random.randrange(10_000_000))
        entry = {
            "satelliteId": self.satellite,
            "timestamp": moment.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "altitude": round(self.random.uniform(200, 36_000), 3),
            "velocity": round(self.random.uniform(3, 8), 3),
            "status": self.random.choice(STATUSES),
        }
        status, created = self.call("Add", "POST", "/telemetry", entry)
        check(status == 201, f"add returned {status}")
        check(created == entry | {"id": created["id"]}, "add returned different data")
        self.added.append(created["id"])
        self.entries[created["id"]] = created

    def get(self) -> None:
        id = self.random.choice(list(self.entries))
        result = self.call("Get one", "GET", f"/telemetry/{id}")
        check(result == (200, self.entries[id]), f"entry {id} was missing or changed")

    def list_own(self) -> None:
        path = f"/telemetry?satelliteId={self.satellite}&limit={PAGE_SIZE}"
        result = self.call("List a page", "GET", path)
        expected = newest_first(self.entries.values())[:PAGE_SIZE]
        check(result == (200, expected), f"the list for {self.satellite} was wrong")

    def delete(self) -> None:
        id = self.random.choice(list(self.entries))
        status, _ = self.call("Delete", "DELETE", f"/telemetry/{id}")
        check(status == 204, f"deleting entry {id} returned {status}")
        del self.entries[id]
        status, _ = self.call("Get deleted", "GET", f"/telemetry/{id}")
        check(status == 404, f"entry {id} was still there after its deletion")

    def work(self, operations: int) -> None:
        for _ in range(operations):
            if not self.entries:
                self.add()
                continue
            actions = (self.add, self.get, self.list_own, self.delete)
            self.random.choices(actions, weights=(40, 30, 15, 15))[0]()


def check(condition: bool, problem: str) -> None:
    # Not an assert, because `python -O` skips those.
    if not condition:
        raise SystemExit(f"FAILED: {problem}")


def newest_first(entries) -> list[dict]:
    # Every timestamp here has the same format, so text order equals time order.
    return sorted(entries, key=lambda entry: (entry["timestamp"], entry["id"]), reverse=True)


@contextmanager
def running_server():
    """Start the API in its own process with an empty database, and yield its port."""
    with socket.socket() as unused:
        unused.bind((HOST, 0))
        port = unused.getsockname()[1]
    server = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app"]
        + ["--host", HOST, "--port", str(port), "--log-level", "warning"],
        cwd=BACKEND,
        # Without this, the API would print a line for every entry added or deleted.
        env=os.environ | {"LOG_LEVEL": "WARNING"},
    )
    try:
        deadline = time.monotonic() + 30
        while True:
            check(server.poll() is None, "the server stopped while starting")
            check(time.monotonic() < deadline, "the server didn't start within 30 seconds")
            try:
                socket.create_connection((HOST, port), timeout=1).close()
                break
            except OSError:
                time.sleep(0.1)
        yield port
    finally:
        server.terminate()
        server.wait()


def in_parallel(users: list[User], action) -> list:
    """Run action(user) for every user at the same time. The first failure is raised."""
    with ThreadPoolExecutor(len(users)) as pool:
        return list(pool.map(action, users))


def check_everything(users: list[User]) -> int:
    """Compare the whole database with what the users expect, and return its size."""
    ids = [id for user in users for id in user.added]
    check(len(ids) == len(set(ids)), "an ID was used twice")
    expected = newest_first(entry for user in users for entry in user.entries.values())
    result = users[0].call("List everything", "GET", "/telemetry")
    check(result == (200, expected), "the stored entries differ from what the users saved")
    return len(expected)


def check_contested_deletes(users: list[User]) -> None:
    """Everyone deletes the same entries at once. Each entry must have exactly one winner."""
    owner = users[0]
    for _ in range(CONTESTED_ENTRIES):
        owner.add()
    contested = owner.added[-CONTESTED_ENTRIES:]

    def delete_all(user: User) -> list[int]:
        return [user.call("Race", "DELETE", f"/telemetry/{id}")[0] for id in contested]

    # in_parallel gives one list of statuses per user. The inner zip regroups them per entry.
    for id, statuses in zip(contested, zip(*in_parallel(users, delete_all))):
        expected = [204] + [404] * (len(users) - 1)
        check(sorted(statuses) == expected, f"entry {id} wasn't deleted exactly once")
        del owner.entries[id]
    # The newest entries are gone, so an API that reused IDs would now give one out again.
    owner.add()


def print_mixed_results(users: list[User], elapsed: float) -> None:
    combined: dict[str, list[float]] = defaultdict(list)
    for user in users:
        for name, seconds in user.seconds.items():
            combined[name] += seconds
    total = sum(map(len, combined.values()))
    print(f"\n{total:,} requests in {elapsed:.1f} s: {total / elapsed:,.0f} per second\n")
    print(f"{'Request':<14}{'Count':>8}{'Median':>12}{'95% within':>14}{'Slowest':>12}")
    for name, seconds in sorted(combined.items()):
        # The last of the 19 cut points that split the times into 20 parts: 95% are below it.
        slow = quantiles(seconds, n=20)[-1] if len(seconds) > 1 else seconds[0]
        print(
            f"{name:<14}{len(seconds):>8,}{median(seconds) * 1000:>9.1f} ms"
            f"{slow * 1000:>11.1f} ms{max(seconds) * 1000:>9.1f} ms"
        )


def measure_list_growth(users: list[User], sizes: list[int]) -> None:
    """Time GET /telemetry, which the dashboard uses, as the number of entries grows."""
    print("\nHow listing slows down as entries grow (one request at a time, median of 5)\n")
    print(f"{'Entries':>8}{'Everything':>14}{f'First {PAGE_SIZE}':>14}")
    reader = users[0]
    for size in sizes:
        missing = size - sum(len(user.entries) for user in users)
        if missing < 0:
            continue
        shares = {user: missing // len(users) for user in users}
        shares[reader] += missing % len(users)
        in_parallel(users, lambda user: [user.add() for _ in range(shares[user])])

        times = []
        for name, path in (("all", "/telemetry"), ("page", f"/telemetry?limit={PAGE_SIZE}")):
            reader.seconds[name].clear()
            for _ in range(5):
                status, entries = reader.call(name, "GET", path)
                expected = size if name == "all" else min(size, PAGE_SIZE)
                check(status == 200 and len(entries) == expected, "the list was incomplete")
            times.append(median(reader.seconds[name]) * 1000)
        print(f"{size:>8,}{times[0]:>11.1f} ms{times[1]:>11.1f} ms")


def positive(text: str) -> int:
    number = int(text)
    if number < 1:
        raise ValueError
    return number


def main() -> None:
    parser = argparse.ArgumentParser(description="Load test the telemetry API.")
    parser.add_argument("--users", type=positive, default=20, help="default: 20")
    parser.add_argument(
        "--operations", type=positive, default=500, help="operations per user, default: 500"
    )
    options = parser.parse_args()

    with running_server() as port:
        users = [User(port, number) for number in range(1, options.users + 1)]
        print(f"{options.users} users, {options.operations} operations each")
        started = time.perf_counter()
        in_parallel(users, lambda user: user.work(options.operations))
        print_mixed_results(users, time.perf_counter() - started)

        check_everything(users)
        check_contested_deletes(users)
        remaining = check_everything(users)
        print(f"\nData check passed: all {remaining:,} remaining entries are correct, no ID was")
        print("reused, and entries that everyone deleted at once were deleted exactly once.")

        measure_list_growth(users, [5_000, 10_000, 20_000])


if __name__ == "__main__":
    main()
