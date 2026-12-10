"""Two bugs that had not fired, and the stall a guard makes silent.

Both were found by measurement and neither had produced a wrong number yet.
They are here because what kept each one harmless was a property of the
provider - batches being small, or a collection never being retried - rather
than anything in this code.
"""

from __future__ import annotations

import json

from api import db
from tests.client_support import admin_headers as admin_headers
from tests.client_support import client as client
from tests.factories import f as f


def _park(kind: str, hours: float = 0.5, batch_ids: list[str] | None = None) -> int:
    payload = json.dumps({"batch_ids": batch_ids} if batch_ids else {})
    row = db.query_one(
        "INSERT INTO tasks (kind, payload, status, started_at) "
        "VALUES (%s, %s::jsonb, 'awaiting_batch', now() - make_interval(secs => %s)) "
        "RETURNING id",
        (kind, payload, int(hours * 3600)),
    )
    assert row is not None
    return row["id"]


def _batch(
    purpose: str, requests: int, failed: int, hours: float = 1.0, model: str = "gpt-5-mini"
) -> None:
    db.execute(
        "INSERT INTO ai_batches (provider_batch_id, purpose, model, requests, completed, "
        "failed_count, status, submitted_at) VALUES (%s, %s, %s, %s, %s, %s, 'completed', "
        "now() - make_interval(secs => %s))",
        (
            f"b-{purpose}-{model}-{requests}-{failed}-{hours}",
            purpose,
            model,
            requests,
            requests - failed,
            failed,
            int(hours * 3600),
        ),
    )


class TestVerifyNewDoesNotOverlapItself:
    """verify_new batches and parks, and its predicate - jobs with no verdict -
    stays true while the batch is in flight. Two sweeps never select at once;
    a parked one no longer blocks the next, which skips what it submitted.
    """

    def _schedule(self):
        from api.worker import schedule_ingest_cycle

        schedule_ingest_cycle()

    def _verify_tasks(self):
        return db.query("SELECT id, status FROM tasks WHERE kind = 'verify_new' ORDER BY id")

    def test_a_cycle_enqueues_it_when_nothing_is_in_flight(self, f):
        self._schedule()
        assert len(self._verify_tasks()) == 1

    def test_a_parked_sweep_does_not_block_the_next(self, f):
        # It excludes what the parked one submitted instead (tasks.verify._in_flight).
        parked = _park("verify_new")
        self._schedule()
        assert len(self._verify_tasks()) == 2 and self._verify_tasks()[0]["id"] == parked

    def test_a_cycle_does_not_enqueue_it_while_one_is_running(self, f):
        db.execute(
            "INSERT INTO tasks (kind, payload, status) VALUES ('verify_new', '{}'::jsonb, 'running')"
        )
        self._schedule()
        assert len(self._verify_tasks()) == 1


class TestAStalledSweepIsVisible:
    """Every batched sweep now refuses to start while one of its own is in
    flight. That stops double payment and makes a stuck task a SILENT stall -
    the sweep simply never runs again. This is what says so.
    """

    def _alerts(self):
        from api.health import detectors

        return [f for f in detectors.detect() if f["kind"] == "batch_parked_too_long"]

    def test_a_task_parked_within_the_window_is_not_an_alert(self, f):
        """Inside the window, waiting is what a batch is supposed to do."""
        _park("extract_comp", hours=1)
        assert self._alerts() == []

    def test_a_task_parked_past_the_window_is_critical(self, f):
        from core.batch import completion_window_seconds

        _park("extract_comp", hours=completion_window_seconds() / 3600 + 2)
        alerts = self._alerts()
        assert len(alerts) == 1
        assert alerts[0]["severity"] == "critical"
        assert alerts[0]["subject"] == "extract_comp"

    def test_the_message_says_the_sweep_is_not_running(self, f):
        """The consequence, not just the symptom - 'parked' means nothing to
        someone who does not know a guard stops the next one starting."""
        from core.batch import completion_window_seconds

        _park("verify_new", hours=completion_window_seconds() / 3600 + 2)
        assert "not running at all" in self._alerts()[0]["message"]

    def test_the_threshold_is_the_providers_own_window(self, f, monkeypatch):
        """Derived, not picked: inside the window the provider has promised
        nothing yet, and past it both it and poll_batches have failed."""
        import core.batch

        _park("extract_comp", hours=7)
        assert self._alerts() == []
        monkeypatch.setattr(core.batch, "completion_window_seconds", lambda batch_id=None: 6 * 3600)
        assert len(self._alerts()) == 1

    def test_a_gemini_batch_is_allowed_its_48_hours(self, f):
        """Gemini expires a job at 48 hours; its 24-hour target is best effort."""
        _park("extract_comp", hours=30, batch_ids=["batches/abc"])
        assert self._alerts() == []
        _park("classify_mail", hours=50, batch_ids=["batches/def"])
        alerts = self._alerts()
        assert [a["subject"] for a in alerts] == ["classify_mail"]
        assert "48h completion window" in alerts[0]["message"]

    def test_each_kind_is_its_own_alert(self, f):
        from core.batch import completion_window_seconds

        over = completion_window_seconds() / 3600 + 2
        _park("extract_comp", hours=over)
        _park("classify_mail", hours=over)
        assert {a["subject"] for a in self._alerts()} == {"extract_comp", "classify_mail"}


class TestABatchThatFailedEveryRequestIsVisible:
    """A 499-request mail_classify batch failed every request on 2026-09-02 and
    its task closed 'done' with no error, because collection succeeded at
    collecting nothing. Zero tokens and zero cost are correct - nothing ran -
    so the spend ledger cannot see it either. Nothing reported it at all.
    """

    def _alerts(self):
        from api.health import detectors

        return [f for f in detectors.detect() if f["kind"] == "batch_failed_whole"]

    def test_a_batch_that_failed_every_request_is_critical(self, f):
        _batch("mail_classify", requests=499, failed=499)
        alerts = self._alerts()
        assert len(alerts) == 1
        assert alerts[0]["severity"] == "critical"
        assert alerts[0]["subject"] == "mail_classify"

    def test_a_batch_that_succeeded_is_not_an_alert(self, f):
        _batch("mail_classify", requests=499, failed=0)
        assert self._alerts() == []

    def test_a_partial_failure_is_a_different_event_and_does_not_alert(self, f):
        """A batch fails WHOLE when the submission is rejected. Some requests
        failing means bad inputs, which is not certainly a defect - and giving
        it a failure-rate threshold would be inventing one."""
        _batch("mail_classify", requests=499, failed=498)
        assert self._alerts() == []

    def test_an_empty_batch_is_not_a_whole_failure(self, f):
        """0 = 0 satisfies failed_count = requests arithmetically and is not a
        failure of anything."""
        _batch("mail_classify", requests=0, failed=0)
        assert self._alerts() == []

    def test_it_stops_alerting_once_the_work_can_no_longer_be_resubmitted(self, f):
        """Bounded to one completion window, like the parked detector: inside
        it the batch can still be resubmitted, so the alert is actionable."""
        from core.batch import completion_window_seconds

        _batch(
            "mail_classify", requests=499, failed=499, hours=completion_window_seconds() / 3600 + 2
        )
        assert self._alerts() == []

    def test_the_message_says_why_nothing_else_reports_it(self, f):
        _batch("extract_comp", requests=10, failed=10)
        message = self._alerts()[0]["message"]
        assert "done" in message and "no cost" in message

    def test_each_model_is_its_own_alert(self, f):
        """One model rejecting a parameter is the case this exists for, so a
        second model failing must not be folded into the first."""
        _batch("extract_comp", requests=10, failed=10, model="gpt-5-mini")
        _batch("extract_comp", requests=10, failed=10, model="gpt-5.6-luna")
        assert {a["detail"]["model"] for a in self._alerts()} == {"gpt-5-mini", "gpt-5.6-luna"}


class TestAlertSubjectKind:
    """An alert's subject is not one kind of thing: two detectors put a source
    in it, one a host, one a provider and user, one a task kind. The dashboard
    linked all of them to the sources page, which is right for two of five.
    """

    def test_each_detector_declares_what_its_subject_is(self):
        from api.health import subjects

        assert subjects.subject_kind_for("ats_text_collapse") == subjects.SUBJECT_SOURCE
        assert subjects.subject_kind_for("extraction_failing") == subjects.SUBJECT_HOST
        assert subjects.subject_kind_for("oauth_token_invalid") == subjects.SUBJECT_PROVIDER_USER
        assert subjects.subject_kind_for("batch_parked_too_long") == subjects.SUBJECT_TASK_KIND
        assert subjects.subject_kind_for("batch_failed_whole") == subjects.SUBJECT_PURPOSE

    def test_a_purpose_is_not_a_task_kind(self):
        """batch_failed_whole's subject is the spend ledger's purpose
        ("mail_classify"); the task kind is "classify_mail". Declaring it
        SUBJECT_TASK would link to a task kind that does not exist."""
        from api.health import subjects

        assert subjects.SUBJECT_PURPOSE != subjects.SUBJECT_TASK

    def test_generated_rate_spike_kinds_are_matched_by_shape(self):
        """They are built per check_type, so listing them would mean a new
        check_type silently losing its link."""
        from api.health import subjects

        assert subjects.subject_kind_for("closed_rate_spike") == subjects.SUBJECT_SOURCE
        assert subjects.subject_kind_for("clearance_rate_spike") == subjects.SUBJECT_SOURCE

    def test_an_unknown_kind_gets_no_subject_kind(self):
        """None rather than a default: a wrong link is worse than no link,
        which is the whole reason this exists."""
        from api.health import subjects

        assert subjects.subject_kind_for("something_added_later") is None

    def test_every_detector_this_module_emits_is_mapped(self):
        """A detector without an entry renders as plain text - honest, but it
        should be a decision rather than an oversight."""
        import inspect
        import re

        from api.health import detectors, subjects

        emitted = set(re.findall(r'"kind": "([a-z_]+)"', inspect.getsource(detectors)))
        unmapped = {k for k in emitted if subjects.subject_kind_for(k) is None}
        assert not unmapped, f"detectors with no subject_kind: {unmapped}"

    def test_the_admin_endpoint_annotates_open_alerts(self, client, admin_headers):
        from api.health import alerts, subjects

        alerts.record(
            [
                {
                    "kind": "batch_parked_too_long",
                    "subject": "extract_comp",
                    "severity": "critical",
                    "message": "m",
                    "detail": {},
                }
            ]
        )
        body = client.get("/v1/admin/health", headers=admin_headers).json()
        assert body["open"][0]["subject_kind"] == subjects.SUBJECT_TASK_KIND


class TestPollBatchesDoesNotPileUp:
    """A poll is idempotent and stateless - it reports on whatever is open
    right now - so a second one waiting behind the first has nothing of its
    own to do. Eleven had queued behind an hour of scraping, and each would
    hold a worker slot when it ran, competing with the collection of batches
    already paid for.
    """

    def _schedule(self):
        from api.worker import schedule_ingest_cycle

        schedule_ingest_cycle()

    def _polls(self):
        return db.query("SELECT id, status FROM tasks WHERE kind = 'poll_batches' ORDER BY id")

    def test_one_is_enqueued_when_none_is_waiting(self, f):
        self._schedule()
        assert len(self._polls()) == 1

    def test_a_second_is_not_enqueued_from_a_later_bucket(self, f):
        """Across buckets is the case that matters. The dedupe key already
        stops two polls in the same bucket, so a test that calls the scheduler
        twice in one minute passes without the guard - which is what my first
        version of this test did."""
        db.execute(
            "INSERT INTO tasks (kind, payload, status, dedupe_key) "
            "VALUES ('poll_batches', '{}'::jsonb, 'pending', 'pollbatch:an-earlier-bucket')"
        )
        self._schedule()
        assert len(self._polls()) == 1

    def test_a_second_is_not_enqueued_while_one_is_running(self, f):
        db.execute(
            "INSERT INTO tasks (kind, payload, status) "
            "VALUES ('poll_batches', '{}'::jsonb, 'running')"
        )
        self._schedule()
        assert len(self._polls()) == 1

    def test_a_finished_poll_does_not_block_the_next(self, f):
        """The guard must not stop polling altogether - a parked task waits on
        it, and batches expire."""
        db.execute(
            "INSERT INTO tasks (kind, payload, status, finished_at) "
            "VALUES ('poll_batches', '{}'::jsonb, 'done', now())"
        )
        self._schedule()
        assert len(self._polls()) == 2
