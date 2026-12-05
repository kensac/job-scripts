"""The mail pipeline's background work.

`sync` imports mail (Gmail, archives) and probes credentials; `imap_sync`
reads mailboxes connected over IMAP; `classification` labels each message
with an event; `matching` ties messages to applications and derives
applications from unmatched mail; `pointers` backfills each message's
current-event and current-match pointers.
"""
