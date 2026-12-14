"""How many pulls one scheduling cycle takes (api.sources.pull_budget): the
estimates of an unmeasured source, and the order due sources are taken in."""

from __future__ import annotations

from api.sources import pull_budget


def test_an_unmeasured_source_is_estimated_by_its_format():
    assert (
        pull_budget.estimate("https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/careers/jobs", None)
        == 28
    )
    assert pull_budget.estimate("https://boards-api.greenhouse.io/v1/boards/a/jobs", None) == 1
    assert pull_budget.estimate("https://other.test/jobs.json", None) == 2
    assert (
        pull_budget.estimate("https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/careers/jobs", 7)
        == 7
    )


def test_a_board_is_priced_by_its_time_not_its_requests():
    """Fifty requests that took five seconds cost the cycle five seconds;
    under the old request count one such board took a whole 60-request
    cycle (#2190's ingest_requests_per_minute at 1)."""
    due = [
        {
            "name": f"paged{n}",
            "listings_url": f"https://paged{n}.test/jobs.json",
            "pull_requests": 50,
            "pull_seconds": 5.0,
            "overdue": False,
        }
        for n in range(10)
    ]
    taken = pull_budget.take(due, 20, seed="2026-12-14T03:00")
    assert [cost for _, cost in taken] == [pull_budget.Estimate(50, 5.0)] * 4


def test_an_unmeasured_board_is_priced_by_its_format():
    assert (
        pull_budget.estimate_seconds("https://boards-api.greenhouse.io/v1/boards/a/jobs", None) == 5
    )
    assert pull_budget.estimate_seconds("https://other.test/jobs.json", None) == 10
    assert pull_budget.estimate_seconds("https://other.test/jobs.json", 2.5) == 2.5


def _due(n: int, overdue: frozenset[int] = frozenset()) -> list[dict]:
    return [
        {
            "name": f"s{i:02}",
            "listings_url": f"https://s{i}.test/jobs.json",
            "pull_requests": 1,
            "overdue": i in overdue,
        }
        for i in range(n)
    ]


def test_overdue_sources_go_first():
    due = _due(20, overdue=frozenset({3, 11, 17}))
    for seed in ("2026-12-06T08:00", "2026-12-06T09:00", "2026-12-06T10:00"):
        # Three pulls of an unmeasured format's 10 s.
        taken = [source["name"] for source, _ in pull_budget.take(due, 30, seed)]
        assert sorted(taken) == ["s03", "s11", "s17"]


def test_the_order_is_shuffled_each_cycle_and_fixed_by_the_seed():
    due = _due(20)

    def order(seed: str) -> list[str]:
        return [source["name"] for source, _ in pull_budget.take(due, 100, seed)]

    assert order("2026-12-06T08:00") == order("2026-12-06T08:00")
    assert order("2026-12-06T08:00") != order("2026-12-06T09:00")
    # The input's order does not matter, only the seed: every worker
    # running the pass in one cycle takes the same pulls.
    assert [s["name"] for s, _ in pull_budget.take(list(reversed(due)), 100, "c")] == [
        s["name"] for s, _ in pull_budget.take(due, 100, "c")
    ]
