"""Payloads held in object storage instead of the operational database.

`objects` writes and reads immutable, verified bundles; `listings` resolves a
listing's text and raw record, inline or by reference; `blob_parts` stores
the parts of an uploaded file.
"""
