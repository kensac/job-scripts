"""A posting URL's one spelling drops the query keys that track a click."""

from __future__ import annotations

from core.fetching.urls import normalize_url


def test_tracking_keys_are_dropped_by_prefix_whatever_their_case():
    url = (
        "https://careers.example.com/jobs/?id=7&UTM_Source=x&hsa_cam=1&hsCtaTracking=a"
        "&referrer=b&team=core#apply"
    )
    assert normalize_url(url) == "https://careers.example.com/jobs?id=7&team=core"
