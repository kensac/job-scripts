"""Assisted application: resolving a form's fields to a person's answers.

Form resolution is `fields` (the fields the extension reads), `rules`
(which profile fact a label asks for), `profile` (a person's facts),
`options` and `places` (which option an answer picks) and `resolver`, which
resolves a form against the answer bank, the profile and the drafts. The
drafts are `drafting`, `background`, `posting_context`, `writes` and
`fill_answers`; a submit is matched to its fill by `submissions`; `policy`,
`tables` and `report_storage` hold what the extension is allowed, reads and
uploads.

This initializer imports nothing, so loading one member does not load the
others (docs/agents/layers.md, "Package initializers").
"""
