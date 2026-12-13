"""Shared setup and response helpers for filter insight tests."""

from core.verdicts.ledger import add_ai_result


def reject_with_reason(url: str, reason: str, prompt_hash: str, filter_name: str) -> None:
    add_ai_result(
        url,
        "rejected",
        reason,
        "custom",
        prompt_hash=prompt_hash,
        filter_name=filter_name,
    )


def get_rejection_reasons(client, admin_headers, **params):
    resp = client.get(
        "/v1/admin/filter-insights/rejection-reasons",
        params={"min_decisions": 1, **params},
        headers=admin_headers,
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def get_phrasings(client, admin_headers, **params):
    resp = client.get("/v1/admin/filter-insights/phrasings", params=params, headers=admin_headers)
    assert resp.status_code == 200, resp.text
    return resp.json()
