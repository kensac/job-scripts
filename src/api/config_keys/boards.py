"""Persisted boards settings and their admin metadata."""

from __future__ import annotations

from pydantic import PositiveInt

from api.config_types import ColumnState, ConfigKey, SortKey, by_key
from core.pay_screen import PayRecipe
from core.screening import Recipe
from core.verdicts.equivalence import ModelEquivalence
from core.volume_gate import VolumeGate

MANAGED_BOARD_CACHE_WRITES_ENABLED = ConfigKey[bool](
    key="managed_board_cache_writes_enabled",
    label="Prompt caching for managed boards",
    group="Managed boards",
    section="Boards",
    default=True,
    value_type=bool,
    help="Allow the provider's default prompt caching for new managed-board reviews. "
    "Turning this off disables both cache reads and writes on supported models only, "
    "avoiding cache-write premiums for one-off posting text. Unsupported models and "
    "personal filters keep their existing policy. Prompts and decision criteria are unchanged; "
    "submitted requests retain their original policy. Re-enable to restore default caching.",
)

VERIFY_ANSWERS_BOARD_QUESTIONS = ConfigKey[bool](
    key="verify_answers_board_questions",
    label="Answer board questions during verification",
    group="Managed boards",
    section="Boards",
    default=True,
    value_type=bool,
    help="Ask each published managed board's question inside the new-posting verification "
    "request, so the posting text is paid for once instead of once per board. Only boards "
    "on the same model and effort as verification, whose sources, criteria and enforced "
    "gates admit the posting and that have no verdict for it yet. Board runs then reuse "
    "those verdicts. Turning this off restores separate board requests from the next sweep.",
)

# Read by core.tech_scope and the recommendations it serves.
RECOMMENDATION_WINDOW_DAYS = ConfigKey[int](
    key="recommendation_window_days",
    label="Recommendation window",
    group="The board",
    unit="days",
    section="Boards",
    default=30,
    value_type=PositiveInt,
    help="How recent an open posting must be (posted, or first seen when the board gives "
    "no date) to be scoped as tech work and ranked on the For you page. The tech-scope "
    "classifier also learns from postings this recent. A longer window ranks more postings "
    "and scores more each hour.",
)

VERIFY_NEAR_COPY_REUSE = ConfigKey[bool](
    key="verify_near_copy_reuse",
    label="Reuse a near copy's verdicts",
    group="Managed boards",
    section="Boards",
    default=True,
    value_type=bool,
    help="Give a posting its verified twin's verdicts (closed, clearance and every live board "
    "and filter prompt) instead of reading the same text again. A twin is the same source, "
    "title and text once location lines and numbers are removed. The posting's own "
    "location, date and gates still apply. Turning this off asks for every posting again.",
)

VERIFICATION_VOLUME_GATE = ConfigKey[VolumeGate](
    key="verification_volume_gate",
    label="Verification volume gate",
    group="Managed boards",
    kind="json",
    section="Boards",
    default=VolumeGate().model_dump(mode="json"),
    value_type=VolumeGate,
    help="Postings verification skips for the listed boards and filters (exact prompt "
    "hashes in scopes; empty means off). Skips a source with source_min_judged postings "
    "judged in window_days and a keep rate at or below source_max_keep_rate (0 = never "
    "kept), and a source's title judged title_min_judged "
    "times in window_days with no keep by any board or filter, except audit_percent of "
    "their postings, so a source or title that starts producing keeps returns by itself. Also "
    "skips titles naming a listed occupation with no technical word. A posting someone "
    "tracks is always read. A new prompt hash is not listed until added here.",
)

# Read by api.verdict_equivalence. Empty is the keyed-by-model behavior.
VERDICT_MODEL_EQUIVALENCE = ConfigKey[ModelEquivalence](
    key="verdict_model_equivalence",
    label="Models whose verdicts count as each other's",
    group="Managed boards",
    section="Boards",
    default=ModelEquivalence().model_dump(mode="json"),
    value_type=ModelEquivalence,
    kind="json",
    help="Groups of models whose verdicts count as each other's, so switching between them "
    "keeps the answers already held instead of judging every posting again. Each group is "
    '{"kind": "custom" or "verify", "models": [...]}: custom covers filter and managed-board '
    "verdicts; verify covers closed and clearance re-checks of an unchanged page. Each verdict still records the model that gave it. Add a group only "
    "after measuring the two models agree about as often as one model agrees with itself "
    "across two runs. Removing a group makes the next runs ask again.",
)

# Seeded from filter_review_gate's enforced title scopes by acbc00862b2b.
TITLE_SCREENS = ConfigKey[dict[str, str | None]](
    key="title_screens",
    label="Title screens",
    group="Filters",
    kind="json",
    section="Boards",
    default={},
    value_type=dict[str, Recipe | None],
    help="Exact board or filter prompt hash to the title screen (core/screening.py) "
    "its candidates leave out. A posting the screen skips is never chunked, read or "
    "judged for that prompt, and writes nothing; removing a hash returns its postings "
    "on the next run. A prose edit changes the hash and so drops the screen. Search "
    "presets carry their own screens (core/search_presets.py); an entry here for the "
    "same hash wins, and null turns the preset's screen off.",
)

PAY_SCREENS = ConfigKey[dict[str, str | None]](
    key="pay_screens",
    label="Pay screens",
    group="Filters",
    kind="json",
    section="Boards",
    default={},
    value_type=dict[str, PayRecipe | None],
    help="Exact filter prompt hash to the pay screen (core/pay_screen.py) that answers "
    "its pay bar from the posting's stated figures. A posting the screen settles is "
    "rejected for that prompt without a model call. A prose edit changes the hash and "
    "so drops the screen. Search presets carry their own (core/search_presets.py); an "
    "entry here for the same hash wins, and null turns the preset's screen off.",
)

# Groups whose filter saves re-judge the board at once. Closed by default:
# three edits on one new account cost 10.27 dollars in a day
# (2026-09-08), so for everyone else an edit waits for the hourly
# sweep at batch price. "*" opens it to everyone.
FILTER_REJUDGE_ON_CHANGE_GROUPS = ConfigKey[list[str]](
    key="filter_rejudge_on_change_groups",
    label="Groups whose filter edits re-judge at once",
    group="Filters",
    section="Boards",
    default=[],
    value_type=list[str],
    kind="groups",
    help="Groups whose filter saves re-judge the whole board at once; "
    'everyone else waits for the hourly sweep. "*" means everyone.',
)

# Groups whose members may start a filter run by hand. Closed by default, so
# only admins can: a run re-judges every posting in the catalog against a
# prompt, and it is the most expensive thing a button can do. The hourly
# sweep still re-judges everyone's board at batch price, so a person who
# cannot press Run is not stuck, only slower. "*" opens it to everyone.
FILTER_RUN_GROUPS = ConfigKey[list[str]](
    key="filter_run_groups",
    label="Groups that may run a filter by hand",
    tier="basic",
    group="Filters",
    section="Boards",
    default=[],
    value_type=list[str],
    kind="groups",
    help="Groups whose members may start a filter run by hand. "
    "Admins always may. Everyone else waits for the hourly sweep. "
    '"*" means everyone.',
)

# How the board is ordered before anybody touches a header. Two keys,
# because one is not enough: date_posted is what a person actually wants
# (newest postings first), but 5,814 of 117,460 postings carry no
# date_posted and 339 of the 1,976 on one person's board do, measured
# 2026-09-11. Every sort here is NULLS LAST, so those 17 percent would
# sink together into one arbitrary block. added_at breaks that tie with
# the next best thing we know, when we first saw it.
#
# added_at alone was the old default and is worse than it sounds: it is a
# catalog-load timestamp, so the 58,000 postings the reseed of 09-04 and
# 09-05 brought in ordered the top of the board by a database rebuild for
# days. A lens still overrides this; it is only the starting order.
BOARD_DEFAULT_SORT = ConfigKey[list[SortKey]](
    key="board_default_sort",
    label="Default board order",
    group="The board",
    kind="json",
    section="Boards",
    default=[{"key": "date_posted", "dir": "desc"}, {"key": "added_at", "dir": "desc"}],
    value_type=list[SortKey],
    help="How the board is ordered before a person sorts it or picks a lens. "
    "Keys come from the board's sortable columns; later entries break ties.",
)

# The board a person sees before they touch a column: a layout taken
# from real use on 2026-09-09 (order, hidden columns, pins, widths; no
# sort, the lenses own that). Served by GET /user/settings when the row
# holds no layout, so a new account and a reset both start here; the
# column chooser still shows any hidden column.
BOARD_DEFAULT_COLUMN_LAYOUT = ConfigKey[list[ColumnState]](
    key="board_default_column_layout",
    label="Default column layout",
    group="The board",
    section="Boards",
    default=[
        {"colId": "company", "hide": False, "pinned": "left", "width": 160},
        {"colId": "size", "hide": True, "width": 120},
        {"colId": "location", "hide": False, "width": 150},
        {"colId": "comp", "hide": False, "width": 130},
        {"colId": "source", "hide": True, "width": 120},
        {"colId": "ats", "hide": True, "width": 130},
        {"colId": "url", "hide": False, "width": 110},
        {"colId": "title", "hide": False, "width": 210},
        {"colId": "terms", "hide": True, "width": 170},
        {"colId": "recruiter", "hide": True, "width": 140},
        {"colId": "connection1", "hide": True, "width": 150},
        {"colId": "connection2", "hide": True, "width": 150},
        {"colId": "documents", "hide": True, "width": 140},
        {"colId": "added_at", "hide": False, "width": 130},
        {"colId": "date_posted", "hide": False, "width": 130},
        {"colId": "date_applied", "hide": False, "width": 140},
        {"colId": "waiting", "hide": True, "width": 110},
        {"colId": "status", "hide": False, "width": 220},
        {"colId": "notes", "hide": True, "width": 200},
        {"colId": "row_actions", "hide": False, "pinned": "right", "width": 44},
    ],
    value_type=list[ColumnState],
    kind="columns",
    help="Column state a board starts with before the person changes a column: "
    "AG Grid column state entries (colId, hide, pinned, width).",
)

# Minutes between recomputes of every person's board membership. A
# preference write recomputes within a minute regardless; this is how
# long a new verdict waits to reach a board: minutes, never a day.
BOARD_REFRESH_MINUTES = ConfigKey[int](
    key="board_refresh_minutes",
    label="Board refresh interval",
    group="The board",
    unit="minutes",
    section="Boards",
    default=3,
    value_type=PositiveInt,
    help="Minutes between recomputes of every person's board; a preference change recomputes sooner.",
)

CONFIG_KEYS = by_key(
    MANAGED_BOARD_CACHE_WRITES_ENABLED,
    VERIFY_ANSWERS_BOARD_QUESTIONS,
    RECOMMENDATION_WINDOW_DAYS,
    VERIFY_NEAR_COPY_REUSE,
    VERIFICATION_VOLUME_GATE,
    VERDICT_MODEL_EQUIVALENCE,
    TITLE_SCREENS,
    PAY_SCREENS,
    FILTER_REJUDGE_ON_CHANGE_GROUPS,
    FILTER_RUN_GROUPS,
    BOARD_DEFAULT_SORT,
    BOARD_DEFAULT_COLUMN_LAYOUT,
    BOARD_REFRESH_MINUTES,
)
