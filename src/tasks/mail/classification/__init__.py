"""Mail classification: a model labels each stored message with an event.

`handler` claims messages, submits and collects the batch and appends the
events; `spec` is the request text and output shape; `identity` supersedes
self-sent mail without a model; `dates` resolves the dates a message states.
"""
