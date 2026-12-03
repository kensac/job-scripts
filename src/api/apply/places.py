"""Which of a form's options names one of a posting's places.

A form asks which of the posting's locations or offices the person applies
for, in its own words: "NYC" and "Open to relo to NYC" for a posting at "New
York, NY (HQ)" (Ramp), "United States" and "Canada" for a posting in San
Francisco, Toronto and four more cities (Baseten), "San Francisco HQ - 181
Fremont Street" for "San Francisco" (Mercor). Text alone matched 7 of 10 such
questions on 2026-12-02. The posting's place strings are classified into
city, region and country (the locations table), and an option is matched to
those, not to the string.
"""

from __future__ import annotations

from dataclasses import dataclass

from api import db
from api.apply.rules import normalize

# Short names a form uses for a city, by the city's classified name. These are
# names, not guesses: an option that says "NYC" says New York.
_CITY_SHORT = {
    "new york": ("nyc", "new york city", "manhattan"),
    "new york city": ("nyc", "new york", "manhattan"),
    "san francisco": ("sf", "bay area", "sf bay area"),
    "los angeles": ("la",),
    "washington": ("dc", "washington dc", "d c"),
}
# What a form calls a country, by its ISO code.
_COUNTRY_NAMES = {
    "US": ("united states", "united states of america", "usa", "us", "u s"),
    "CA": ("canada",),
    "GB": ("united kingdom", "uk", "england", "great britain"),
    "IN": ("india",),
    "DE": ("germany",),
    "FR": ("france",),
    "IE": ("ireland",),
    "NL": ("netherlands",),
    "SG": ("singapore",),
    "AU": ("australia",),
}


@dataclass(frozen=True)
class PostingPlace:
    text: str
    city: str
    region: str
    country: str
    remote: bool


def posting_places(job_id: int) -> list[PostingPlace]:
    """The posting's place strings with their classifications, in the
    posting's order; an unclassified string keeps its text alone."""
    row = db.query_one("SELECT locations FROM jobs WHERE id = %s", (job_id,))
    texts = [t for t in (row or {}).get("locations") or [] if t and t.strip()]
    if not texts:
        return []
    known = {
        r["text"]: r
        for r in db.query(
            "SELECT text, country, region, city, remote FROM locations WHERE text = ANY(%s)",
            (texts,),
        )
    }
    places = []
    for text in texts:
        r = known.get(text) or {}
        places.append(
            PostingPlace(
                text=text,
                city=(r.get("city") or "").strip(),
                region=(r.get("region") or "").strip().upper(),
                country=(r.get("country") or "").strip().upper(),
                remote=bool(r.get("remote")),
            )
        )
    return places


def country_code(name: str) -> str:
    """The ISO code for a country as a person or form writes it, or ""."""
    low = normalize(name)
    if len(low) == 2 and low.upper() in _COUNTRY_NAMES:
        return low.upper()
    return next((code for code, names in _COUNTRY_NAMES.items() if low in names), "")


def nearest_first(places: list[PostingPlace], region: str, country: str) -> list[PostingPlace]:
    """Places in the person's region first, then their country, then the
    rest, each in the posting's order."""
    region, country = region.upper(), country.upper()

    def rank(p: PostingPlace) -> int:
        if region and p.region == region and (not country or p.country == country):
            return 0
        if country and p.country == country:
            return 1
        return 2

    return sorted(places, key=rank)


def _words(text: str) -> str:
    return f" {normalize(text)} "


def _names(place: PostingPlace) -> list[str]:
    city = normalize(place.city)
    if not city or (place.remote and city == "remote"):
        return []
    return [city, *_CITY_SHORT.get(city, ())]


def _says(option: str, name: str) -> bool:
    return f" {name} " in _words(option)


def pick_place(places: list[PostingPlace], options: list[str]) -> str | None:
    """The option for the first place, in the order given, that an option
    names; else the option naming the first place's country. An option that
    is the place itself beats one that only mentions it ("NYC" over "Open to
    relo to NYC"). None when no option names any of them."""
    for place in places:
        names = _names(place)
        if place.remote:
            names = []
            hits = [
                o
                for o in options
                if _says(o, "remote")
                and any(_says(o, n) for n in _COUNTRY_NAMES.get(place.country, ()))
            ]
        else:
            hits = [o for o in options if any(_says(o, n) for n in names)]
        if hits:
            exact = [o for o in hits if normalize(o) in names]
            return (exact or sorted(hits, key=len))[0]
    for place in places:
        countries = _COUNTRY_NAMES.get(place.country, ())
        hits = [o for o in options if normalize(o) in countries]
        if hits:
            return hits[0]
    return None


def place_text(places: list[PostingPlace]) -> str:
    """The places as alternatives for a text box, in the order given."""
    return " | ".join(p.text for p in places)
