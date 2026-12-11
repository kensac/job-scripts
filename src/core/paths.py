from __future__ import annotations

from pathlib import Path

# Not resolve(): under Bazel this file is a symlink into the checkout, and
# following it would read the checkout's alembic.ini rather than the copy the
# test declared as an input.
PROJECT_ROOT = Path(__file__).absolute().parents[2]
