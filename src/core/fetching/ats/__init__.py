"""Posting detail resolvers: one per applicant-tracking system whose
postings can be read from the posting URL alone.

`resolvers` is the registry and what it answers for a posting URL,
`mail_domains` the domains those systems send mail from, and `common` the
contract every resolver keeps. This initializer imports nothing, so loading
one resolver does not load the others (docs/agents/layers.md, "Package
initializers").
"""
