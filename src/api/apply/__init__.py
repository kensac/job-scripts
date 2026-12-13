"""Assisted application: resolving a form's fields to a person's answers.

Form resolution is `fields` (the fields the extension reads), `rules`
(which profile fact a label asks for), `profile` (a person's facts),
`options` and `places` (which option an answer picks) and `resolver`, which
resolves a form against the answer bank, the profile and the drafts. The
drafts are `drafting`, `background` and `posting_context`; `policy` and
`tables` hold what the extension is allowed and reads.

Every write to the package's tables is here, so a route and a task share it:
`writes` (a job's answers and the drafting tasks), `answer_bank`,
`fill_answers` (opening a fill and its fields' answers), `submissions`
(recording a submit) and `report_storage` (page reports).

This initializer imports nothing, so loading one member does not load the
others (docs/agents/layers.md, "Package initializers").
"""
