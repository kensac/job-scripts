"""The format and resolver registries hold the same members, in the same
order, with the same rules, as when they lived in their package
initializers (core.fetching.boards and core.fetching.ats). Order is part of
the contract: the first matcher that accepts a URL wins, so a reordering
changes which reader or resolver a URL gets."""

from __future__ import annotations

from core.fetching.ats.resolvers import RESOLVERS
from core.fetching.boards import formats

# (name, reader, the rules ingest applies) for each format, in match order.
FORMATS = (
    ("greenhouse", "read_greenhouse", {"authoritative"}),
    ("lever", "read_lever", {"needs_company", "authoritative"}),
    ("ashby", "read_ashby", {"needs_company", "authoritative"}),
    ("workday", "read_workday", {"needs_company", "authoritative"}),
    ("smartrecruiters", "read_smartrecruiters", {"authoritative"}),
    ("oracle", "read_oracle", {"needs_company", "authoritative"}),
    ("workable", "read_workable", {"needs_company", "authoritative"}),
    ("gem", "read_gem", {"needs_company", "authoritative"}),
    ("rippling", "read_rippling", {"needs_company", "authoritative"}),
    ("avature", "read_avature", {"needs_company", "authoritative"}),
    ("taleo", "read_taleo", {"needs_company", "authoritative"}),
    ("taleo_business", "read_taleo_business", {"needs_company", "authoritative"}),
    ("ukg", "read_ukg", {"needs_company", "authoritative"}),
    ("apple", "read_apple", {"needs_company", "authoritative"}),
    ("bytedance", "read_bytedance", {"needs_company", "authoritative"}),
    ("icims", "read_icims", {"needs_company", "authoritative"}),
    ("jibe", "read_jibe", {"authoritative"}),
    ("ibm", "read_ibm", {"needs_company", "authoritative", "text_needs_browser"}),
    ("goldman", "read_goldman", {"needs_company", "authoritative"}),
    ("amazon", "read_amazon", {"needs_company", "authoritative"}),
    ("google", "read_google", {"needs_company", "authoritative"}),
    ("cognizant", "read_cognizant", {"needs_company", "authoritative"}),
    ("shopify", "read_shopify", {"needs_company", "authoritative"}),
    ("eog", "read_eog", {"needs_company", "authoritative"}),
    ("successfactors", "read_successfactors", {"needs_company", "authoritative"}),
    ("successfactors_portal", "read_successfactors_portal", {"needs_company", "authoritative"}),
    ("eightfold", "read_eightfold", {"needs_company", "authoritative"}),
    ("adp", "read_adp", {"needs_company", "authoritative"}),
    ("adp_myjobs", "read_adp_myjobs", {"needs_company", "authoritative"}),
    ("sitecore_search", "read_sitecore_search", {"needs_company", "authoritative"}),
    ("brassring", "read_brassring", {"needs_company", "authoritative"}),
    ("paylocity", "read_paylocity", {"needs_company", "authoritative"}),
    ("acquiretm", "read_acquiretm", {"needs_company", "authoritative"}),
    ("oleeo", "read_oleeo", {"needs_company", "authoritative"}),
    ("csod", "read_csod", {"needs_company", "authoritative"}),
    ("jazzhr", "read_jazzhr", {"needs_company", "authoritative"}),
    ("jobvite", "read_jobvite", {"needs_company", "authoritative"}),
    ("keka", "read_keka", {"needs_company", "authoritative"}),
    ("bamboohr", "read_bamboohr", {"needs_company", "authoritative", "text_needs_browser"}),
    ("pinpoint", "read_pinpoint", {"needs_company", "authoritative"}),
    ("selectminds", "read_selectminds", {"needs_company", "authoritative"}),
    ("breezy", "read_breezy", {"needs_company", "authoritative"}),
    ("teamtailor", "read_teamtailor", {"needs_company", "authoritative"}),
    ("pageup", "read_pageup", {"needs_company", "authoritative"}),
    ("recruiterflow", "read_recruiterflow", {"needs_company", "authoritative"}),
    ("hibob", "read_hibob", {"needs_company", "authoritative"}),
    ("manatal", "read_manatal", {"needs_company", "authoritative"}),
    ("kula", "read_kula", {"needs_company", "authoritative"}),
    ("recruitee", "read_recruitee", {"needs_company", "authoritative"}),
    ("personio", "read_personio", {"needs_company", "authoritative"}),
    ("homerun", "read_homerun", {"needs_company", "authoritative"}),
    ("paycom", "read_paycom", {"needs_company", "authoritative", "text_needs_browser"}),
    ("applicantpro", "read_applicantpro", {"needs_company", "authoritative", "text_needs_browser"}),
    ("dayforce", "read_dayforce", {"needs_company", "authoritative"}),
    ("hirebridge", "read_hirebridge", {"needs_company", "authoritative"}),
    ("dover", "read_dover", {"needs_company", "authoritative", "text_needs_browser"}),
    ("gusto", "read_gusto", {"needs_company", "authoritative"}),
    ("trinet", "read_trinet", {"needs_company", "authoritative"}),
    ("jobscore", "read_jobscore", {"needs_company", "authoritative"}),
    ("comeet", "read_comeet", {"needs_company", "authoritative", "text_needs_browser"}),
    ("careerplug", "read_careerplug", {"needs_company", "authoritative"}),
    ("clearcompany", "read_clearcompany", {"needs_company", "authoritative"}),
    ("harri", "read_harri", {"needs_company", "authoritative", "text_needs_browser"}),
    ("zoho", "read_zoho", {"needs_company", "authoritative"}),
    ("recruitcrm", "read_recruitcrm", {"needs_company", "authoritative", "text_needs_browser"}),
    ("freshteam", "read_freshteam", {"needs_company", "authoritative"}),
    ("paycor", "read_paycor", {"needs_company", "authoritative"}),
    ("talentlyft", "read_talentlyft", {"needs_company", "authoritative"}),
    ("join", "read_join", {"needs_company", "authoritative"}),
    ("curately", "read_curately", {"needs_company", "authoritative"}),
    ("coveo", "read_coveo", {"needs_company", "authoritative"}),
    ("ycombinator", "read_ycombinator", {"authoritative"}),
    ("radancy", "read_radancy", {"needs_company", "authoritative"}),
    ("paradox", "read_paradox", {"needs_company", "authoritative"}),
    ("phenom", "read_phenom", {"needs_company", "authoritative"}),
    ("markdown", "read_markdown", set()),
)

# (resolver class, resolver name) in the order a posting URL tries them.
RESOLVER_ORDER = (
    ("Greenhouse", "greenhouse"),
    ("Lever", "lever"),
    ("Ashby", "ashby"),
    ("SmartRecruiters", "smartrecruiters"),
    ("Workday", "workday"),
    ("Oracle", "oracle"),
    ("Workable", "workable"),
    ("Gem", "gem"),
    ("Rippling", "rippling"),
    ("ICims", "icims"),
    ("Apple", "apple"),
    ("Goldman", "goldman"),
    ("Ibm", "ibm"),
    ("Adp", "adp"),
    ("AdpMyJobs", "adp_myjobs"),
    ("Ukg", "ukg"),
    ("BrassRing", "brassring"),
    ("Csod", "csod"),
    ("Recruiterflow", "recruiterflow"),
    ("Eightfold", "eightfold"),
    ("GoogleCareers", "google"),
)


def _rules(board_format: formats.BoardFormat) -> set[str]:
    return {
        rule
        for rule in ("needs_company", "authoritative", "text_needs_browser")
        if getattr(board_format, rule)
    }


def test_the_formats_are_registered_in_their_order_with_their_rules():
    assert (
        tuple(
            (board_format.name, board_format.reader.__name__, _rules(board_format))
            for board_format in formats.FORMATS
            if board_format.reader is not None
        )
        == FORMATS
    )
    assert len(formats.FORMATS) == len(FORMATS)


def test_the_rule_sets_are_derived_from_the_formats():
    for rule, names in (
        ("needs_company", formats.NEEDS_COMPANY),
        ("authoritative", formats.AUTHORITATIVE),
        ("text_needs_browser", formats.TEXT_NEEDS_BROWSER),
    ):
        assert names == {name for name, _, rules in FORMATS if rule in rules}


def test_the_resolvers_are_registered_in_their_order():
    assert tuple((type(r).__name__, r.name) for r in RESOLVERS) == RESOLVER_ORDER
