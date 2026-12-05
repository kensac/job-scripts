"""The two places a payload store keeps objects, and which one the
environment chooses (core.payloads.backends)."""

from __future__ import annotations

import os
import threading
import types
import uuid
from dataclasses import asdict

import pytest

from core.payloads import backends
from core.payloads.backends import MARKER, FilesystemObjects, S3Objects
from core.payloads.blob_parts import BlobPartStore
from core.payloads.objects import (
    PayloadRef,
    PayloadStore,
    PayloadUnavailable,
    payload_digest,
    put_values,
)


def test_a_directory_store_round_trips_every_kind_of_payload(tmp_path):
    store = PayloadStore(FilesystemObjects(tmp_path))
    ref = store.put_verified({"jobs": [1, 2]})
    assert store.get(ref) == {"jobs": [1, 2]}
    refs = store.put_bundle({"a": "page a", "b": ["page", "b"]})
    assert store.get_member(refs["b"]) == ["page", "b"]
    member = payload_digest(1)
    links = put_values({member: 1, payload_digest(2): 2}, store)
    sha, size = links[member]
    assert store.get_digest_member(sha.hex(), size, member, {}) == 1
    parts = BlobPartStore(store.objects)
    part = parts.put(uuid.uuid4(), 0, b"%PDF-1.7")
    assert parts.read(part) == b"%PDF-1.7"
    # The key is the path: a copy of the directory into a bucket needs no map.
    assert (tmp_path / ref.key).read_bytes() == b'{"jobs":[1,2]}'


def test_changed_or_missing_bytes_are_refused(tmp_path):
    store = PayloadStore(FilesystemObjects(tmp_path))
    ref = store.put_verified([1])
    (tmp_path / ref.key).write_bytes(b"[2]")
    with pytest.raises(PayloadUnavailable, match="integrity"):
        store.get(ref)
    (tmp_path / ref.key).unlink()
    with pytest.raises(PayloadUnavailable, match="unavailable"):
        store.get(ref)


def test_a_directory_keeps_its_name_and_another_directory_has_its_own(tmp_path):
    first = FilesystemObjects(tmp_path / "one")
    assert FilesystemObjects(tmp_path / "one").bucket == first.bucket
    other = FilesystemObjects(tmp_path / "two")
    assert other.bucket != first.bucket
    # A reference written to one directory store is not read from another,
    # even when the other happens to hold the same bytes.
    ref = PayloadStore(first).put_verified([1])
    PayloadStore(other).put_verified([1])
    with pytest.raises(PayloadUnavailable, match="different bucket"):
        PayloadStore(other).get(PayloadRef.parse(asdict(ref)))


def test_processes_starting_together_on_a_fresh_directory_agree_on_its_name(tmp_path):
    names: list[str] = []
    start = threading.Barrier(8)

    def open_store():
        start.wait()
        names.append(FilesystemObjects(tmp_path).bucket)

    threads = [threading.Thread(target=open_store) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(set(names)) == 1
    assert (tmp_path / MARKER).read_text() == names[0]


def test_a_key_outside_the_store_is_refused(tmp_path):
    objects = FilesystemObjects(tmp_path / "store")
    for key in ("../escape.json", "/etc/passwd", "payloads/../../x", "a//b", ""):
        with pytest.raises(ValueError):
            objects.put(key, b"x", "application/json")
        with pytest.raises(ValueError):
            objects.read(key, 1)
    assert not (tmp_path / "escape.json").exists()


def test_the_inventory_is_every_object_and_nothing_else(tmp_path):
    objects = FilesystemObjects(tmp_path)
    store = PayloadStore(objects)
    ref = store.put_verified([1])
    (tmp_path / ".staging" / "leftover").write_bytes(b"partial upload")
    assert objects.inventory() == [(ref.key, ref.size)]


def test_an_unreadable_marker_is_refused(tmp_path):
    (tmp_path / MARKER).write_text("not a name")
    with pytest.raises(ValueError, match="does not name"):
        FilesystemObjects(tmp_path)


@pytest.fixture
def s3_client(monkeypatch):
    """Every boto3 client built, as the arguments it was built with."""
    built = []

    def client(*args, **kwargs):
        built.append(kwargs)
        return object()

    monkeypatch.setattr(backends, "boto3", types.SimpleNamespace(client=client))
    for name in [n for n in os.environ if n.startswith("JOBTRACKER_S3_")]:
        monkeypatch.delenv(name)
    return built


def test_a_bucket_takes_precedence_over_a_directory(monkeypatch, s3_client):
    monkeypatch.setenv("JOBTRACKER_S3_BUCKET", "payloads")
    monkeypatch.setenv("JOBTRACKER_S3_ACCESS_KEY_ID", "id")
    monkeypatch.setenv("JOBTRACKER_S3_SECRET_ACCESS_KEY", "secret")
    assert backends.configured() == "s3"
    objects = backends.from_env()
    assert isinstance(objects, S3Objects) and objects.bucket == "payloads"
    [built] = s3_client
    # No endpoint is AWS; no region is the one AWS and MinIO assume.
    assert built["endpoint_url"] is None
    assert built["region_name"] == "us-east-1"
    config = built["config"]
    assert config.s3 == {"addressing_style": "path"}
    # Servers that reject botocore's default upload checksums still work.
    assert config.request_checksum_calculation == "when_required"
    assert config.response_checksum_validation == "when_required"


def test_an_s3_compatible_service_is_described_by_its_settings(monkeypatch, s3_client):
    for name, value in {
        "BUCKET": "payloads",
        "ENDPOINT": "https://account.r2.example",
        "REGION": "auto",
        "ADDRESSING_STYLE": "virtual",
        "ACCESS_KEY_ID": "id",
        "SECRET_ACCESS_KEY": "secret",
    }.items():
        monkeypatch.setenv("JOBTRACKER_S3_" + name, value)
    objects = backends.from_env()
    [built] = s3_client
    assert built["endpoint_url"] == "https://account.r2.example"
    assert built["region_name"] == "auto"
    assert built["config"].s3 == {"addressing_style": "virtual"}
    assert "secret" not in objects.describe()


@pytest.mark.parametrize(
    "settings, complaint",
    [
        ({"ENDPOINT": "https://s3.example"}, "BUCKET is unset"),
        ({"BUCKET": "payloads", "ACCESS_KEY_ID": "id"}, "are required"),
        (
            {
                "BUCKET": "payloads",
                "ACCESS_KEY_ID": "id",
                "SECRET_ACCESS_KEY": "s",
                "ADDRESSING_STYLE": "dns",
            },
            "path or virtual",
        ),
    ],
)
def test_a_half_configured_bucket_never_falls_back_to_the_directory(
    monkeypatch, s3_client, settings, complaint
):
    for name, value in settings.items():
        monkeypatch.setenv("JOBTRACKER_S3_" + name, value)
    with pytest.raises(ValueError, match=complaint):
        backends.from_env()
    with pytest.raises(PayloadUnavailable, match="configuration"):
        PayloadStore.from_env()
    assert s3_client == []


def test_no_store_configured_is_no_store(monkeypatch, s3_client):
    monkeypatch.delenv("JOBTRACKER_DATA_DIR")
    assert backends.configured() is None
    with pytest.raises(PayloadUnavailable, match="configuration"):
        PayloadStore.from_env()


def test_the_test_suite_runs_on_a_directory_store():
    """conftest's store is the directory one, so every test that stores a
    payload through the configuration path exercises it."""
    assert isinstance(PayloadStore.from_env().objects, FilesystemObjects)
