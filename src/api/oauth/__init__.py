"""Per-user OAuth: connecting a mailbox and keeping its grant usable.

`provider` holds the provider's settings, endpoints and typed errors,
`authorization` the consent state and authorization URL, and `grants` the
stored grant: the code exchange, refresh, status, disconnect and revocation.

This initializer imports nothing, so loading one member does not load the
others (docs/agents/layers.md, "Package initializers").
"""
