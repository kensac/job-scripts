from __future__ import annotations

import json

from tools.evaluation import answer_eval, run_answer_eval

from api import db
from api.apply import drafting
from tests.factories.jobs import make_fetch, make_job
from tests.factories.users import make_user
from tests.resume_support import seed_text_resume


def _answer(user_id: int, job_id: int, key: str, question: str, required: bool = False) -> None:
    db.execute(
        "INSERT INTO application_answers (user_id, job_id, key, question, required) "
        "VALUES (%s, %s, %s, %s, %s)",
        (user_id, job_id, key, question, required),
    )


def _posted_job(title: str) -> int:
    job_id = make_job(company="Acme", title=title)
    url = db.query_one("SELECT url FROM jobs WHERE id = %s", (job_id,))["url"]
    make_fetch(url, content=f"{title}: build the payments platform. " * 20)
    return job_id


class TestCases:
    def test_distinct_questions_with_their_posting_and_siblings(self):
        user = make_user()
        posted = _posted_job("Platform Engineer")
        unread = make_job(title="Data Engineer")
        _answer(user, posted, "q1", "Why Acme?", required=True)
        _answer(user, posted, "q2", "Tell us about a project you are proud of.")
        _answer(user, unread, "q3", "Why Acme ?")
        _answer(user, unread, "q4", "What would you build first?")

        cases = answer_eval.sample_cases(user, 10, "s1", 30)

        # The unread posting's questions are left out: one repeats a drawn
        # question, and neither has posting text to judge fit against.
        assert {c["question"] for c in cases} == {
            "Why Acme?",
            "Tell us about a project you are proud of.",
        }
        why = next(c for c in cases if c["key"] == "q1")
        assert why["required"] is True
        assert why["siblings"] == ["Tell us about a project you are proud of."]
        assert "payments platform" in why["posting"]
        assert answer_eval.sample_cases(user, 10, "s1", 30) == cases

    def test_the_draft_request_is_the_productions(self):
        user = make_user()
        seed_text_resume(user, "main", "Built a ledger.")
        w = drafting.writer(user, None)
        assert w is not None
        case = {
            "question": "Why Acme?",
            "company": "Acme",
            "title": "Eng",
            "posting": "P",
            "required": True,
            "siblings": ["Why Acme?", "What did you build?"],
        }
        assert drafting.draft_input(case) == drafting.question_input(
            "Why Acme?", "Acme", "Eng", "P", required=True, siblings=case["siblings"]
        )
        assert w.instructions == drafting.system_text(
            drafting.rules(), None, drafting.candidate(user, None)
        )


class TestMeasures:
    def test_reuse_counts_sentences_shared_across_answers(self):
        shared = "I cut database load by seventy five percent with a cache"
        assert answer_eval.reuse([f"{shared} at THON.", f"At Loop and {shared}."]) > 0.5
        distinct = [
            "I rendered the city in three dimensions with tiles.",
            "We moved the judging system onto a managed database last fall.",
        ]
        assert answer_eval.reuse(distinct) == 0
        assert answer_eval.reuse(["Only one answer here."]) is None

    def test_stock_phrases(self):
        assert answer_eval.stock_phrases("I'm drawn to this. What excites me most is X.") == 2
        assert answer_eval.stock_phrases("I built a ledger.") == 0

    def test_summary_separates_empty_answers_from_judged_ones(self):
        results = [
            {"arm": "a", "case_id": "1", "answer": "Built a ledger.", "cost_usd": 0.01},
            {"arm": "a", "case_id": "2", "answer": "", "cost_usd": 0.01},
        ]
        judged = {
            "answers_question": 4,
            "specific": 4,
            "grounded": 5,
            "fits_posting": 3,
            "voice": 4,
            "length": 4,
            "overall": 4,
            "advance": True,
            "unsupported_claims": [],
            "empty_ok": None,
            "note": "",
        }
        empty = {**judged, "overall": 1, "advance": False, "empty_ok": True}
        summary = answer_eval.summarize(results, {("a", "1"): judged, ("a", "2"): empty})["a"]
        assert summary["empty"] == 1
        assert summary["empty_judged_right"] == 1
        assert summary["judge_mean_of_written"]["overall"] == 4
        assert summary["advance_of_written"] == "1 of 1"
        assert summary["cost_usd"] == 0.02


class TestCli:
    def test_cases_then_a_dry_run_sends_nothing(self, tmp_path, capsys):
        user = make_user()
        seed_text_resume(user, "main", "Built a ledger.")
        _answer(user, _posted_job("Platform Engineer"), "q1", "Why Acme?")
        out = tmp_path / "cases"
        assert (
            run_answer_eval.main(["cases", "--user", str(user), "--seed", "s1", "--out", str(out)])
            == 0
        )
        assert json.loads((out / "meta.json").read_text())["n"] == 1
        capsys.readouterr()
        assert (
            run_answer_eval.main(
                [
                    "run",
                    "--cases",
                    str(out),
                    "--arm",
                    "claude-haiku-5-5@low",
                    "--label",
                    "t",
                    "--out",
                    str(tmp_path / "run"),
                ]
            )
            == 0
        )
        plan = json.loads(capsys.readouterr().out)
        assert plan["cases"] == 1 and plan["max_cost_usd"] > 0
        assert not (tmp_path / "run").exists()
