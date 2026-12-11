"""Model calls made for a person or a task.

`live_calls` makes one structured request and waits for its answer.
`batch_results` holds a task's batched requests and their paid results across
provider batches, with `request_snapshots` resolving the frozen requests.
`verdicts` runs a live check on a posting and is the one shape of every
verdict row, batched or live, and `access` is the gate a route passes before
it spends on a model for a person.

This initializer imports nothing, so loading one member does not load the
others (docs/agents/layers.md, "Package initializers").
"""
