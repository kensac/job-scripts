"""Copy every payload between the directory store and an S3-compatible
bucket, so an instance that started on one machine can grow into a fleet
(to-s3), or come back to one (to-directory).

    python -m api.payload_moves to-s3          # copy; run as often as you like
    python -m api.payload_moves to-s3 --finish # last pass, then record the move

Both stores are named by the environment the processes use: the directory by
JOBTRACKER_DATA_DIR, the bucket by JOBTRACKER_S3_*. A copy is resumable: an
object already in the target at its size is skipped, so a run that stops
part way is finished by running it again. Every object copied is checked
against the digest its key names, then read back from the target.

The copy can run while the instance runs, to move the bulk. Processes keep
writing to the source until they are restarted on the target, so the last
pass, --finish, runs with the api and every worker stopped: it copies what
is left and records the move (core.payloads.stores.record_move). From then
on references naming the source are read from the target, and a process
started on the source is refused. Then configure every process with the
target (set or unset JOBTRACKER_S3_BUCKET) and start them. Nothing is
deleted from the source; remove it once the instance runs on the target.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
from concurrent.futures import ThreadPoolExecutor

from core.payloads import backends, stores
from core.payloads.backends import MAX_CONNECTIONS, Objects

logger = logging.getLogger(__name__)

# The digest every key names: payloads/v2|v3/sha256/<hex>.json and
# uploads/v1/<upload>/<index>/<hex>.
_DIGEST = re.compile(r"(?:^payloads/v[23]/sha256/([0-9a-f]{64})\.json|/([0-9a-f]{64}))$")


class CopyFailed(RuntimeError):
    pass


def _copy_one(source: Objects, target: Objects, key: str, size: int) -> None:
    match = _DIGEST.search(key)
    if match is None:
        raise CopyFailed(f"{key}: not a payload key")
    digest = match.group(1) or match.group(2)
    raw = source.read(key, size + 1)
    if len(raw) != size or hashlib.sha256(raw).hexdigest() != digest:
        raise CopyFailed(f"{key}: the source's bytes do not match the digest their key names")
    content_type = "application/json" if key.endswith(".json") else "application/octet-stream"
    target.put(key, raw, content_type)
    if target.read(key, size + 1) != raw:
        raise CopyFailed(f"{key}: read back from the target differs")


def copy(source: Objects, target: Objects, workers: int = MAX_CONNECTIONS) -> dict[str, int]:
    """Copy every object of `source` that `target` lacks at its size."""
    present = dict(target.inventory())
    wanted = [(key, size) for key, size in source.inventory() if present.get(key) != size]
    failed: list[str] = []

    def one(item: tuple[str, int]) -> None:
        try:
            _copy_one(source, target, *item)
        except Exception as exc:
            logger.exception("Payload copy failed for %s", item[0])
            failed.append(f"{item[0]}: {exc}")

    with ThreadPoolExecutor(max_workers=workers) as executor:
        list(executor.map(one, wanted))
    if failed:
        raise CopyFailed(f"{len(failed)} objects did not copy; the first: {failed[0]}")
    return {"copied": len(wanted), "already_there": len(present)}


def running_workers() -> list[str]:
    """Workers that reported in the last two heartbeats (api.worker reports
    every HEARTBEAT_SECONDS, 60 s), so one that may still write payloads.
    The api reports nowhere, so stopping it is on the person running this."""
    from api import db

    rows = db.query(
        "SELECT name FROM worker_status WHERE last_seen > now() - interval '2 minutes' "
        "ORDER BY name"
    )
    return [r["name"] for r in rows]


def move(source: Objects, target: Objects, finish: bool) -> dict[str, int | str]:
    if source.bucket == target.bucket:
        raise CopyFailed("the source and the target are the same store")
    if finish and (running := running_workers()):
        raise CopyFailed(
            f"workers {', '.join(running)} reported in the last two minutes: stop the api "
            "and every worker, wait two minutes, then run --finish"
        )
    result: dict[str, int | str] = {"source": source.describe(), "target": target.describe()}
    result |= copy(source, target)
    if finish:
        # Whatever was written while the pass above ran.
        result["copied"] = int(result["copied"]) + copy(source, target)["copied"]
        stores.record_move(source, target)
        result["recorded"] = f"{source.bucket} moved into {target.bucket}"
    return result


def main() -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("direction", choices=("to-s3", "to-directory"))
    parser.add_argument(
        "--finish",
        action="store_true",
        help="with the api and every worker stopped: copy what is left and record the move",
    )
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO)
    from core.pool import pool

    try:
        directory, bucket = backends.directory_from_env(), backends.s3_from_env()
        source, target = (directory, bucket) if args.direction == "to-s3" else (bucket, directory)
        print(json.dumps(move(source, target, args.finish)))
        return 0
    except (ValueError, CopyFailed) as exc:
        print(json.dumps({"error": str(exc)}))
        return 1
    finally:
        pool.close()


if __name__ == "__main__":
    raise SystemExit(main())
