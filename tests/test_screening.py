import pytest

from api import db
from core import screening
from core.screening import screen

# A recipe is never edited in place (core/screening.py). A failure here means a
# rule, its order, a reason or a default changed: add a new recipe name
# instead, and measure it before anything enforces it.
PINNED = {
    "internship_v1": "19271263cd35ee1b",
    "new_grad_v1": "a44a8ef1573bc1c8",
    "aero_major_v1": "93738b838f66509e",
    "nontechnical_occupations_v1": "6e941463d4697cd6",
    "occupation_words_v1": "fbb7575ba9e69efe",
    "levels_occupations_v1": "7502f5b4775e7de3",
    "levels_roles_occupations_v1": "d982585295f110b1",
    "finance_new_grad_v1": "a2ad2a46a1acf548",
    "finance_new_grad_v2": "e405e39cbd660fab",
    "finance_experienced_v1": "1d57087eb89dd09e",
    "finance_experienced_v2": "90039d35f8e38bc8",
    "finance_experienced_v3": "d27ab8bd27ab2052",
    "software_title_v1": "d02cc1b702a906df",
    "technical_title_v1": "16c4a9e74786769f",
}

# Titles each recipe decides both ways, plus the awkward shapes production
# holds: no title, blank, punctuation, mixed case.
TITLES = [
    None,
    "",
    "   ",
    "Software Engineering Intern",
    "Co-op, Flight Software",
    "PhD Resident - Multiple Teams",
    "Software Engineer - University Hire 2027",
    "Senior Software Engineer",
    "Sr. Mechanical Engineer",
    "Pharmacy Technician",
    "Retail Sales - Part Time",
    "Data Center Technician",
    "Principal Product Manager",
    "Propulsion Engineer I",
    "Structures Analyst - Stress",
    "GN&C Engineer",
    "Systems Engineer - Spacecraft",
    "Account Executive",
    "Registered Nurse (RN) - ICU",
    "Retail Sales Associate - Part Time",
    "Delivery Driver (123) - Main Street",
    "JANITORIAL CLEANER",
    "Phlebotomist II",
    "Data Engineer - Retail Sales Associate Tools",
    "Registered Nurse - Clinical Systems Analyst",
    "Nurse Informatics Engineer",
    "Line Cook",
    "Forklift Operator",
    "Payroll Specialist",
    "Teller, Part Time",
    "Software Engineer II/Sr. Software Engineer",
    "Entry Level & Senior Software Engineer, AI Platform",
    "Member of Technical Staff",
    "Technical Staff: Full Stack Engineer",
    "Staff, Software Engineer",
    "Lead Backend Engineer",
    "Senior or Mid-Level Platform Engineer",
    "Apprentice Electrician",
    "2027 Investment Banking Analyst Program",
    "Summer Analyst - Global Markets",
    "Personal Banker - Main Street Branch",
    "Asset & Wealth Management, Portfolio Manager, Analyst - New York",
    "Relationship Manager",
    "Quantitative Developer",
    "Vice President, Portfolio Management",
    "President, Wealth Management",
    "Senior Tax Manager",
]
SOURCES = ["other", "internships", None]


def test_no_recipe_is_edited_in_place():
    assert {name: screening.digest(name) for name in screening.RECIPES} == PINNED


@pytest.mark.parametrize("recipe", sorted(screening.RECIPES))
def test_the_sql_spelling_decides_every_title_as_python_does(recipe):
    """Candidate selection and verification reach read the SQL; runs and the
    posting path read Python. Both come from one rule list, and this holds the
    generator to it."""
    pairs = [(title, source) for title in TITLES for source in SOURCES]
    rows = db.query(
        "SELECT n, "
        + screening.skips_sql("%(recipe)s::text", title="t.title", source="t.source")
        + " AS skip FROM unnest(%(titles)s::text[], %(sources)s::text[]) "
        "WITH ORDINALITY AS t(title, source, n)",
        {
            "recipe": recipe,
            "titles": [title for title, _ in pairs],
            "sources": [source for _, source in pairs],
            **screening.PARAMS,
        },
    )
    sql = {row["n"] - 1: row["skip"] for row in rows}
    python = {
        n: screen(recipe, title=title, source=source).skip
        for n, (title, source) in enumerate(pairs)
    }
    assert sql == python
    # Each recipe sees both outcomes here, or the comparison proved nothing.
    assert set(python.values()) == {True, False}


def test_a_null_recipe_skips_nothing():
    row = db.query_one(
        "SELECT " + screening.skips_sql("NULL::text", title="'Line Cook'", source="'x'") + " AS s",
        screening.PARAMS,
    )
    assert row is not None and row["s"] is False


def test_each_board_recipe_keeps_its_own_titles_and_skips_the_rest():
    assert not screen("internship_v1", title="Software Engineering Intern", source="other").skip
    assert not screen("internship_v1", title="PhD Resident", source="internships").skip
    assert screen("internship_v1", title="Senior Software Engineer", source="other").skip
    assert not screen("new_grad_v1", title="Software Engineer - University Hire", source="o").skip
    assert screen("new_grad_v1", title="Software Engineering Intern", source="o").reason == (
        "internship_title_signal"
    )
    assert screen("new_grad_v1", title="Principal Product Manager", source="o").skip
    for title in ("Propulsion Engineer I", "GN&C Engineer", "Manufacturing Engineer"):
        assert not screen("aero_major_v1", title=title, source="o").skip, title
    for title in ("Account Executive", "Software Engineer", "Registered Nurse"):
        assert screen("aero_major_v1", title=title, source="o").skip, title


@pytest.mark.parametrize(
    "title",
    [
        "Registered Nurse (RN) - ICU",
        "Retail Sales Associate - Part Time",
        "Delivery Driver (123) - Main Street",
        "JANITORIAL CLEANER",
        "Phlebotomist II",
    ],
)
def test_explicit_unrelated_occupations_are_skipped(title):
    assert screen("nontechnical_occupations_v1", title=title, source=None).skip


@pytest.mark.parametrize(
    "title",
    [
        "",
        "Analyst",
        "Operations Associate",
        "Program Manager",
        "Technician",
        "Device Driver Software Engineer",
        "Data Engineer - Retail Sales Associate Tools",
        "Product Manager - Nurse Platform",
        "Research Scientist",
        "ML Infrastructure Intern",
        "Finance Data Analyst",
        "Registered Nurse - Clinical Systems Analyst",
    ],
)
def test_ambiguous_or_technical_titles_are_reviewed(title):
    assert not screen("nontechnical_occupations_v1", title=title, source=None).skip


def test_occupation_words_yield_to_a_technical_word():
    assert screen("occupation_words_v1", title="Forklift Operator", source=None).skip
    assert not screen("occupation_words_v1", title="Nurse Informatics Engineer", source=None).skip


@pytest.mark.parametrize(
    ("title", "skip"),
    [
        ("Senior Software Engineer", True),
        ("Sr. Backend Engineer", True),
        ("Staff, Software Engineer", True),
        ("Lead Backend Engineer", True),
        ("Software Engineering Intern", True),
        ("Systems Engineering Co-op", True),
        ("Software Engineer II/Sr. Software Engineer", False),
        ("Entry Level & Senior Software Engineer, AI Platform", False),
        ("Senior or Mid-Level Platform Engineer", False),
        ("Member of Technical Staff", False),
        ("Technical Staff: Full Stack Engineer", False),
        ("Software Engineer", False),
        ("Backend Engineer, Payments", False),
        ("Line Cook", True),
    ],
)
def test_levels_occupations_skips_only_a_level_the_filter_rejects(title, skip):
    assert screen("levels_occupations_v1", title=title, source=None).skip is skip


@pytest.mark.parametrize(
    ("title", "skip"),
    [
        ("Pharmacy Technician", True),
        ("Field Service Technician", True),
        ("Retail Sales \u2013 Part Time", True),
        ("Machine Operator", True),
        ("Operations Associate", True),
        ("Senior Software Engineer", True),
        ("Software Engineer, Part-time", False),
        ("Data Center Technician", False),
        ("Platform Operations Associate", False),
        ("Technical Customer Support Specialist", False),
        ("Backend Engineer, Payments", False),
    ],
)
def test_levels_roles_skips_a_role_bar_a_rejects_and_nothing_it_accepts(title, skip):
    assert screen("levels_roles_occupations_v1", title=title, source=None).skip is skip


@pytest.mark.parametrize(
    ("title", "skip"),
    [
        ("2027 Investment Banking Analyst Program", False),
        ("Banking - Capital Markets, Full Time Analyst, New York - USA, 2027", False),
        ("2027 Graduate Financial Analyst - Corporate Finance (Technology)", False),
        ("Asset & Wealth Management, Portfolio Manager, Analyst - New York", False),
        ("Corporate Analyst Development Program - Full-Time Analyst Program", False),
        ("New Grad 2027: Junior Quantitative Trader", False),
        ("Quantitative Developer", False),
        ("Financial Analyst", False),
        ("FP&A Analyst", False),
        ("Credit Analyst", False),
        ("Forecasting, Budgeting & Reporting Analyst", False),
        ("Summer Analyst - Global Markets", True),
        ("Investment Banking Analyst Intern", True),
        ("Senior Quantitative Researcher", True),
        ("Vice President, Credit Risk", True),
        ("Sr. Analyst, FP&A", True),
        ("Finance Manager", True),
        ("Relationship Manager", True),
        ("Software Engineer, Trading Systems", True),
        ("Personal Banker - Main Street Branch", True),
        ("Part Time (30 Hours) Associate Banker", True),
        ("Merrill Advisor Development Program - Financial Advisor: Dallas Market", True),
        ("Background Investigator", True),
        ("Marketing Coordinator", True),
        ("", True),
    ],
)
def test_finance_new_grad_keeps_early_career_finance_titles_only(title, skip):
    assert screen("finance_new_grad_v1", title=title, source=None).skip is skip


@pytest.mark.parametrize(
    ("title", "skip"),
    [
        ("2027 Investment Banking Analyst Program", False),
        ("Corporate Banking Analyst Program", False),
        ("Commercial Banking Leadership Development Program", False),
        ("Retail Banking Leadership Program - Branch Track", False),
        ("Store Leadership Program", True),
        ("Analyst, Restructuring", False),
        ("Consultant - Deals Valuation", False),
        ("Oliver Wyman - Core Consulting Group - Entry-level Consultant", False),
        ("Associate Consultant", False),
        ("Management Consultant - Retail", False),
        ("Business Advisory Analyst", False),
        ("2027 Audit Assistant", False),
        ("Tax Associate", False),
        ("Internal Audit Development Program Analyst/Associate", False),
        ("Financial Analyst", False),
        ("New Grad 2027: Junior Quantitative Trader", False),
        ("Senior Consultant, Strategy", True),
        ("Associate Managing Consultant, Advisors & Consulting Services", True),
        ("Consult Associate Partner Banking", True),
        ("Experienced Financial Analyst", True),
        ("Apprentice, Wealth Management", True),
        ("Summer Analyst - Global Markets", True),
        ("SAP MM Associate Consultant", True),
        ("Oracle Cloud Financials Consultant", True),
        ("Smart Home Consultant", True),
        ("Quality Assurance Associate", True),
        ("Analyst - Payroll, Finance", True),
        ("Treasury Sales Associate I", True),
        ("Personal Banker - Main Street Branch", True),
        ("Software Engineer, Trading Systems", True),
        ("Night Auditor", True),
        ("", True),
    ],
)
def test_finance_new_grad_v2_adds_consulting_audit_and_tax(title, skip):
    assert screen("finance_new_grad_v2", title=title, source=None).skip is skip


@pytest.mark.parametrize(
    ("title", "skip"),
    [
        ("Vice President, Portfolio Management", False),
        ("Senior Financial Analyst", False),
        ("Investment Banking Associate", False),
        ("Director, FP&A", False),
        ("Portfolio Manager III", False),
        ("Quantitative Researcher", False),
        ("Senior Consultant, Strategy", False),
        ("Senior Tax Manager", False),
        ("Managing Director, Leveraged Finance", True),
        ("Chief Financial Officer", True),
        ("President, Wealth Management", True),
        ("Head of Tax", True),
        ("Summer Analyst - Global Markets", True),
        ("2027 Analyst Program - Investment Banking", True),
        ("Senior Software Engineer, Trading", True),
        ("Senior Consultant, IT Strategy", True),
        ("SAP FICO Senior Consultant", True),
        ("Relationship Banker", True),
        ("", True),
    ],
)
def test_finance_experienced_v1_keeps_experienced_finance_without_executives(title, skip):
    assert screen("finance_experienced_v1", title=title, source=None).skip is skip


@pytest.mark.parametrize(
    ("title", "skip"),
    [
        ("Senior Internal Auditor", False),
        ("Staff Auditor II", False),
        ("Auditor", False),
        ("Assurance Experienced Associate", False),
        ("Tax Supervisor - Private Company", False),
        ("Tax Principal, Real Estate", False),
        ("Senior Tax Manager", False),
        ("Night Auditor", True),
        ("Income Auditor", True),
        ("Auditor de Calidad", True),
        ("Senior Quality Auditor", True),
        ("Premium Auditor II", True),
        ("Tax Managing Director, Core Tax Services", True),
        ("Audit Intern", True),
        ("", True),
    ],
)
def test_finance_experienced_v2_reads_auditor_and_tax_levels(title, skip):
    assert screen("finance_experienced_v2", title=title, source=None).skip is skip


@pytest.mark.parametrize(
    ("title", "skip"),
    [
        ("Senior Wealth Investment Advisor", True),
        ("PWM Private Wealth Advisor", True),
        ("Business Banking Sr. Relationship Manager - Pensacola, FL", True),
        ("Regional Banking Relationship Manager IV", True),
        ("RM Business Banking II", True),
        ("Wealth Relationship Manager | DMV Market", True),
        ("Treasury Sales Officer II - Global Payment Solutions", True),
        ("Wealth Management- Trust Officer 4", True),
        ("Sr. Relationship Manager - Global Commercial Banking (Middle Market)", False),
        ("Corporate Banking Relationship Manager - Associate", False),
        ("Business Banking Credit Analyst 4", False),
        ("Business Banking Underwriter IV", False),
        ("Senior Internal Auditor", False),
        ("Vice President, Portfolio Management", False),
    ],
)
def test_finance_experienced_v3_drops_wealth_advisors_and_branch_bankers(title, skip):
    assert screen("finance_experienced_v3", title=title, source=None).skip is skip
