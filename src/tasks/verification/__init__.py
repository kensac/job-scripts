"""Whether a posting is closed and whether it requires a clearance.

`questions` builds the request and hashes its exact submitted shape, the one
part both sweeps share. The new-posting sweep selects uncleared postings
(`selection`), reuses verified near copies (`near_copies`) and records new
verdicts (`new_postings`). `reverification` refreshes standing verdicts from
current pages and reuses an answer only to the identical question.
`tasks.registry` registers each sweep's handlers from the module that
defines them.
"""
