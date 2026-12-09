"""Where a payload store keeps its objects: an S3-compatible bucket, or a
directory on this host.

Both hold the same keys with the same bytes, so a store can be copied from
one to the other object for object (api.payload_moves). Which one a process
uses is chosen once, from its environment, by `from_env`:

- `JOBTRACKER_S3_BUCKET` set: the bucket, on any S3-compatible service. Every
  host of a fleet reads every payload, so a fleet of more than one host needs
  this: each host must see the same objects.
- otherwise `JOBTRACKER_DATA_DIR` set: a directory, for an instance whose api
  and workers all run on one machine and share it. Another host cannot see
  it, so core.payloads.stores refuses to start a process on a directory that
  is not the one this instance's payloads are in.
- neither: no store. Payloads that have an inline form stay inline, and work
  that needs a store fails with PayloadUnavailable, as it always has.
"""

from __future__ import annotations

import datetime
import os
import re
import tempfile
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Literal, Protocol

lazy import boto3
lazy from botocore.config import Config

type Kind = Literal["s3", "filesystem"]

# One object as a listing reports it: key, size in bytes, and when it was last
# written. A put of a key that exists replaces it, so the time moves.
type Listed = tuple[str, int, datetime.datetime]

# Objects per page of a listing: the most one S3 ListObjectsV2 call returns.
LIST_PAGE = 1000


class Objects(Protocol):
    """The two operations a payload store makes. `bucket` is the name every
    reference the store writes carries, and the one it reads references by."""

    kind: Kind
    bucket: str

    def put(self, key: str, raw: bytes, content_type: str) -> None: ...

    def read(self, key: str, limit: int) -> bytes:
        """At most `limit` bytes of the object, from its start."""
        ...

    def delete(self, key: str) -> None:
        """Remove the object; one already absent is not an error, so a
        cleanup that stopped halfway can run again."""
        ...

    def inventory(self) -> list[tuple[str, int]]:
        """Every object's key and size."""
        ...

    def listing(self) -> Iterator[list[Listed]]:
        """Every object, a page at a time, so a caller walking a large store
        holds one page rather than the whole store."""
        ...

    def describe(self) -> str:
        """Where the objects are, for a person: never a credential."""
        ...


class S3Objects:
    kind: Kind = "s3"

    def __init__(self, client, bucket: str, endpoint: str = ""):
        self.client = client
        self.bucket = bucket
        self.endpoint = endpoint

    def put(self, key: str, raw: bytes, content_type: str) -> None:
        self.client.put_object(Bucket=self.bucket, Key=key, Body=raw, ContentType=content_type)

    def read(self, key: str, limit: int) -> bytes:
        body = self.client.get_object(Bucket=self.bucket, Key=key)["Body"]
        try:
            return body.read(limit)
        finally:
            body.close()

    def delete(self, key: str) -> None:
        # S3 answers a delete of a missing key with success.
        self.client.delete_object(Bucket=self.bucket, Key=key)

    def inventory(self) -> list[tuple[str, int]]:
        found = []
        for page in self.client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket):
            found.extend((o["Key"], o["Size"]) for o in page.get("Contents", ()))
        return found

    def listing(self) -> Iterator[list[Listed]]:
        pages = self.client.get_paginator("list_objects_v2").paginate(
            Bucket=self.bucket, PaginationConfig={"PageSize": LIST_PAGE}
        )
        for page in pages:
            yield [(o["Key"], o["Size"], o["LastModified"]) for o in page.get("Contents", ())]

    def describe(self) -> str:
        return f"bucket {self.bucket} at {self.endpoint or 'AWS S3'}"


# The file in a store's directory naming it. Written once, when the directory
# is first used, and never changed: references carry the name, so a renamed
# store could no longer read what it wrote.
MARKER = ".jobtracker-store"
_NAME = re.compile(r"filesystem-[0-9a-f]{32}")
# Uploads in progress, renamed into place once complete, so a reader never
# sees part of an object. Inside the root, so the rename stays on one
# filesystem and is atomic.
_STAGING = ".staging"
# Every key a store writes: payloads/v2|v3/sha256/<digest>.json and
# uploads/v1/<uuid>/<index>/<digest>. Anything else, such as a key climbing
# out of the root, is refused before it reaches a path.
_KEY = re.compile(r"[0-9A-Za-z_-]+(?:\.json)?(?:/[0-9A-Za-z_-]+(?:\.json)?)*")


class FilesystemObjects:
    kind: Kind = "filesystem"

    def __init__(self, root: Path):
        self.root = root
        self.bucket = self._name()

    def _name(self) -> str:
        """The store's name from its marker, written first if there is none.
        Two processes starting on a fresh directory agree: the marker is
        linked into place, which fails for the second, and it reads the
        first one's."""
        marker = self.root / MARKER
        if not marker.exists():
            self.root.mkdir(parents=True, exist_ok=True)
            staged = self._stage(f"filesystem-{uuid.uuid4().hex}".encode())
            try:
                os.link(staged, marker)
            except FileExistsError:
                pass
            finally:
                os.unlink(staged)
            _sync_dir(self.root)
        name = marker.read_text().strip()
        if _NAME.fullmatch(name) is None:
            raise ValueError(f"{marker} does not name a payload store")
        return name

    def _path(self, key: str) -> Path:
        if _KEY.fullmatch(key) is None:
            raise ValueError("not a payload key")
        return self.root / key

    def _stage(self, raw: bytes) -> str:
        staging = self.root / _STAGING
        staging.mkdir(exist_ok=True)
        fd, path = tempfile.mkstemp(dir=staging)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
        except BaseException:
            os.unlink(path)
            raise
        return path

    def put(self, key: str, raw: bytes, content_type: str) -> None:
        # A row names an object only once put returns, so the object and the
        # directory entry naming it are on disk first: a power loss must not
        # leave a reference to nothing.
        path = self._path(key)
        path.parent.mkdir(parents=True, exist_ok=True)
        staged = self._stage(raw)
        try:
            os.replace(staged, path)
        except BaseException:
            os.unlink(staged)
            raise
        _sync_dir(path.parent)

    def read(self, key: str, limit: int) -> bytes:
        with open(self._path(key), "rb") as f:
            return f.read(limit)

    def delete(self, key: str) -> None:
        path = self._path(key)
        try:
            path.unlink()
        except FileNotFoundError:
            return
        _sync_dir(path.parent)

    def inventory(self) -> list[tuple[str, int]]:
        return [(key, size) for page in self.listing() for key, size, _ in page]

    def listing(self) -> Iterator[list[Listed]]:
        page: list[Listed] = []
        for directory, dirs, files in os.walk(self.root):
            top = directory == str(self.root)
            if top:
                dirs[:] = [d for d in dirs if d != _STAGING]
            for name in files:
                if top and name == MARKER:
                    continue
                path = Path(directory, name)
                stat = path.stat()
                page.append(
                    (
                        path.relative_to(self.root).as_posix(),
                        stat.st_size,
                        datetime.datetime.fromtimestamp(stat.st_mtime, datetime.UTC),
                    )
                )
                if len(page) == LIST_PAGE:
                    yield page
                    page = []
        if page:
            yield page

    def describe(self) -> str:
        return f"directory {self.root}"


def _sync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


# botocore's default connection pool size, named so callers can bound their
# concurrency by it: a thread beyond the pool waits for a connection, and the
# pool discards the extra connection it opens.
MAX_CONNECTIONS = 10

_S3 = "JOBTRACKER_S3_"


def configured() -> Kind | None:
    """Which store the environment names, without opening it."""
    if os.environ.get("JOBTRACKER_S3_BUCKET", "").strip():
        return "s3"
    if os.environ.get("JOBTRACKER_DATA_DIR", "").strip():
        return "filesystem"
    return None


def from_env(max_connections: int = MAX_CONNECTIONS, timeout: float | None = None) -> Objects:
    """The store the environment names (the module docstring says which).
    Raises ValueError when it names none, or names one incompletely: a
    half-configured bucket must not fall back to a directory, which would
    split the instance's payloads in two.

    `timeout` bounds each connect and socket read and disables retries,
    for a caller with a time budget of its own to keep."""
    s3 = _s3_settings()
    if s3["BUCKET"]:
        return s3_from_env(max_connections, timeout)
    if any(s3.values()):
        raise ValueError(f"{_S3}BUCKET is unset while other {_S3}* settings are set")
    return directory_from_env()


def directory_from_env() -> FilesystemObjects:
    """The directory JOBTRACKER_DATA_DIR names, whether or not a bucket is
    configured too (api.payload_moves copies between the two)."""
    root = os.environ.get("JOBTRACKER_DATA_DIR", "").strip()
    if not root:
        raise ValueError(f"neither {_S3}BUCKET nor JOBTRACKER_DATA_DIR is set")
    return FilesystemObjects(Path(root))


def _s3_settings() -> dict[str, str]:
    s3 = {
        "BUCKET": os.environ.get("JOBTRACKER_S3_BUCKET", ""),
        "ENDPOINT": os.environ.get("JOBTRACKER_S3_ENDPOINT", ""),
        "REGION": os.environ.get("JOBTRACKER_S3_REGION", ""),
        "ACCESS_KEY_ID": os.environ.get("JOBTRACKER_S3_ACCESS_KEY_ID", ""),
        "SECRET_ACCESS_KEY": os.environ.get("JOBTRACKER_S3_SECRET_ACCESS_KEY", ""),
        "ADDRESSING_STYLE": os.environ.get("JOBTRACKER_S3_ADDRESSING_STYLE", ""),
    }
    return {name: value.strip() for name, value in s3.items()}


def s3_from_env(max_connections: int = MAX_CONNECTIONS, timeout: float | None = None) -> S3Objects:
    """The bucket the JOBTRACKER_S3_* settings name."""
    s3 = _s3_settings()
    if not s3["BUCKET"]:
        raise ValueError(f"{_S3}BUCKET is unset")
    # Explicit credentials prevent an accidental fallback to another
    # account through the SDK credential discovery chain.
    if not s3["ACCESS_KEY_ID"] or not s3["SECRET_ACCESS_KEY"]:
        raise ValueError(f"{_S3}ACCESS_KEY_ID and {_S3}SECRET_ACCESS_KEY are required")
    # Path style is what a self-hosted server (Garage, MinIO, SeaweedFS)
    # answers without wildcard DNS; AWS, R2 and B2 accept it too, and
    # virtual-hosted is there for an endpoint that requires it.
    style = s3["ADDRESSING_STYLE"] or "path"
    if style not in ("path", "virtual"):
        raise ValueError(f"{_S3}ADDRESSING_STYLE must be path or virtual")
    client = boto3.client(
        "s3",
        endpoint_url=s3["ENDPOINT"] or None,
        # Signing needs a region. A server checks it against its own
        # (Garage's is "garage", R2's "auto"); us-east-1 is what AWS and
        # MinIO assume when none is given.
        region_name=s3["REGION"] or "us-east-1",
        aws_access_key_id=s3["ACCESS_KEY_ID"],
        aws_secret_access_key=s3["SECRET_ACCESS_KEY"],
        config=Config(
            s3={"addressing_style": style},
            # Since botocore 1.36 every upload carries a CRC checksum header
            # by default, which some S3-compatible servers reject. Every
            # object is verified by its SHA-256 on read already, so send and
            # check one only where an operation requires it.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
            max_pool_connections=max_connections,
            connect_timeout=5 if timeout is None else timeout,
            read_timeout=30 if timeout is None else timeout,
            retries={
                "mode": "standard",
                "total_max_attempts": 3 if timeout is None else 1,
            },
        ),
    )
    return S3Objects(client, s3["BUCKET"], s3["ENDPOINT"])
