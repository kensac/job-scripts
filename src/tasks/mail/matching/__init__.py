"""Mail matching: tie each message to one of the person's applications.

`handler` runs the stages in their required order; `sweep` decides pending
messages and detaches kinds that cannot belong to an application; `derived`
creates applications from unmatched mail and repairs their date floors.
"""
