"""When two listings are one job (core.recommendations.JobIdentity), on pairs
read from a production For you ranking (2026-11-29)."""

from __future__ import annotations

import pytest

from core.recommendations import JobIdentity


@pytest.mark.parametrize(
    ("a", "b"),
    [
        # A place, a work arrangement or an intake added by one board.
        (
            ("Cisco", "Software Engineer Embedded Systems I Intern", []),
            ("Cisco", "Software Engineer Embedded Systems I (Intern) - United States", []),
        ),
        (
            ("NinjaOne", "Senior Software Engineer, Java", []),
            ("NinjaOne", "Senior Software Engineer, Java | NinjaOne Remote", []),
        ),
        (
            ("Encore Global", "IT Application Development Intern - Summer 2027", []),
            ("Encore", "IT Application Development Intern", []),
        ),
        (
            ("Oracle", "Principal Engineer (Nashville, TN)", ["Nashville, TN, USA"]),
            ("Oracle", "Principal Engineer", ["Nashville, TN, USA"]),
        ),
        (
            ("Jobgether", "Principal Engineer - Remote (Boston)", ["Boston, MA"]),
            ("Jobgether", "Principal Engineer - Remote (Atlanta)", ["Atlanta, GA"]),
        ),
        (
            ("Applied Materials", "2027 Spring Software Engineer Co-op - Billerica - MA", []),
            ("Applied Materials", "2027 Spring Software Engineer Co-op (Billerica, MA)", []),
        ),
        (
            ("Paccar", "Vehicle Software Integration Engineer Intern", []),
            ("Paccar", "2027 Spring Internship: Vehicle Software Integration Engineer", []),
        ),
        # Punctuation, and one word spelled two ways.
        (
            ("Acme", "Associate Software Engineer \u2013 Remote", []),
            ("Acme", "Associate Software Engineer", []),
        ),
        (
            (
                "State Street",
                "Agentic AI Engineering, Technology Intern - Full-time Internship (Jan - June 2027)",
                [],
            ),
            (
                "State Street",
                "Agentic AI Engineering - Technology Intern - Full-time Internship - Jan - June 2027",
                [],
            ),
        ),
        (
            ("Cadence", "Software Engineering Intern - Circuit Simulation", []),
            ("Cadence Design Systems", "Software Engineer Intern - Circuit Simulation", []),
        ),
        # The employer named in full by one board.
        (
            ("Garmin", "Software Engineering Intern - Web/Mobile", []),
            ("Garmin International, Inc.", "Software Engineering Intern (Web/Mobile)", []),
        ),
        (
            ("The Aerospace Corporation", "2027 Software Systems Engineer Grad Intern", []),
            ("Aerospace", "2027 Software Systems Engineer Grad Intern", []),
        ),
    ],
)
def test_one_job(a, b):
    assert JobIdentity.of(*a).same_job(JobIdentity.of(*b))
    assert JobIdentity.of(*b).same_job(JobIdentity.of(*a))


@pytest.mark.parametrize(
    ("a", "b"),
    [
        # One company's roles, whose scraped pages were 0.93 to 0.99 alike.
        (
            ("Google", "Software Engineer, Knowledge Catalog For AI", []),
            ("Google", "Security Engineer, Enterprise Security", []),
        ),
        (
            ("Micron Technology", "DRAM Design Engineer Intern", []),
            ("Micron Technology", "AI Engineer Platform Intern", []),
        ),
        (
            (
                "Oracle",
                "Lead Principal Reliability Engineer - Mechanical (on-site Nashville, TN)",
                [],
            ),
            (
                "Oracle",
                "Lead Principal Reliability Engineer - Electrical (Nashville, TN on-site)",
                [],
            ),
        ),
        # Levels.
        (
            ("Oracle", "Platform Software Engineer", []),
            ("Oracle", "Principal Platform Software Engineer", []),
        ),
        (
            ("Walmart", "Software Engineer II", []),
            ("Walmart", "Software Engineer III", []),
        ),
        # Two intakes.
        (
            ("Acme", "Software Engineer Intern - Summer 2026", []),
            ("Acme", "Software Engineer Intern - Summer 2027", []),
        ),
        (
            ("Acme", "Software Engineer Co-op - Fall 2027", []),
            ("Acme", "Software Engineer Co-op - Spring 2027", []),
        ),
        # A season alone, or a place name inside a title part that says more,
        # is the job's.
        (("Acme", "Java Spring Developer", []), ("Acme", "Java Developer", [])),
        (
            ("Acme", "Mobile Software Engineer", ["Mobile, AL"]),
            ("Acme", "Software Engineer", ["Mobile, AL"]),
        ),
        (
            ("Acme", "Lead Engineer", ["Lead, SD"]),
            ("Acme", "Engineer", ["Lead, SD"]),
        ),
        # One title at two employers.
        (("PayPal", "Staff Software Engineer", []), ("Visa", "Staff Software Engineer", [])),
        (
            ("CodeRabbit", "Software Engineer Intern", []),
            ("Astro Mechanica", "Software Engineering Intern", []),
        ),
        (
            ("Capital Group", "Senior Machine Learning Engineer", []),
            ("Capital One", "Senior Machine Learning Engineer", []),
        ),
    ],
)
def test_another_job(a, b):
    assert not JobIdentity.of(*a).same_job(JobIdentity.of(*b))
    assert not JobIdentity.of(*b).same_job(JobIdentity.of(*a))


def test_a_title_of_listing_words_alone_names_no_job():
    remote = JobIdentity.of("Acme", "Remote - USA")
    assert not remote.same_job(remote)
