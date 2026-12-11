"""Resume text and revision storage.

`text_versions` stores a resume's text as ordered, immutable parts,
`revisions` keeps the previous resume before a write replaces it, and
`attachment` names the file a resume is attached under.

This initializer imports nothing, so loading one member does not load the
others (docs/agents/layers.md, "Package initializers").
"""
