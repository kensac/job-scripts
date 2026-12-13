"""Model calls made for a person or a task.

`live_calls` makes one structured request and waits for its answer.
`batch_results` holds a task's batched requests and their paid results across
provider batches, with `request_snapshots` resolving the frozen requests.
`access` is the gate a route passes before it spends on a model for a
person. A live check and the verdict row it writes are `api.verdicts`.

This initializer imports nothing, so loading one member does not load the
others (docs/agents/layers.md, "Package initializers").
"""
