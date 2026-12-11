"""Batch model calls: the requests, each vendor's transport, and the entry
points that route between them.

`specs` is a request and its result and `progress` what a provider reports of
a batch. `transport` and `collection` carry OpenAI's file batches,
`anthropic_batches` Anthropic's Message Batches and `gemini_batches` Gemini's
Batch API. `dispatch` is what callers use: it submits waves, reads their
progress and collects their results from whichever vendor holds each batch.

This initializer imports nothing, so a caller that needs only a request's
shape does not load every vendor's transport (docs/agents/layers.md, "Package
initializers").
"""
