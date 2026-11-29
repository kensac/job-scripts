"""Getting a posting's listing and page, and knowing what the page is.

`boards` pulls a source's listings, one fetcher per board format chosen by
the listings URL; `listings` handles the feeds with no board format (JSON,
Airtable, Jobright). `ats` resolves one posting's detail from its applicant
tracking system, and `scrape` is the browser fetch under the cheaper tiers
(the order is in `api.fetching`). `client` is the shared HTTP session,
`hosts` and `urls` say which host and which canonical URL a posting has,
`redirects` follows shortener links to the posting, `forms` reads an
application form's questions, and `posting` is the shape every fetcher
returns.
"""
