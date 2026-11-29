"""The day window the spend page's statements share, as SQL fragments.

`%(days)s` is the window's length. `INTERACTIVE_CONTEXTS` names the
call contexts a person waits on, whose live calls the batching
diagnostics do not count as batchable.
"""

from api import model_calls

# Legacy batching diagnostics classify contexts, not verified transport history.
INTERACTIVE_CONTEXTS = ("explain", "manual")

_WINDOW_START = "now() - make_interval(days => %(days)s)"
_WINDOW = f"created_at >= {_WINDOW_START}"
# The window's answers, each with its call's usage (model_calls.answers_with_usage).
_ANSWERS = model_calls.answers_with_usage(f"q.{_WINDOW} AND q.model IS NOT NULL")
