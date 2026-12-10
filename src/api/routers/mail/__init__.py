"""Mail inspection and correction routes.

The admin views expose decisions for filtering and drill-down. Corrections
append a newer classification or match rather than editing the earlier row.
The debug, pipeline, message and action modules each group their routes, and
`api.routers.correspondence` assembles those four; `api.mail` provides the
services they call.
"""
