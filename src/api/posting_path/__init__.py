"""The path one posting took to each board and filter, and where it stopped.

Each stage reports whether it reads a stored record or evaluates a current
rule. `assembly` builds the path for a person or an administrator from the
stages: `catalog` (admission, stored text and verification), `gates`
(criteria, volume, title and verdict decisions) and `consumers` (managed
boards, filters and the personal board). `verdict_provenance` reads where a
verdict came from, and `models` holds the response shapes.

This initializer imports nothing, so loading one member does not load the
others (docs/agents/layers.md, "Package initializers").
"""
