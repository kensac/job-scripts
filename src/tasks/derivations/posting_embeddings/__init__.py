"""Embedding every posting with the instance's embedding model.

`handler` is the `embed_postings` task: it walks the corpus a batch at a time
and embeds each batch on the instance's endpoint or the host's llama-servers.
`batches` selects the postings and prepares their text, `texts` reads a
posting's page text, `profiles` derives each company's shared paragraphs,
`servers` spreads batches over the servers that answer, and `storage` writes
the vectors.

This initializer imports nothing, so loading one member does not load the
others (docs/agents/layers.md, "Package initializers").
"""
