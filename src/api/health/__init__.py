"""Data health: detectors that find a condition, and the alerts that record it.

`detectors` registers and runs every detector, a module per subject
(`sources`, `boards`, `queue`, `fleet`, `silent`, `mail`, `task_models`,
`billing`, `releases`); `alerts` records what they find; `notifications`
decides which open alerts are due a mail. `subjects` says what an alert's
subject is, and `evidence` holds the floors the detectors share.
"""
