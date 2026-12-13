"""Posting detail resolvers: one per applicant-tracking system whose
postings can be read from the posting URL alone.

`resolvers` is the registry and what it answers for a posting URL,
`mail_domains` the domains those systems send mail from, and `common` the
contract every resolver keeps. A vendor whose board API returns a posting's
JSON keeps the one function that reads its text in its own module
(`greenhouse.greenhouse_text`, `lever.lever_text`, ...), shared by the
resolver, which fetches one posting by URL, and the listing fetcher in
core/fetching/boards/, which gets the same JSON for every posting in one
call: the text a listing stores is exactly the text a resolver would have
fetched for it, so the per-posting fetch is not needed.

This initializer imports nothing, so loading one resolver does not load the
others (docs/agents/layers.md, "Package initializers").
"""
