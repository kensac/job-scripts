"""Smoke checks against a running e2e stack (e2e/run.sh starts it).

    E2E_API=http://127.0.0.1:18000 E2E_SERVICE_TOKEN=... python3 e2e/smoke.py

Talks to the api the way the trusted proxy in front of it does (api.auth):
the service token and the X-User-* headers, here for an administrator. It
checks that the api answers and refuses callers it should, that payloads go
to the filesystem store, then adds the fixture board as a source, has the
worker pull it, and reads the postings and their stored text back through the
api. Standard library only, so the CI runner needs nothing installed.
"""

from __future__ import annotations

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

API = os.environ.get("E2E_API", "http://127.0.0.1:18000").rstrip("/")
TOKEN = os.environ["E2E_SERVICE_TOKEN"]
SOURCE = "e2e-fixture-board"
# The fixture board, as the worker reaches it on the compose network.
LISTINGS_URL = "http://boards/api/jobs"
FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "boards", "jibe.json")
ADMIN = {
    "X-User-Sub": "e2e-admin",
    "X-User-Email": "e2e-admin@example.com",
    "X-User-Name": "E2E Admin",
    # The default administrators' group (api.admin_groups), which gets in
    # while signups are closed.
    "X-User-Groups": "jobtracker-admins",
}
MEMBER = {
    "X-User-Sub": "e2e-member",
    "X-User-Email": "e2e-member@example.com",
    "X-User-Name": "E2E Member",
    "X-User-Groups": "",
}


class Failed(Exception):
    pass


def call(
    method: str,
    path: str,
    *,
    user: dict[str, str] | None = ADMIN,
    token: str | None = TOKEN,
    body: Any = None,
) -> tuple[int, Any]:
    headers = {"Accept": "application/json", **(user or {})}
    if token is not None:
        headers["X-Service-Token"] = token
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    # API is the http address e2e/run.sh gives, never a URL from a response.
    request = urllib.request.Request(API + path, data=data, headers=headers, method=method)  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, exc.read()
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, raw.decode(errors="replace")


def expect(status: int, wanted: int, what: str, body: Any) -> None:
    if status != wanted:
        raise Failed(f"{what}: wanted {wanted}, got {status}: {body}")


def step(what: str) -> None:
    print(f"- {what}", flush=True)


def wait_for(what: str, seconds: float, probe) -> Any:
    """probe() until it returns something truthy, or fail after `seconds`."""
    deadline = time.monotonic() + seconds
    last: Any = None
    while time.monotonic() < deadline:
        last = probe()
        if last:
            return last
        time.sleep(3)
    raise Failed(f"timed out after {seconds:.0f}s waiting for {what}")


def check_health() -> None:
    step("the api answers /healthz")

    def healthy() -> bool:
        try:
            return call("GET", "/healthz", user=None, token=None)[0] == 200
        except OSError:
            return False

    wait_for("/healthz", 300, healthy)


def check_refusals() -> None:
    step("the api refuses a caller without the service token, and a non-admin")
    status, body = call("GET", "/v1/admin/storage", token=None)
    expect(status, 401, "no service token", body)
    status, body = call("GET", "/v1/admin/storage", token="not-the-token")  # noqa: S106
    expect(status, 401, "a wrong service token", body)
    # The first request on an empty instance, so the member gets in while
    # signups are closed and is refused for not being an admin.
    status, body = call("GET", "/v1/admin/storage", user=MEMBER)
    expect(status, 403, "a signed-in person who is not an admin", body)
    code = body.get("detail", {}).get("code") if isinstance(body, dict) else None
    if code != "FORBIDDEN":
        raise Failed(f"a non-admin: wanted FORBIDDEN, got {body}")


def check_storage() -> None:
    step("payloads go to the filesystem store on the data volume")
    status, body = call("GET", "/v1/admin/storage")
    expect(status, 200, "GET /v1/admin/storage", body)
    if body["kind"] != "filesystem" or body["problem"] is not None:
        raise Failed(f"storage is not a working filesystem store: {body}")
    if body["location"] != "directory /data/payloads" or body["shared"]:
        raise Failed(f"storage is not the compose file's /data/payloads: {body}")
    if [s["name"] for s in body["recorded"]] != [body["name"]]:
        raise Failed(f"the store in use is not the one recorded: {body}")


def add_source() -> None:
    step(f"an admin adds the fixture board as source {SOURCE}")
    status, body = call(
        "POST",
        "/v1/admin/sources",
        body={"name": SOURCE, "listings_url": LISTINGS_URL, "description": "e2e fixture"},
    )
    expect(status, 200, "POST /v1/admin/sources", body)
    if body["kind"] != "jibe" or not body["active"]:
        raise Failed(f"the source was not stored as an active jibe board: {body}")


def pull_source() -> dict[str, Any]:
    step("the worker claims the board's ingest and finishes it")
    status, body = call("POST", "/v1/admin/ingest", body={"sources": [SOURCE]})
    # 409: the worker's own schedule queued this board's pull first, which
    # proves the same thing.
    if status not in (200, 409):
        raise Failed(f"POST /v1/admin/ingest: {status}: {body}")

    def finished() -> dict[str, Any] | None:
        query = urllib.parse.urlencode({"kind": "ingest_source", "source": SOURCE})
        status, body = call("GET", f"/v1/admin/tasks?{query}")
        expect(status, 200, "GET /v1/admin/tasks", body)
        failed = [t for t in body["rows"] if t["status"] == "failed"]
        if failed:
            raise Failed(f"the ingest failed: {failed[0]['error']}")
        return next((t for t in body["rows"] if t["status"] == "done"), None)

    task = wait_for("the ingest to finish", 300, finished)
    if task["worker"] != "worker":
        raise Failed(f"the ingest was not run by the compose worker: {task}")
    return task


def check_pull(task: dict[str, Any], fixture: list[dict[str, Any]]) -> None:
    step("the pull read every fixture posting and stored each one's text")
    progress = task["progress"] or {}
    stored = progress.get("cached", 0) + progress.get("already_cached", 0)
    if progress.get("fetched") != len(fixture) or not progress.get("complete"):
        raise Failed(f"the pull did not read the whole board: {progress}")
    if progress.get("admitted") != len(fixture) or stored != len(fixture):
        raise Failed(f"the pull did not admit and store every posting: {progress}")


def check_postings(fixture: list[dict[str, Any]]) -> None:
    step("the postings read back through the api, with their stored text")
    query = urllib.parse.urlencode({"first": 50, "sources": SOURCE})
    status, body = call("GET", f"/v1/admin/jobs/catalog?{query}")
    expect(status, 200, "GET /v1/admin/jobs/catalog", body)
    got = {node["title"]: node for node in body["nodes"]}
    wanted = {job["title"] for job in fixture}
    if set(got) != wanted:
        raise Failed(f"the catalog lists {sorted(got)}, the board {sorted(wanted)}")
    for job in fixture:
        node = got[job["title"]]
        if node["company"] != job["hiring_organization"] or not node["available"]:
            raise Failed(f"posting stored wrong: {node}")
        status, detail = call("GET", f"/v1/user/jobs/{node['job_id']}/detail")
        expect(status, 200, f"GET /v1/user/jobs/{node['job_id']}/detail", detail)
        # The fixture names each posting in its text, so this is the text of
        # this posting, read back from the payload store.
        if f"Fixture posting {job['slug']}." not in (detail["content"] or ""):
            raise Failed(f"{job['slug']}: stored text not read back: {detail['content']!r}")


def main() -> int:
    with open(FIXTURE) as f:
        fixture = [job["data"] for job in json.load(f)["jobs"]]
    try:
        check_health()
        check_refusals()
        check_storage()
        add_source()
        task = pull_source()
        check_pull(task, fixture)
        check_postings(fixture)
    except Failed as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    print("smoke passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
