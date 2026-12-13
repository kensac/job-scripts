"""Who may spend on AI, and where spend is counted.

`entitlements` resolves what a person may spend and the model config a call
runs on. `cap` is the weekly dollar cap on this instance's keys, `booking`
writes the ledger row for a live call, and `reservations` is the spend a
submitted batch holds until it is collected. `groups` is what each group may
spend and run, the one writer of `group_budgets`.

This initializer imports nothing, so loading one member does not load the
others (docs/agents/layers.md, "Package initializers").
"""
