from __future__ import annotations

from urllib.parse import parse_qs, urlencode, urlparse, urlunparse

from core.fetching.ats import resolvers

TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "ref",
    "source",
    "campaign",
    "fbclid",
    "gclid",
    "_ga",
    "_gl",
    "mc_cid",
    "mc_eid",
    "hsCtaTracking",
    "hsa_",
    "mobile",
    "needsRedirect",
    "width",
    "height",
    "bga",
    "jan1offset",
    "jun1offset",
    "iis",
    "iisn",
    "in_iframe",
    "embed",
    "viewControls",
}
# Matched as prefixes, whatever the case: "hsa_" drops every hsa_* key, and
# "ref" drops "referrer" with it.
_TRACKING_PREFIXES = tuple(p.lower() for p in TRACKING_PARAMS)


def normalize_url(url: str) -> str:
    if not url:
        return url

    canonical = resolvers.canonicalize(url)
    if canonical:
        return canonical

    parsed = urlparse(url)
    query_params = parse_qs(parsed.query, keep_blank_values=True)

    filtered_params = {
        k: v for k, v in query_params.items() if not k.lower().startswith(_TRACKING_PREFIXES)
    }

    new_query = urlencode(filtered_params, doseq=True) if filtered_params else ""

    return urlunparse(
        (
            parsed.scheme,
            parsed.netloc.lower(),
            parsed.path.rstrip("/") or "/",
            parsed.params,
            new_query,
            "",
        )
    )
