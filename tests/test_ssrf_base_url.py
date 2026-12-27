"""A custom provider base URL must be https to a dotted DNS name: no plain
http, no IP literal, no single-label host (api.ssrf.validate_base_url)."""

from __future__ import annotations

import socket

from api import ssrf


def test_validate_base_url_rejects_http():
    assert ssrf.validate_base_url("http://example.com") is not None


def test_validate_base_url_rejects_ip_literal():
    assert ssrf.validate_base_url("https://8.8.8.8/v1") is not None


def test_validate_base_url_rejects_single_label_host():
    assert ssrf.validate_base_url("https://localhost/v1") is not None


def test_validate_base_url_accepts_public_https():
    assert ssrf.validate_base_url("https://api.example.com/v1") is None


def test_the_pinned_address_is_ipv4_when_the_host_has_one(monkeypatch):
    """The transport connects to this one address, and a host without an IPv6
    route cannot reach an IPv6 one, which here sorts first as a string."""
    monkeypatch.setattr(
        ssrf.socket,
        "getaddrinfo",
        lambda *a, **k: [
            (socket.AF_INET6, socket.SOCK_STREAM, 6, "", ("2606:4700::6810:1", 0, 0, 0)),
            (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0)),
        ],
    )
    assert ssrf.resolve_public_ip("api.example.com") == "93.184.216.34"
