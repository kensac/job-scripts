"""Text and links reach mail HTML escaped, never as markup."""

from __future__ import annotations

from api import instance, outbound_mail

_sent: list = []


class _Smtp:
    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def starttls(self):
        pass

    def login(self, *args):
        pass

    def send_message(self, msg):
        _sent.append(msg)


def _text(monkeypatch, send):
    _sent.clear()
    monkeypatch.setattr(outbound_mail.smtplib, "SMTP", _Smtp)
    send()
    (msg,) = _sent
    return msg.get_body(("plain",)).get_content()


def _html(monkeypatch, send):
    _sent.clear()
    monkeypatch.setattr(outbound_mail.smtplib, "SMTP", _Smtp)
    send()
    (msg,) = _sent
    return msg.get_body(("html",)).get_content()


def test_a_digest_escapes_scraped_company_and_title(monkeypatch):
    monkeypatch.setattr(instance, "PUBLIC_URL", "https://jobs.example.test")
    job = {"company": "Acme <b>", "title": '<a href="https://x">Apply</a>', "locations": []}
    body = _html(monkeypatch, lambda: outbound_mail.send_digest("p@example.com", [job], "t"))
    assert '<a href="https://x">' not in body
    assert "&lt;a href=&quot;https://x&quot;&gt;" in body
    assert "Acme &lt;b&gt;" in body


def test_a_health_alert_escapes_its_message(monkeypatch):
    alert = {"severity": "warn", "message": "source <img src=x> stopped"}
    body = _html(monkeypatch, lambda: outbound_mail.send_health_alert("a@example.com", [alert]))
    assert "<img" not in body and "&lt;img src=x&gt;" in body


def test_an_invite_escapes_its_link(monkeypatch):
    link = "https://jobs.example.test/?a=1&copy=2"
    body = _html(monkeypatch, lambda: outbound_mail.send_invite("p@example.com", link))
    assert 'href="https://jobs.example.test/?a=1&amp;copy=2"' in body


def test_a_digest_links_under_the_instance_url(monkeypatch):
    monkeypatch.setattr(instance, "PUBLIC_URL", "https://jobs.example.test/tracker")
    job = {"company": "Acme", "title": "Engineer", "locations": []}
    body = _text(monkeypatch, lambda: outbound_mail.send_digest("p@example.com", [job], "tok"))
    assert "Open your board: https://jobs.example.test/tracker\n" in body
    assert "https://jobs.example.test/tracker/unsubscribe?token=tok" in body


def test_a_health_alert_links_the_admin_pages_only_when_the_instance_has_a_url(monkeypatch):
    alert = {"severity": "warn", "message": "source stopped"}
    monkeypatch.setattr(instance, "PUBLIC_URL", "https://jobs.example.test")
    body = _text(monkeypatch, lambda: outbound_mail.send_health_alert("a@example.com", [alert]))
    assert "Admin: https://jobs.example.test/admin" in body
    monkeypatch.setattr(instance, "PUBLIC_URL", None)
    body = _text(monkeypatch, lambda: outbound_mail.send_health_alert("a@example.com", [alert]))
    assert "Admin:" not in body and "source stopped" in body
