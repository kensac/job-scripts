"""Stream Gmail mbox and Outlook .olm archives into one message shape.

The measured Takeout mbox was 4.24 GB and each .olm was about 4.4 GB. The
readers yield messages without indexing or loading an entire archive.

`message` is the shape every reader yields (`ImportedMessage`). `mbox`,
`olm` and `rfc822` read one format each, `archive` picks the reader by file
extension, and `text` cleans headers and bodies for all of them.

This initializer imports nothing, so loading one member does not load the
others (docs/agents/layers.md, "Package initializers").
"""
