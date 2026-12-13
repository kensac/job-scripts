"""Mail as it arrives, before the pipeline reads it.

`importer` streams Gmail mbox and Outlook .olm exports into one message
shape; `html` sanitises stored HTML for display without changing what is
stored; `prefilter` marks mail that looks related to an application, which
orders the classification sweep but never removes a message from it;
`owner_addresses` derives which addresses are the mailbox owner's from how
often each appears.

`html` is the public module. `api.mail` and `tasks.mail`, which take mail in
and read it, are the package's interfaces and use the rest
(docs/agents/layers.md, "Public modules").
"""
