"""How many pulls one scheduling cycle takes (api.sources.pull_budget): the
estimate of an unmeasured source, and the order due sources are taken in."""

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
        taken = [source["name"] for source, _ in pull_budget.take(due, 3, seed)]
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
