"""A custom provider base URL must be https to a dotted DNS name: no plain
http, no IP literal, no single-label host (api.ssrf.validate_base_url)."""

from __future__ import annotations

from api import ssrf


def test_validate_base_url_rejects_http():
    assert ssrf.validate_base_url("http://example.com") is not None


def test_validate_base_url_rejects_ip_literal():
    assert ssrf.validate_base_url("https://8.8.8.8/v1") is not None


def test_validate_base_url_rejects_single_label_host():
    assert ssrf.validate_base_url("https://localhost/v1") is not None


def test_validate_base_url_accepts_public_https():
    assert ssrf.validate_base_url("https://api.example.com/v1") is None
