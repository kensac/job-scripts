"""Postings embedded with the instance's embedding model, through its
endpoint (core.derivations.embeddings) or llama-servers a host names
(core.derivations.llama_servers), by tasks.derivations.posting_embeddings."""

from __future__ import annotations

import asyncio
import math
import threading
from typing import Any

import pytest

from api import db, embedding_settings
from core.derivations import company_text
from core.derivations import embeddings as shared
from core.derivations import llama_servers as core
from core.derivations.embeddings import Endpoint
from tasks.derivations import posting_embeddings
from tasks.derivations.posting_embeddings import profiles, texts
from tests.factories import f as f
from tests.factories import make_task

CONTENT = "a long job description " * 20
# Any width: a model's vectors are as wide as it makes them.
DIMS = 8
MODEL = "m"
PREFIX = "search_document: "
URLS_ENV = "JOBTRACKER_EMBEDDING_URLS"


# The fake's special tokens, framing text as llama-server frames it.
OPEN, CLOSE = -1, -2


class FakeServer:
    """llama-server's /props, /tokenize and /v1/embeddings: one token per
    word, a word's id the same in every request (framed by OPEN and CLOSE
    when asked for special tokens), and a
    vector whose first component is the count of a chunk's own tokens. `down`
    names servers that refuse connections."""

    def __init__(self, down: frozenset[str] = frozenset(), slots: int = 2):
        self.embedded: list[list[int]] = []
        # One id per distinct word, as a real vocabulary has.
        self.vocab: dict[str, int] = {}
        self.down = down
        self.slots = slots

    def request(self, method, url, timeout, json=None, **kwargs):
        server, path = url.rsplit("/", 1)[0], url.split("/", 3)[-1]
        if any(url.startswith(d) for d in self.down):
            raise core.requests.ConnectionError(f"{server} refused")
        if path == "props":
            return _Response({"total_slots": self.slots})
        return self.post(url, json, timeout)

    def post(self, url, json, timeout):
        path = url.split("/", 3)[-1]
        if path == "tokenize":
            tokens = [self.vocab.setdefault(w, len(self.vocab)) for w in json["content"].split()]
            if json.get("add_special", True):
                tokens = [OPEN, *tokens, CLOSE]
            body = {"tokens": tokens}
        else:
            self.embedded.extend(json["input"])
            body = {
                "data": [
                    {
                        "index": i,
                        "embedding": [float(sum(t >= 0 for t in ids)), 1.0] + [0.0] * (DIMS - 2),
                    }
                    for i, ids in enumerate(json["input"])
                ]
            }
        return _Response(body)


class _Response:
    def __init__(self, body: Any, status_code: int = 200):
        self.body: Any = body
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise core.requests.HTTPError(f"{self.status_code}")

    def json(self):
        return self.body


@pytest.fixture(autouse=True)
def _fresh_frames(monkeypatch):
    """Each test reads its own servers' frames."""
    monkeypatch.setattr(core, "_frames", {})


@pytest.fixture(autouse=True)
def _model(set_config, monkeypatch):
    """The instance embeds with MODEL, through the llama-servers each test's
    host names (no endpoint url), with nomic-embed-text's prefix."""
    set_config("embedding_endpoint", {"url": "", "model": MODEL, "document_prefix": PREFIX})
    monkeypatch.setattr(embedding_settings, "_url_read", None)


def test_a_server_whose_tokenizer_joins_the_prefix_to_the_text_is_refused():
    class Joins(FakeServer):
        def post(self, url, json, timeout):
            response = super().post(url, json, timeout)
            if url.endswith("/tokenize") and json["content"] == PREFIX + "posting":
                response.body["tokens"] = [OPEN, 99, CLOSE]
            return response

    with pytest.raises(shared.EmbeddingUnavailable):
        core.read_frame(Joins(), "http://emb", PREFIX)


def test_a_model_trained_with_no_prefix_is_framed_by_its_special_tokens_alone():
    server = FakeServer()
    assert core.read_frame(server, "http://emb", "") == ([OPEN], [CLOSE])
    core.embed_document(server, "http://emb", "", "three short words")
    assert server.embedded[-1][0] == OPEN and server.embedded[-1][-1] == CLOSE
    assert len(server.embedded[-1]) == 5


def test_special_token_strings_in_a_page_stay_text():
    server = FakeServer()
    sent = []
    post = server.post

    def recording(url, json, timeout):
        if url.endswith("/tokenize"):
            sent.append(json)
        return post(url, json, timeout)

    server.post = recording
    core.embed_document(server, "http://emb", PREFIX, "a page with [SEP] in it")
    assert sent and all(body["parse_special"] is False for body in sent)


def test_the_batch_helpers_a_process_runs_match_the_one_at_a_time_functions():
    roles = ["Backend Engineer", "Account Executive", "Data Analyst"]
    postings = [(r, _posting(r)) for r in roles]
    _, shared = company_text.shared_paragraphs("Acme Robotics, Inc.", postings)
    assert company_text.shared_paragraphs_of([("Acme Robotics, Inc.", postings)]) == [
        company_text.shared_paragraphs("Acme Robotics, Inc.", postings)
    ]
    texts = [(t, "Acme Robotics, Inc.", shared) for _, t in postings] + [
        (postings[0][1], "Acme Robotics, Inc.", set())
    ]
    assert company_text.embedding_texts(texts) == [
        company_text.embedding_text(t, c, s) for t, c, s in texts
    ]


def test_a_long_posting_is_embedded_whole_in_weighted_chunks(monkeypatch):
    monkeypatch.setattr(core, "CHUNK_TOKENS", 10)
    server = FakeServer()
    embedded = core.embed_document(server, "http://emb", PREFIX, "word " * 25)

    assert embedded.chunks == 3
    # Each chunk is its own tokens, framed as the server frames the prefixed
    # text: OPEN, the prefix's one token, the chunk, CLOSE.
    prefix = server.vocab[PREFIX.strip()]
    assert all(ids[:2] == [OPEN, prefix] and ids[-1] == CLOSE for ids in server.embedded)
    assert [len(ids) - 3 for ids in server.embedded] == [10, 10, 5]
    # Chunks of 10, 10 and 5 tokens, each embedded with the one-word prefix,
    # so the fake's first component reads 11, 11 and 6: weighted by the
    # chunks' token counts.
    first = (10 * 11 + 10 * 11 + 5 * 6) / 25
    norm = math.hypot(first, 1.0)
    assert embedded.vector[:2] == pytest.approx([first / norm, 1.0 / norm])


def test_a_posting_costs_two_requests_once_the_frame_is_known():
    paths: list[str] = []

    class Counting(FakeServer):
        def post(self, url, json, timeout):
            paths.append(url.split("/", 3)[-1])
            return super().post(url, json, timeout)

    server = Counting()
    for words in (5, 12, 30):
        core.embed_document(server, "http://emb", PREFIX, "word " * words)
    frame = 3  # read_frame: a sample bare and prefixed, and the prefix bare, once
    assert paths.count("tokenize") == 3 + frame
    assert paths.count("v1/embeddings") == 3
    assert len(paths) == 3 * 2 + frame


def test_vectors_of_mixed_widths_are_refused(monkeypatch):
    monkeypatch.setattr(core, "CHUNK_TOKENS", 2)

    class Mixed(FakeServer):
        def post(self, url, json, timeout):
            response = super().post(url, json, timeout)
            if url.endswith("/v1/embeddings"):
                response.body["data"][0]["embedding"] = [1.0, 2.0]
            return response

    with pytest.raises(shared.EmbeddingUnavailable):
        core.embed_document(Mixed(), "http://emb", PREFIX, "a few more words")


def test_the_columns_take_a_vector_of_any_width():
    widths = db.query(
        "SELECT attrelid::regclass::text AS t, atttypmod FROM pg_attribute "
        "WHERE (attrelid, attname) IN (('posting_embeddings'::regclass, 'embedding'), "
        "('ranking_models'::regclass, 'weights')) ORDER BY 1"
    )
    assert widths == [
        {"t": "posting_embeddings", "atttypmod": -1},
        {"t": "ranking_models", "atttypmod": -1},
    ]


def test_a_host_claims_the_kind_only_with_something_to_embed_through(monkeypatch, set_config):
    from api.worker_lifecycle import claims

    monkeypatch.delenv(URLS_ENV, raising=False)
    assert posting_embeddings.KIND in claims.excluded_kinds()
    monkeypatch.setenv(URLS_ENV, "http://emb:8080")
    assert posting_embeddings.KIND not in claims.excluded_kinds()
    monkeypatch.delenv(URLS_ENV)
    set_config("embedding_endpoint", {"url": "http://emb.test/v1", "model": MODEL})
    monkeypatch.setattr(embedding_settings, "_url_read", None)
    assert posting_embeddings.KIND not in claims.excluded_kinds()


def _direct(set_config, batch: int) -> posting_embeddings.RunCounts:
    """One run of the sweep, outside the handler, with batches of `batch`."""
    set_config("embedding_batch", batch)
    endpoint = embedding_settings.endpoint()
    return posting_embeddings.run(make_task(posting_embeddings.KIND, status="running"), endpoint)


def _run(monkeypatch, server) -> int:
    monkeypatch.setenv(URLS_ENV, "http://emb-a,http://emb-b")
    monkeypatch.setattr(posting_embeddings.servers, "_session", lambda: server)
    task_id = make_task(posting_embeddings.KIND, status="running")
    asyncio.run(posting_embeddings.handle_embed_postings(task_id, {}))
    return task_id


def test_a_visible_posting_is_embedded_once_and_an_unchanged_rescrape_is_restamped(f, monkeypatch):
    job_id, url = f.make_ready_job(content=CONTENT)
    f.upload(job_id, f.make_user())
    server = FakeServer()
    _run(monkeypatch, server)

    row = db.query_one(
        "SELECT model, content_row_id FROM posting_embeddings WHERE url = %s", (url,)
    )
    assert row is not None and row["model"] == MODEL
    calls = len(server.embedded)

    f.make_fetch(url, content=CONTENT)
    _run(monkeypatch, server)
    assert len(server.embedded) == calls, "an unchanged page is not embedded again"
    restamped = db.query_one("SELECT content_row_id FROM posting_embeddings WHERE url = %s", (url,))
    assert restamped is not None and restamped["content_row_id"] > row["content_row_id"]


def test_a_posting_every_server_errors_on_fails_for_the_run_only(f, monkeypatch, set_config):
    _, good = f.make_ready_job(content=CONTENT)
    _, bad = f.make_ready_job(content=CONTENT + " unembeddable")
    broken = {"on": True}

    class RefusesOne(FakeServer):
        def post(self, url, json, timeout):
            if broken["on"] and url.endswith("/tokenize") and "unembeddable" in json["content"]:
                return _Response({"error": "bad input"}, status_code=500)
            return super().post(url, json, timeout)

    monkeypatch.setenv(URLS_ENV, "http://emb-a,http://emb-b")
    monkeypatch.setattr(posting_embeddings.servers, "_session", RefusesOne)
    counts = _direct(set_config, 2000)
    assert counts["written"] == 1 and counts["failed"] == 1
    assert db.query_one("SELECT 1 FROM posting_embeddings WHERE url = %s", (good,))

    broken["on"] = False
    again = _direct(set_config, 2000)
    assert again["written"] == 1, "the next run tries it again"
    assert db.query_one("SELECT 1 FROM posting_embeddings WHERE url = %s", (bad,))


def test_a_misconfigured_server_hands_its_postings_to_the_others(f, monkeypatch):
    urls = []
    for _ in range(6):
        job_id, url = f.make_ready_job(content=CONTENT)
        f.upload(job_id, f.make_user())
        urls.append(url)

    class OneBroken(FakeServer):
        def post(self, url, json, timeout):
            if url.startswith("http://emb-b"):
                return _Response({"error": "context too small"}, status_code=500)
            return super().post(url, json, timeout)

    task_id = _run(monkeypatch, OneBroken())
    stored = db.query("SELECT url FROM posting_embeddings WHERE url = ANY(%s)", (urls,))
    assert len(stored) == 6
    progress = db.query_one("SELECT progress FROM tasks WHERE id = %s", (task_id,))["progress"]
    assert progress["failed"] == 0


def test_a_posting_two_servers_go_down_on_fails_without_stopping_the_run(
    f, monkeypatch, set_config
):
    _, good = f.make_ready_job(content=CONTENT)
    _, killer = f.make_ready_job(content=CONTENT + " crashes the server")

    class Crashes(FakeServer):
        def post(self, url, json, timeout):
            if url.endswith("/tokenize") and "crashes" in json["content"]:
                raise core.requests.ConnectionError("server died")
            return super().post(url, json, timeout)

    monkeypatch.setenv(URLS_ENV, "http://emb-a,http://emb-b,http://emb-c")
    monkeypatch.setattr(posting_embeddings.servers, "_session", Crashes)
    counts = _direct(set_config, 2000)
    assert db.query_one("SELECT 1 FROM posting_embeddings WHERE url = %s", (good,))
    assert db.query_one("SELECT 1 FROM posting_embeddings WHERE url = %s", (killer,)) is None
    assert counts["failed"] == 1


def test_a_page_whose_text_cannot_be_read_fails_alone(f, monkeypatch, set_config):
    _, good = f.make_ready_job(content=CONTENT)
    _, unreadable = f.make_ready_job(content=CONTENT + " lost")
    resolve = texts.page_fetches.resolve

    def flaky(rows, **kwargs):
        if any(row.get("url") == unreadable for row in rows):
            raise texts.PayloadUnavailable("bundle missing")
        return resolve(rows, **kwargs)

    monkeypatch.setattr(texts.page_fetches, "resolve", flaky)
    monkeypatch.setenv(URLS_ENV, "http://emb-a")
    monkeypatch.setattr(posting_embeddings.servers, "_session", FakeServer)
    counts = _direct(set_config, 2000)
    assert db.query_one("SELECT 1 FROM posting_embeddings WHERE url = %s", (good,))
    assert counts["failed"] == 1


def test_object_storage_not_answering_fails_the_run_rather_than_the_pages(monkeypatch):
    def down(rows, **kwargs):
        try:
            raise ConnectionError("storage unreachable")
        except ConnectionError as exc:
            raise texts.PayloadUnavailable("unavailable") from exc

    monkeypatch.setattr(texts.page_fetches, "resolve", down)
    with pytest.raises(texts.PayloadUnavailable):
        texts.readable([{"url": "u1"}, {"url": "u2"}])


def test_a_missing_bundle_member_is_the_pages_fault():
    missing = texts.PayloadUnavailable("Payload bundle has no such member")
    assert texts._page_fault(missing)
    try:
        raise TimeoutError("read timed out")
    except TimeoutError as exc:
        try:
            raise texts.PayloadUnavailable("unavailable") from exc
        except texts.PayloadUnavailable as outage:
            assert not texts._page_fault(outage)


def test_an_unreadable_profile_sample_is_left_out_of_the_profile(f, monkeypatch):
    urls = []
    for role in ["Backend Engineer", "Account Executive", "Data Analyst"]:
        job_id, url = f.make_ready_job(content=_posting(role) * 2)
        db.execute(
            "UPDATE jobs SET company = 'Acme Robotics', title = %s WHERE id = %s", (role, job_id)
        )
        urls.append(url)
    resolve = texts.page_fetches.resolve

    def one_lost(rows, **kwargs):
        if any(row.get("title") == "Data Analyst" for row in rows):
            raise texts.PayloadUnavailable("bundle member missing")
        return resolve(rows, **kwargs)

    monkeypatch.setattr(texts.page_fetches, "resolve", one_lost)
    profiles.refresh_profiles({"acme robotics"})
    profile = db.query_one(
        "SELECT titles FROM company_text_profiles WHERE company_key = 'acme robotics'"
    )
    assert profile is not None


def test_a_props_answer_that_is_not_llama_servers_leaves_the_server_out(f, monkeypatch):
    _, url = f.make_ready_job(content=CONTENT)

    class Impostor(FakeServer):
        def request(self, method, url, timeout, json=None, **kwargs):
            if url.startswith("http://emb-b") and url.endswith("/props"):
                return _Response([])
            return super().request(method, url, timeout, json=json, **kwargs)

    task_id = _run(monkeypatch, Impostor())
    progress = db.query_one("SELECT progress FROM tasks WHERE id = %s", (task_id,))["progress"]
    assert progress["unreachable"] == ["http://emb-b"]
    assert db.query_one("SELECT 1 FROM posting_embeddings WHERE url = %s", (url,))


def test_a_server_that_does_not_answer_is_left_out_and_its_postings_go_to_the_others(
    f, monkeypatch
):
    urls = []
    for _ in range(3):
        job_id, url = f.make_ready_job(content=CONTENT)
        f.upload(job_id, f.make_user())
        urls.append(url)
    task_id = _run(monkeypatch, FakeServer(down=frozenset({"http://emb-b"})))
    stored = db.query("SELECT url FROM posting_embeddings WHERE url = ANY(%s)", (urls,))
    assert len(stored) == 3
    progress = db.query_one("SELECT progress FROM tasks WHERE id = %s", (task_id,))["progress"]
    assert progress["servers"] == ["http://emb-a"]
    assert progress["unreachable"] == ["http://emb-b"]
    assert progress["failed"] == 0


def test_a_server_that_stops_answering_hands_back_its_posting(f, monkeypatch):
    urls = []
    for _ in range(4):
        job_id, url = f.make_ready_job(content=CONTENT)
        f.upload(job_id, f.make_user())
        urls.append(url)

    slept = threading.Event()

    class Sleeps(FakeServer):
        """emb-b reports its slots, then goes to sleep holding a posting;
        emb-a waits for that, so emb-b has taken one before the queue drains."""

        def post(self, url, json, timeout):
            if url.startswith("http://emb-b"):
                slept.set()
                raise core.requests.ConnectionError("asleep")
            assert slept.wait(timeout=10)
            return super().post(url, json, timeout)

    task_id = _run(monkeypatch, Sleeps())
    stored = db.query("SELECT url FROM posting_embeddings WHERE url = ANY(%s)", (urls,))
    assert len(stored) == 4, "every posting emb-b took was embedded on emb-a"
    progress = db.query_one("SELECT progress FROM tasks WHERE id = %s", (task_id,))["progress"]
    assert progress["failed"] == 0
    assert progress["unreachable"] == ["http://emb-b"]


def test_no_server_answering_fails_the_run(f, monkeypatch):
    job_id, _ = f.make_ready_job(content=CONTENT)
    f.upload(job_id, f.make_user())
    with pytest.raises(shared.EmbeddingUnavailable):
        _run(monkeypatch, FakeServer(down=frozenset({"http://emb-a", "http://emb-b"})))


def test_one_run_drains_the_backlog_visible_postings_first(f, monkeypatch, set_config):
    visible, visible_url = f.make_ready_job(content=CONTENT + " visible")
    f.upload(visible, f.make_user())
    hidden = [f.make_ready_job(content=CONTENT + f" hidden {i}")[1] for i in range(3)]
    monkeypatch.setenv(URLS_ENV, "http://emb-a")
    monkeypatch.setattr(posting_embeddings.servers, "_session", FakeServer)
    batches: list[list[str]] = []
    select = posting_embeddings.batches.candidates

    def recorded(model, cap, below, skip=None):
        rows, unreadable, exhausted = select(model, cap, below, skip)
        batches.append([row["url"] for row in rows])
        return rows, unreadable, exhausted

    monkeypatch.setattr(posting_embeddings.batches, "candidates", recorded)

    counts = _direct(set_config, 1)
    stored = {r["url"] for r in db.query("SELECT url FROM posting_embeddings")}
    assert stored == {visible_url, *hidden}
    assert batches[0] == [visible_url], "the visible posting leads, though it is the oldest"
    assert batches[1:4] == [[u] for u in reversed(hidden)], "then the rest, newest first"
    # One batch a posting, and a last one that finds nothing.
    assert counts["batches"] == 5 and counts["written"] == 4


def test_a_posting_nobody_can_see_is_embedded_once(f, monkeypatch):
    _, url = f.make_ready_job(content=CONTENT)
    server = FakeServer()
    _run(monkeypatch, server)
    calls = len(server.embedded)
    assert calls
    f.make_fetch(url, content=CONTENT + " rewritten")
    _run(monkeypatch, server)
    assert len(server.embedded) == calls, "a later page of an unseen posting is not re-selected"


def test_a_run_resumes_the_walk_where_the_last_one_left_it(f, monkeypatch, set_config):
    ids, urls = zip(*(f.make_ready_job(content=CONTENT + f" {i}") for i in range(3)), strict=True)
    make_task(posting_embeddings.KIND, {"below": ids[1], "model": MODEL}, status="done")
    monkeypatch.setenv(URLS_ENV, "http://emb-a")
    monkeypatch.setattr(posting_embeddings.servers, "_session", FakeServer)

    _direct(set_config, 2000)
    stored = {r["url"] for r in db.query("SELECT url FROM posting_embeddings")}
    assert stored == {urls[0]}, "only the postings below the last run's cursor"

    _direct(set_config, 2000)
    stored = {r["url"] for r in db.query("SELECT url FROM posting_embeddings")}
    assert stored == set(urls), "an exhausted walk starts again from the newest"


def test_changing_the_endpoint_stops_a_run_between_batches(f, monkeypatch, set_config):
    for i in range(3):
        f.make_ready_job(content=CONTENT + f" {i}")
    monkeypatch.setenv(URLS_ENV, "http://emb-a")
    monkeypatch.setattr(posting_embeddings.servers, "_session", FakeServer)
    store = posting_embeddings.storage.store

    def then_off(endpoint, rows, calls):
        stored = store(endpoint, rows, calls)
        set_config("embedding_endpoint", {"url": "", "model": "n", "document_prefix": PREFIX})
        return stored

    monkeypatch.setattr(posting_embeddings.storage, "store", then_off)
    counts = _direct(set_config, 1)
    assert counts["batches"] == 1 and counts["written"] == 1


def test_the_next_batch_is_prepared_while_the_servers_embed_this_one(f, monkeypatch, set_config):
    visible, _ = f.make_ready_job(content=CONTENT + " visible")
    f.upload(visible, f.make_user())
    for i in range(3):
        f.make_ready_job(content=CONTENT + f" hidden {i}")
    prepared = threading.Event()
    prepare = posting_embeddings.batches.prepare
    calls = []

    def counting(*args, **kwargs):
        calls.append(args)
        result = prepare(*args, **kwargs)
        if len(calls) == 2:
            prepared.set()
        return result

    class WaitsForTheNextBatch(FakeServer):
        def post(self, url, json, timeout):
            if url.endswith("/v1/embeddings") and len(calls) == 1:
                assert prepared.wait(timeout=10), "batch 2 was not ready during batch 1"
            return super().post(url, json, timeout)

    server = WaitsForTheNextBatch()
    monkeypatch.setattr(posting_embeddings.batches, "prepare", counting)
    monkeypatch.setenv(URLS_ENV, "http://emb-a")
    monkeypatch.setattr(posting_embeddings.servers, "_session", lambda: server)
    counts = _direct(set_config, 1)
    assert counts["written"] == 4
    assert len(server.embedded) == 4, "the visible posting in flight is not selected again"


def test_an_unreadable_visible_posting_fails_once_in_a_run(f, monkeypatch, set_config):
    lost, lost_url = f.make_ready_job(content=CONTENT + " lost")
    f.upload(lost, f.make_user())
    for i in range(3):
        f.make_ready_job(content=CONTENT + f" hidden {i}")
    resolve = texts.page_fetches.resolve

    def flaky(rows, **kwargs):
        if any(row.get("url") == lost_url for row in rows):
            raise texts.PayloadUnavailable("bundle member missing")
        return resolve(rows, **kwargs)

    monkeypatch.setattr(texts.page_fetches, "resolve", flaky)
    monkeypatch.setenv(URLS_ENV, "http://emb-a")
    monkeypatch.setattr(posting_embeddings.servers, "_session", FakeServer)
    # Two a batch: the unreadable posting shares batch 1 with a readable one
    # (a batch that stores nothing ends the run), and is in flight while
    # batch 2 is selected.
    counts = _direct(set_config, 2)
    assert counts["failed"] == 1 and counts["written"] == 3


def test_a_stopped_preparation_reads_and_writes_nothing_more(f):
    f.make_ready_job(content=CONTENT)
    stop = threading.Event()
    stop.set()
    assert (
        posting_embeddings.batches.prepare(
            MODEL, 2000, posting_embeddings._NO_CURSOR, {}, frozenset(), stop
        )
        is None
    )
    assert profiles.refresh_profiles({"acme robotics"}, stop=stop) == 0
    assert db.query("SELECT 1 FROM company_text_profiles") == []


def test_a_walk_exhausted_by_an_empty_batch_starts_again_from_the_top(f, monkeypatch, set_config):
    for i in range(2):
        f.make_ready_job(content=CONTENT + f" {i}")
    monkeypatch.setenv(URLS_ENV, "http://emb-a")
    monkeypatch.setattr(posting_embeddings.servers, "_session", FakeServer)
    _direct(set_config, 2)
    row = db.query_one(
        "SELECT payload FROM tasks WHERE kind = %s ORDER BY id DESC LIMIT 1",
        (posting_embeddings.KIND,),
    )
    assert row is not None and row["payload"]["below"] is None


def test_requests_to_the_embedding_servers_are_not_traced(f, monkeypatch, set_config):
    from opentelemetry.instrumentation.utils import is_instrumentation_enabled

    from api import telemetry

    f.make_ready_job(content=CONTENT)
    monkeypatch.setattr(telemetry, "_tracer", object())
    traced: list[bool] = []

    class Watching(FakeServer):
        def post(self, url, json, timeout):
            if url.endswith("/v1/embeddings"):
                traced.append(is_instrumentation_enabled())
            return super().post(url, json, timeout)

    monkeypatch.setenv(URLS_ENV, "http://emb-a")
    monkeypatch.setattr(posting_embeddings.servers, "_session", Watching)
    _direct(set_config, 2000)
    assert traced == [False]


def test_a_server_that_times_out_hands_its_posting_back(f, monkeypatch, set_config):
    _, url = f.make_ready_job(content=CONTENT)

    class Stalls(FakeServer):
        def post(self, url, json, timeout):
            if url.startswith("http://emb-b"):
                raise core.requests.ReadTimeout("no answer")
            return super().post(url, json, timeout)

    monkeypatch.setenv(URLS_ENV, "http://emb-b,http://emb-a")
    monkeypatch.setattr(posting_embeddings.servers, "_session", Stalls)
    counts = _direct(set_config, 2000)
    assert counts["failed"] == 0
    assert db.query_one("SELECT 1 FROM posting_embeddings WHERE url = %s", (url,))


def test_no_model_embeds_nothing(f, monkeypatch, set_config):
    job_id, url = f.make_ready_job(content=CONTENT)
    f.upload(job_id, f.make_user())
    set_config("embedding_endpoint", {"url": "", "model": ""})
    _run(monkeypatch, FakeServer())
    assert db.query_one("SELECT 1 FROM posting_embeddings WHERE url = %s", (url,)) is None


ABOUT = "Acme Robotics builds warehouse robots used by the largest retailers in the world."
EEO = "Acme Robotics is an equal opportunity employer and values a diverse workforce."


def _posting(role: str) -> str:
    return f"{role} at Acme Robotics\nYou will {role.lower()} every day, owning the {role} roadmap and its delivery.\n{ABOUT}\n{EEO}"


def test_paragraphs_a_company_repeats_across_roles_are_shared_and_one_roles_are_not():
    from core.derivations import company_text

    roles = ["Backend Engineer", "Account Executive", "Data Analyst", "Recruiter"]
    postings = [(r, _posting(r)) for r in roles] + [
        ("Backend Engineer", _posting("Backend Engineer"))
    ]
    titles, shared = company_text.shared_paragraphs("Acme Robotics, Inc.", postings)

    assert titles == 4
    assert {company_text.paragraph_key(ABOUT), company_text.paragraph_key(EEO)} <= shared
    own = company_text.paragraph_key(
        "You will backend engineer every day, owning the Backend Engineer roadmap and its delivery."
    )
    assert own not in shared, "a repost repeats its own role's text; that is not the company's"

    text = company_text.embedding_text(_posting("Data Analyst") * 3, "Acme Robotics, Inc.", shared)
    assert ABOUT not in text and EEO not in text
    assert "acme" not in text.lower() and "the company" in text
    assert "warehouse" not in text, "the shared about-us paragraph is gone"


LICENSE = "RN - Registered Nurse - State Licensure required for this position."
BENEFITS = "Medical, dental and vision coverage from your first day, and a matched 401k."


def test_a_role_requirement_repeated_by_a_few_titles_is_kept_and_unnamed_company_text_is_not():
    """A hospital's nurse titles share their licensure line; it names no
    company and repeats under a few of its titles, so it is the role's. The
    benefits line repeats under most of them without naming the company,
    and is the company's."""
    from core.derivations import company_text

    nurse = ["RN - ICU", "RN - Emergency", "RN - Surgery"]
    other = ["Financial Analyst", "Security Officer", "Lab Technician", "Marketing Coordinator"]
    postings = [(t, f"{t} duties for this team.\n{LICENSE}\n{BENEFITS}") for t in nurse] + [
        (t, f"{t} duties for this team.\n{BENEFITS}") for t in other
    ]
    _, shared = company_text.shared_paragraphs("Mercy Health", postings)

    assert company_text.paragraph_key(LICENSE) not in shared
    assert company_text.paragraph_key(BENEFITS) in shared


def test_masking_the_name_keeps_the_field_words_in_it():
    from core.derivations import company_text

    text = company_text.mask_company(
        "Acme Robotics builds robotics. At Acme we love it. ACME ROBOTICS, INC. hires.",
        "Acme Robotics, Inc.",
    )
    assert "acme" not in text.lower()
    assert "builds robotics" in text


def test_a_posting_left_too_short_by_stripping_is_embedded_as_written():
    from core.derivations import company_text

    shared = {company_text.paragraph_key(ABOUT), company_text.paragraph_key(EEO)}
    text = company_text.embedding_text(f"Intern\n{ABOUT}\n{EEO}", "Acme Robotics", shared)
    assert "warehouse robots" in text


def test_a_company_profile_is_rebuilt_when_it_gains_titles(f):
    for role in ["Backend Engineer", "Account Executive", "Data Analyst"]:
        job_id, _ = f.make_ready_job(content=_posting(role) * 2)
        db.execute(
            "UPDATE jobs SET company = 'Acme Robotics', title = %s WHERE id = %s", (role, job_id)
        )
    assert profiles.refresh_profiles({"acme robotics"}) == 1
    first = db.query_one(
        "SELECT titles FROM company_text_profiles WHERE company_key = 'acme robotics'"
    )
    assert first == {"titles": 3}
    shared = profiles.read_profiles({"acme robotics"})[0]["acme robotics"]
    assert len(shared) == 2
    assert profiles.refresh_profiles({"acme robotics"}) == 0, "nothing new, nothing reread"

    job_id, _ = f.make_ready_job(content=_posting("Recruiter") * 2)
    db.execute(
        "UPDATE jobs SET company = 'Acme Robotics', title = 'Recruiter' WHERE id = %s", (job_id,)
    )
    assert profiles.refresh_profiles({"acme robotics"}) == 1


def test_a_rebuilt_profile_re_embeds_the_postings_it_now_strips(f, monkeypatch):
    first, first_url = f.make_ready_job(content=_posting("Backend Engineer") * 2)
    f.upload(first, f.make_user())
    db.execute(
        "UPDATE jobs SET company = 'Acme Robotics', title = 'Backend Engineer' WHERE id = %s",
        (first,),
    )
    server = FakeServer()
    _run(monkeypatch, server)
    before = db.query_one(
        "SELECT content_hash FROM posting_embeddings WHERE url = %s", (first_url,)
    )
    assert before is not None

    # Two more roles make the company's about-us and EEO text shared.
    for role in ["Account Executive", "Data Analyst"]:
        job_id, _ = f.make_ready_job(content=_posting(role) * 2)
        db.execute(
            "UPDATE jobs SET company = 'Acme Robotics', title = %s WHERE id = %s", (role, job_id)
        )
        f.upload(job_id, f.make_user())
    # The run that embeds them rebuilds the profile; the next one re-selects
    # the posting embedded under the old one.
    _run(monkeypatch, server)
    _run(monkeypatch, server)
    after = db.query_one("SELECT content_hash FROM posting_embeddings WHERE url = %s", (first_url,))
    assert after is not None and after["content_hash"] != before["content_hash"]


def test_a_profile_built_under_an_older_rule_is_rebuilt(f):
    from core.derivations import company_text

    for role in ["Backend Engineer", "Account Executive", "Data Analyst"]:
        job_id, _ = f.make_ready_job(content=_posting(role) * 2)
        db.execute(
            "UPDATE jobs SET company = 'Acme Robotics', title = %s WHERE id = %s", (role, job_id)
        )
    assert profiles.refresh_profiles({"acme robotics"}) == 1
    db.execute("UPDATE company_text_profiles SET rule = %s", (company_text.PROFILE_RULE - 1,))
    assert profiles.refresh_profiles({"acme robotics"}) == 1
    row = db.query_one("SELECT rule FROM company_text_profiles WHERE company_key = 'acme robotics'")
    assert row == {"rule": company_text.PROFILE_RULE}


def test_an_older_rules_profile_is_rebuilt_without_any_new_posting(f, monkeypatch):
    """A rule bump reaches companies whose postings are all embedded: the
    run rebuilds their profiles, and the next run re-selects the postings."""
    from core.derivations import company_text

    job_id, url = f.make_ready_job(content=_posting("Backend Engineer") * 2)
    f.upload(job_id, f.make_user())
    db.execute(
        "UPDATE jobs SET company = 'Acme Robotics', title = 'Backend Engineer' WHERE id = %s",
        (job_id,),
    )
    server = FakeServer()
    _run(monkeypatch, server)
    db.execute("UPDATE company_text_profiles SET rule = %s", (company_text.PROFILE_RULE - 1,))
    calls = len(server.embedded)

    _run(monkeypatch, server)
    rule = db.query_one("SELECT rule FROM company_text_profiles")
    assert rule == {"rule": company_text.PROFILE_RULE}
    _run(monkeypatch, server)
    stamped = db.query_one(
        "SELECT e.profiled_at = p.profiled_at AS current FROM posting_embeddings e "
        "JOIN company_text_profiles p ON p.company_key = 'acme robotics' WHERE e.url = %s",
        (url,),
    )
    assert stamped == {"current": True}, "re-selected and re-stamped under the rebuilt profile"
    assert len(server.embedded) == calls, "its embedded text did not change, so nothing is paid"


def test_the_first_word_of_a_name_alone_does_not_name_the_company():
    from core.derivations import company_text

    assert not company_text.names_company(
        "Advanced degree in Electrical Engineering preferred.", "Advanced Micro Devices, Inc."
    )
    assert company_text.names_company(
        "Advanced Micro Devices is an equal opportunity employer.", "Advanced Micro Devices, Inc."
    )


def test_a_small_companys_shared_duties_under_a_role_heading_are_kept():
    """A company whose few roles are all one kind shares its duties under
    most titles; under a role heading they are the role's, and only the
    benefits under a company heading go."""
    from core.derivations import company_text

    duty = "Build evaluation sets that are representative and reproducible from real workflows."
    perk = "Free meals, coffee and snacks, and a generous learning budget every year."
    titles = [
        "Research Engineer",
        "Member of Technical Staff",
        "ML Engineer, Evals",
        "Founding Engineer",
    ]
    postings = [
        (t, f"{t} for our evals team.\nWhat you'll do:\n{duty}\nBenefits\n{perk}") for t in titles
    ]
    _, shared = company_text.shared_paragraphs("Ambral Labs", postings)

    assert company_text.paragraph_key(duty) not in shared
    assert company_text.paragraph_key(perk) in shared


def test_a_benefits_list_left_inside_one_unclosed_role_section_is_still_the_companys():
    from core.derivations import company_text

    perk = "Competitive offer packages and a defined-benefit pension plan for every employee."
    closed = [
        (t, f"Responsibilities\nRun {t} reports for the clinical teams.\nWhy join us?\n{perk}")
        for t in ["Analyst", "Nurse", "Technician", "Coordinator"]
    ]
    unclosed = [("Scheduler", f"Responsibilities\nRun schedules for the clinical teams.\n{perk}")]
    _, shared = company_text.shared_paragraphs("General Hospital", closed + unclosed)

    assert company_text.paragraph_key(perk) in shared


def _stripped(company: str, posting) -> set:
    from core.derivations import company_text

    titles = ["Engineer", "Analyst", "Technician", "Coordinator"]
    _, shared = company_text.shared_paragraphs(company, [(t, posting(t)) for t in titles])
    return shared


def test_an_eeo_statement_after_an_unclosed_role_section_is_still_the_companys():
    from core.derivations import company_text

    eeo = "We are an equal opportunity employer and welcome applicants of every background."
    shared = _stripped("Acme", lambda t: f"Responsibilities\nRun {t} work for the plant.\n{eeo}")
    assert company_text.paragraph_key(eeo) in shared


def test_about_heading_with_the_short_name_closes_the_role_section():
    from core.derivations import company_text

    blurb = "We are building the evaluation layer that enterprise AI agents run on today."
    shared = _stripped(
        "Ambral Labs, Inc.",
        lambda t: f"What you'll do\nShip {t} evaluation work weekly.\nAbout Ambral\n{blurb}",
    )
    assert company_text.paragraph_key(blurb) in shared


def test_bullets_are_not_headings():
    """A requirement bullet with a role word stays in its section, a bullet
    with a company word does not close it, and pay text under a bullet that
    merely contains a role word is not protected."""
    from core.derivations import company_text

    skill = "Strong written communication skills"
    duty = "Maintain cell lines and run assays for the discovery team every week."
    pay = "Reps earn a base plus uncapped commission with quarterly accelerators."
    shared = _stripped(
        "Acme Bio",
        lambda t: (
            f"Requirements\n{skill}\nExperience with cell culture\n{duty}\n"
            f"Uncapped commissions\n{pay}"
        ),
    )
    assert company_text.paragraph_key(skill) not in shared
    assert company_text.paragraph_key(duty) not in shared
    assert company_text.paragraph_key(pay) not in shared, "it sits in the role section, kept"


class FakeEndpoint:
    """An OpenAI-compatible POST {url}/embeddings: a vector whose first
    component is the length of its input and second 1, `width` wide, with
    the usage OpenAI reports. Records each request's body and headers."""

    def __init__(self, width: int = DIMS):
        self.width = width
        self.bodies: list[dict] = []
        self.headers: list[dict] = []

    def request(self, method, url, timeout, json=None, headers=None, **kwargs):
        assert method == "POST" and url == "http://emb.test/v1/embeddings"
        self.bodies.append(json)
        self.headers.append(headers or {})
        return _Response(
            {
                "data": [
                    {"index": i, "embedding": [float(len(text)), 1.0] + [0.0] * (self.width - 2)}
                    for i, text in enumerate(json["input"])
                ],
                "usage": {
                    "prompt_tokens": 7 * len(json["input"]),
                    "total_tokens": 7 * len(json["input"]),
                },
            }
        )


def _endpoint(set_config, model: str = MODEL, **fields: Any) -> None:
    set_config("embedding_endpoint", {"url": "http://emb.test/v1", "model": model, **fields})


def test_an_endpoint_embeds_a_posting_in_prefixed_chunks_with_its_key(monkeypatch):
    endpoint = Endpoint(
        url="http://emb.test/v1/", model=MODEL, document_prefix="doc: ", chunk_chars=10
    )
    server = FakeEndpoint()
    monkeypatch.setenv("JOBTRACKER_EMBEDDING_API_KEY", "sk-test")
    embedded = shared.embed_text(server, endpoint, "alpha beta gamma delta")

    (body,) = server.bodies
    assert body["model"] == MODEL
    # Cut at the last space in each chunk's second half, so no word is split.
    assert body["input"] == ["doc: alpha beta", "doc: gamma", "doc: delta"]
    assert server.headers == [{"Authorization": "Bearer sk-test"}]
    assert embedded.chunks == 3 and embedded.tokens == 21
    # Averaged by each chunk's length (10, 5, 5), then normalised.
    first = (10 * 15 + 5 * 10 + 5 * 10) / 20
    assert embedded.vector[:2] == pytest.approx(
        [first / math.hypot(first, 1.0), 1.0 / math.hypot(first, 1.0)]
    )


def test_an_endpoint_without_a_key_is_sent_none(monkeypatch):
    monkeypatch.delenv("JOBTRACKER_EMBEDDING_API_KEY", raising=False)
    server = FakeEndpoint()
    shared.embed_text(server, Endpoint(url="http://emb.test/v1", model=MODEL), "text")
    assert server.headers == [{}]


def test_an_endpoint_url_needs_its_model():
    with pytest.raises(ValueError):
        Endpoint(url="http://emb.test/v1")
    with pytest.raises(ValueError):
        Endpoint(url="emb.test", model=MODEL)
    assert Endpoint(model=MODEL).base == ""


def _endpoint_run(monkeypatch, server) -> int:
    monkeypatch.delenv(URLS_ENV, raising=False)
    monkeypatch.setattr(posting_embeddings.servers, "_session", lambda: server)
    task_id = make_task(posting_embeddings.KIND, status="running")
    asyncio.run(posting_embeddings.handle_embed_postings(task_id, {}))
    return task_id


def test_an_endpoints_calls_are_in_the_ledger_priced_as_any_model_call(f, monkeypatch, set_config):
    _, url = f.make_ready_job(content=CONTENT)
    _endpoint(set_config, model="text-embedding-3-small")
    task_id = _endpoint_run(monkeypatch, FakeEndpoint(width=16))

    stored = db.query_one(
        "SELECT model, vector_dims(embedding) AS width FROM posting_embeddings WHERE url = %s",
        (url,),
    )
    assert stored == {"model": "text-embedding-3-small", "width": 16}
    call = db.query_one(
        "SELECT purpose, model, payer, key_source, task_id, prompt_tokens, cost_usd "
        "FROM model_calls"
    )
    # Priced from OpenAI's datasheet (seven tokens round to a cent's
    # millionth), where a model nobody priced would be NULL.
    assert call is not None and call["cost_usd"] is not None
    assert {k: v for k, v in call.items() if k != "cost_usd"} == {
        "purpose": "embedding",
        "model": "text-embedding-3-small",
        "payer": "fleet",
        "key_source": "server",
        "task_id": task_id,
        "prompt_tokens": 7,
    }


def test_a_new_model_embeds_every_posting_again_and_replaces_the_old_vectors(
    f, monkeypatch, set_config
):
    _, url = f.make_ready_job(content=CONTENT)
    _endpoint(set_config, model="first")
    _endpoint_run(monkeypatch, FakeEndpoint(width=8))
    _endpoint(set_config, model="second")
    server = FakeEndpoint(width=12)
    _endpoint_run(monkeypatch, server)

    assert len(server.bodies) == 1, "an unseen posting embedded once per model, not per page"
    row = db.query_one(
        "SELECT model, vector_dims(embedding) AS width FROM posting_embeddings WHERE url = %s",
        (url,),
    )
    assert row == {"model": "second", "width": 12}
    assert db.query("SELECT model, dimensions FROM embedding_models ORDER BY model") == [
        {"model": "first", "dimensions": 8},
        {"model": "second", "dimensions": 12},
    ]


def test_a_model_that_changes_width_or_prefix_under_its_name_is_refused(f, monkeypatch, set_config):
    f.make_ready_job(content=CONTENT)
    _endpoint(set_config)
    _endpoint_run(monkeypatch, FakeEndpoint(width=8))
    _, second = f.make_ready_job(content=CONTENT + " later")

    with pytest.raises(shared.EmbeddingUnavailable, match="name the model differently"):
        _endpoint_run(monkeypatch, FakeEndpoint(width=4))
    _endpoint(set_config, document_prefix="query: ")
    with pytest.raises(shared.EmbeddingUnavailable, match="name the model differently"):
        _endpoint_run(monkeypatch, FakeEndpoint(width=8))
    assert db.query_one("SELECT 1 FROM posting_embeddings WHERE url = %s", (second,)) is None
    # The refused requests were still made, and are in the ledger.
    assert db.query_one("SELECT count(*) AS n FROM model_calls")["n"] == 3


def test_an_endpoint_url_wins_over_a_hosts_llama_servers(f, monkeypatch, set_config):
    """llama-servers serve whatever they were started with, so they never
    embed under the name of a model set for an endpoint."""
    _, url = f.make_ready_job(content=CONTENT)
    _endpoint(set_config)
    monkeypatch.setenv(URLS_ENV, "http://emb-a")
    server = FakeEndpoint()
    monkeypatch.setattr(posting_embeddings.servers, "_session", lambda: server)
    asyncio.run(
        posting_embeddings.handle_embed_postings(
            make_task(posting_embeddings.KIND, status="running"), {}
        )
    )
    assert len(server.bodies) == 1
    assert db.query_one("SELECT 1 FROM posting_embeddings WHERE url = %s", (url,))


def test_a_rate_limited_endpoint_hands_its_postings_back(f, monkeypatch, set_config):
    _, url = f.make_ready_job(content=CONTENT)
    _endpoint(set_config)

    class Limited(FakeEndpoint):
        def request(self, method, url, timeout, json=None, headers=None, **kwargs):
            return _Response({}, status_code=429)

    monkeypatch.delenv(URLS_ENV, raising=False)
    monkeypatch.setattr(posting_embeddings.servers, "_session", Limited)
    counts = _direct(set_config, 2000)
    assert counts["failed"] == 0 and counts["written"] == 0
    assert counts["unreachable"] == ["http://emb.test/v1"]
    assert db.query_one("SELECT 1 FROM posting_embeddings WHERE url = %s", (url,)) is None


def test_a_cut_that_leaves_nothing_sends_no_empty_chunk():
    """A remainder one character over the size that ends in a space is cut
    at that space, with nothing after it to embed."""
    assert shared.chunks("a" * 6000 + " ", 6000) == ["a" * 6000]
    assert shared.chunks("", 6000) == [""]
