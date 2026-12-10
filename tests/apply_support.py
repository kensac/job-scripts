"""Shared sample profile for assisted application tests."""

from __future__ import annotations


def ada_profile() -> dict:
    return {
        "first_name": "Ada",
        "last_name": "Lovelace",
        "email": "ada@example.com",
        "phone": "+1 555 0100",
        "city": "London",
        "country": "United Kingdom",
        "linkedin": "https://linkedin.com/in/ada",
        "work_authorized": "yes",
        "needs_sponsorship": "no",
        "experience": [{"company": "Analytical Engines", "title": "Engineer", "current": True}],
        "education": [{"school": "Home", "degree": "Bachelor's", "field": "Mathematics"}],
    }


def owner_config():
    """A live configuration on the fleet's key, for a route whose model call
    a test fakes."""
    from api import model_choice

    return model_choice.AIConfig("openai", "test", "owner", "m")
