"""Facts a model derives from data already held, run by one shared sweep.

Each module registers one `Derivation` (`compensation`, `requirements`,
`locations`) with its own candidate selection and storage; `sweep` is the
one execution path; `tasks.registry.DERIVATIONS` lists them.
`posting_embeddings` embeds postings with the instance's embedding model, as
a task of its own.
"""
