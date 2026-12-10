"""A person's own job mail: reading it in, classifying it and matching it to
their applications.

Messages arrive from Gmail (`gmail`), IMAP (`imap`, `imap_accounts`) or an
archive (`archive_import`) and are stored once (`store`). `events` writes
what each says and `match` ties it to an application, `current` reads the
row in force for both, and `pipeline` derives what the mail means for a
person's board. Mail this instance sends is `api.outbound_mail`.
"""
