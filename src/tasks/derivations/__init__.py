"""Facts a model derives from data already held, run by one shared sweep.

Each module registers one `Derivation` (`compensation`, `requirements`,
`job_profiles`, `embeddings`, `locations`) with its own candidate selection
and storage; `sweep` is the one execution path; `tasks.DERIVATIONS` lists
them. `local_embeddings` embeds postings with a model served on the fleet's
own hardware, as a task of its own.
"""
