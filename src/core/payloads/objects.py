"""Immutable, verified payloads outside the operational database."""

from __future__ import annotations

import hashlib
import json
import re
import threading
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass
from typing import Any

import psycopg

from core.payloads import backends, stores

# Re-exported: callers bound their upload concurrency by it.
from core.payloads.backends import MAX_CONNECTIONS as MAX_CONNECTIONS
from core.payloads.backends import Objects
from core.pool import in_transaction, statement

# A bundle is read whole to resolve one member, so it stays the size of the
# largest objects this store already serves: managed-board candidate lists of
# 7.9 to 8.6 MB per run (observability.md).
BUNDLE_MAX_BYTES = 8 * 1024 * 1024


# A SHA-256 as every reference spells it: lowercase hex.
_DIGEST = re.compile(r"[0-9a-f]{64}")


class PayloadUnavailable(RuntimeError):
    pass


def encode_payload(value: Any) -> bytes:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    except (TypeError, ValueError) as exc:
        raise PayloadUnavailable("Payload is not finite JSON") from exc


def payload_digest(value: Any) -> str:
    """The hex SHA-256 of a value's canonical encoding: the name a bundle
    member is stored and verified under, and a batch response's
    response_sha256 on its receipt."""
    return hashlib.sha256(encode_payload(value)).hexdigest()


def bundle_key(sha256: str) -> str:
    return f"payloads/v3/sha256/{sha256}.json"


def claim(keys: Iterable[str]) -> None:
    """Keep the objects at `keys` from the collector (core.payloads.collection)
    before a row names them: removes their marks, or raises
    PayloadUnavailable for one already being deleted, which a writer treats
    as storage being down. Every upload claims its key; a writer that names
    an object it did not upload in this call (a reference read from another
    row) claims it itself, before its write."""
    wanted = sorted(set(keys))
    if not wanted:
        return
    try:
        with statement() as conn:
            conn.execute("SELECT payload_reference_claim(%s::text[])", (wanted,))
    except psycopg.errors.ObjectInUse as exc:
        raise PayloadUnavailable("Payload object is being collected") from exc
    except Exception as exc:
        raise PayloadUnavailable("Payload object could not be claimed") from exc


@dataclass(frozen=True)
class PayloadRef:
    bucket: str
    key: str
    sha256: str
    size: int
    # Version 2 is uncompressed JSON at payloads/v2/. Version 1 (gzip) is no
    # longer read: its last 501 receipts were rewritten as version 2 on
    # 2026-10-10.
    version: int = 2

    @classmethod
    def parse(cls, value: Any) -> PayloadRef:
        try:
            ref = cls(**value)
            if (
                not isinstance(ref.bucket, str)
                or not ref.bucket
                or not isinstance(ref.sha256, str)
                or _DIGEST.fullmatch(ref.sha256) is None
                or type(ref.size) is not int
                or ref.size < 0
                or type(ref.version) is not int
                or ref.version != 2
                or ref.key != f"payloads/v2/sha256/{ref.sha256}.json"
            ):
                raise ValueError("invalid reference")
            return ref
        except (TypeError, ValueError) as exc:
            raise PayloadUnavailable("Invalid payload reference") from exc


@dataclass(frozen=True)
class BundleMemberRef:
    """One value inside a version 3 bundle: a JSON object of named members.

    A distinct type so PayloadRef.parse keeps rejecting it: a reader that
    predates bundles fails closed instead of returning the whole bundle.
    """

    bucket: str
    key: str
    sha256: str
    size: int
    member: str
    member_sha256: str
    member_size: int
    version: int = 3

    @classmethod
    def parse(cls, value: Any) -> BundleMemberRef:
        try:
            ref = cls(**value)
            if (
                not isinstance(ref.bucket, str)
                or not ref.bucket
                or not isinstance(ref.sha256, str)
                or _DIGEST.fullmatch(ref.sha256) is None
                or type(ref.size) is not int
                or ref.size < 0
                or type(ref.version) is not int
                or ref.version != 3
                or ref.key != f"payloads/v3/sha256/{ref.sha256}.json"
                or not isinstance(ref.member, str)
                or not ref.member
                or not isinstance(ref.member_sha256, str)
                or _DIGEST.fullmatch(ref.member_sha256) is None
                or type(ref.member_size) is not int
                or ref.member_size < 0
            ):
                raise ValueError("invalid reference")
            return ref
        except (TypeError, ValueError) as exc:
            raise PayloadUnavailable("Invalid bundle member reference") from exc


def bundle_groups[T](
    items: Iterable[T], size: Callable[[T], int], max_bytes: int | None = None
) -> list[list[T]]:
    """Consecutive runs of items, each a bundle of at most `max_bytes`
    (BUNDLE_MAX_BYTES unless given) unless one item alone is larger."""
    max_bytes = BUNDLE_MAX_BYTES if max_bytes is None else max_bytes
    groups: list[list[T]] = []
    total = 0
    for item in items:
        member = size(item)
        if not groups or total + member > max_bytes:
            groups.append([])
            total = 0
        groups[-1].append(item)
        total += member
    return groups


# Decoded bundles keyed by object key and size, owned by one call that
# resolves many members; never shared across calls or held between them.
BundleCache = dict[tuple[str, int], dict[str, Any]]


class PayloadStore:
    """Verified payloads over a bucket or a directory (core.payloads.backends
    says which a process uses, and why a fleet needs the bucket)."""

    def __init__(self, objects: Objects):
        self.objects = objects

    @property
    def bucket(self) -> str:
        return self.objects.bucket

    @classmethod
    def from_env(
        cls, max_connections: int = MAX_CONNECTIONS, timeout: float | None = None
    ) -> PayloadStore:
        """`timeout` bounds each connect and socket read and disables retries,
        for a caller with a time budget of its own to keep."""
        try:
            return cls(backends.from_env(max_connections, timeout))
        except Exception as exc:
            raise PayloadUnavailable("Payload storage configuration unavailable") from exc

    def _put(self, raw: bytes, key: str) -> None:
        # Claimed before the upload, so the collector cannot delete the
        # object this writer is about to reference.
        claim([key])
        try:
            self.objects.put(key, raw, "application/json")
        except Exception as exc:
            raise PayloadUnavailable("Payload upload failed") from exc

    def put_verified(self, value: Any) -> PayloadRef:
        raw = encode_payload(value)
        digest = hashlib.sha256(raw).hexdigest()
        ref = PayloadRef(
            self.bucket, f"payloads/v2/sha256/{digest}.json", digest, len(raw), version=2
        )
        self._put(raw, ref.key)
        # A successful PUT or ETag alone does not prove the bytes can be read.
        if self.get(ref) != value:
            raise PayloadUnavailable("Payload round-trip mismatch")
        return ref

    def put_bundle(
        self, members: dict[str, Any], cache: BundleCache | None = None
    ) -> dict[str, BundleMemberRef]:
        """Upload many values as one verified object, returning a reference per
        member. The bundle as read back is left in `cache` when one is given,
        so a caller that reads its members next does not fetch it again."""
        if not members or not all(isinstance(name, str) and name for name in members):
            raise PayloadUnavailable("A bundle needs named members")
        raw = encode_payload(members)
        digest = hashlib.sha256(raw).hexdigest()
        key = f"payloads/v3/sha256/{digest}.json"
        refs = {}
        for name, value in members.items():
            encoded = encode_payload(value)
            refs[name] = BundleMemberRef(
                self.bucket,
                key,
                digest,
                len(raw),
                name,
                hashlib.sha256(encoded).hexdigest(),
                len(encoded),
            )
        self._put(raw, key)
        # Read every member back through the reader, not only the bundle digest.
        cache = {} if cache is None else cache
        if any(self.get_member(ref, cache) != members[name] for name, ref in refs.items()):
            raise PayloadUnavailable("Payload round-trip mismatch")
        return refs

    def _read(self, bucket: str, key: str, size: int, sha256: str) -> Any:
        if bucket != self.bucket:
            try:
                moved_here = bucket in stores.moved_into(self.bucket)
            except Exception as exc:
                raise PayloadUnavailable("Payload store moves unavailable") from exc
            if not moved_here:
                raise PayloadUnavailable("Payload reference belongs to a different bucket")
        try:
            raw = self.objects.read(key, size + 1)
            if len(raw) != size or hashlib.sha256(raw).hexdigest() != sha256:
                raise PayloadUnavailable("Payload integrity check failed")
            return json.loads(raw)
        except PayloadUnavailable:
            raise
        except Exception as exc:
            # Do not expose endpoint responses, signed URLs or credentials.
            raise PayloadUnavailable("Payload unavailable from object storage") from exc

    def get(self, ref: PayloadRef) -> Any:
        ref = PayloadRef.parse(asdict(ref))
        return self._read(ref.bucket, ref.key, ref.size, ref.sha256)

    def get_bundle(self, ref: BundleMemberRef, cache: BundleCache | None = None) -> dict[str, Any]:
        ref = BundleMemberRef.parse(asdict(ref))
        return self._bundle(ref.bucket, ref.sha256, ref.size, cache)

    def _bundle(
        self, bucket: str, sha256: str, size: int, cache: BundleCache | None
    ) -> dict[str, Any]:
        key = f"payloads/v3/sha256/{sha256}.json"
        members = None if cache is None else cache.get((key, size))
        if members is None:
            members = self._read(bucket, key, size, sha256)
            if not isinstance(members, dict):
                raise PayloadUnavailable("Payload bundle is not an object")
            if cache is not None:
                cache[key, size] = members
        return members

    def prefetch(self, bundles: Iterable[tuple[str, int]], cache: BundleCache) -> None:
        """Read the bundles named by (SHA-256, size) into `cache`, concurrently
        up to the connection pool, so resolving many members costs one round
        trip per wave of bundles rather than one per bundle."""
        wanted = {
            (sha256, size)
            for sha256, size in bundles
            if (f"payloads/v3/sha256/{sha256}.json", size) not in cache
        }
        if not wanted:
            return
        if any(_DIGEST.fullmatch(sha256) is None or size < 0 for sha256, size in wanted):
            raise PayloadUnavailable("Invalid bundle reference")
        with ThreadPoolExecutor(max_workers=min(len(wanted), MAX_CONNECTIONS)) as executor:
            read = list(
                executor.map(
                    lambda bundle: (bundle, self._bundle(self.bucket, bundle[0], bundle[1], None)),
                    wanted,
                )
            )
        for (sha256, size), members in read:
            cache[f"payloads/v3/sha256/{sha256}.json", size] = members

    def get_digest_member(
        self, bundle_sha256: str, bundle_size: int, member_sha256: str, cache: BundleCache
    ) -> Any:
        """A member of a bundle whose members are named by their own SHA-256.

        The bundle stands for the bucket this store writes to: a row that holds
        only the two digests and the size names no bucket of its own.
        """
        if (
            _DIGEST.fullmatch(bundle_sha256) is None
            or _DIGEST.fullmatch(member_sha256) is None
            or type(bundle_size) is not int
            or bundle_size < 0
        ):
            raise PayloadUnavailable("Invalid bundle member reference")
        members = self._bundle(self.bucket, bundle_sha256, bundle_size, cache)
        if member_sha256 not in members:
            raise PayloadUnavailable("Payload bundle has no such member")
        value = members[member_sha256]
        if payload_digest(value) != member_sha256:
            raise PayloadUnavailable("Payload bundle member integrity check failed")
        return value

    def get_member(self, ref: BundleMemberRef, cache: BundleCache | None = None) -> Any:
        members = self.get_bundle(ref, cache)
        if ref.member not in members:
            raise PayloadUnavailable("Payload bundle has no such member")
        value = members[ref.member]
        raw = encode_payload(value)
        if len(raw) != ref.member_size or hashlib.sha256(raw).hexdigest() != ref.member_sha256:
            raise PayloadUnavailable("Payload bundle member integrity check failed")
        return value


type Link = tuple[bytes, int]


def put_values(
    values: Mapping[str, Any],
    store: PayloadStore,
    max_bytes: int | None = None,
    cache: BundleCache | None = None,
) -> dict[str, Link]:
    """Upload values keyed by their own digest as verified bundles, split at
    `max_bytes` (bundle_groups' default unless given) and uploaded concurrently up to the store's connection pool.
    Returns each digest's bundle digest and size, and leaves the bundles as
    read back in `cache` when one is given. Outside transactions."""
    if in_transaction():
        raise RuntimeError("Payloads cannot be uploaded inside a database transaction")
    groups = bundle_groups(values.items(), lambda item: len(encode_payload(item[1])), max_bytes)
    if not groups:
        return {}
    with ThreadPoolExecutor(max_workers=min(len(groups), MAX_CONNECTIONS)) as executor:
        uploaded = list(executor.map(lambda group: store.put_bundle(dict(group), cache), groups))
    return {
        name: (bytes.fromhex(ref.sha256), ref.size)
        for refs in uploaded
        for name, ref in refs.items()
    }


_shared: dict[float | None, PayloadStore] = {}
_shared_lock = threading.Lock()


def shared_store(timeout: float | None = None) -> PayloadStore:
    """One store per process for each timeout, built once under a lock: a
    boto3 client is safe to share across threads, but building one from the
    default session is not, and building one per call costs a client's
    setup on every read or write."""
    with _shared_lock:
        store = _shared.get(timeout)
        if store is None:
            store = _shared[timeout] = PayloadStore.from_env(timeout=timeout)
        return store


def forget_shared_stores() -> None:
    """Drop the shared stores, so the next shared_store reads the
    configuration again (tests that swap the configuration)."""
    with _shared_lock:
        _shared.clear()
