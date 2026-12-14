"""Persisted fetching settings and their admin metadata."""

from __future__ import annotations

from typing import Annotated

from pydantic import Field, PositiveInt

from api.config_types import ConfigKey, by_key

# How long a posting whose page fetch came back empty waits before any
# automatic path tries it again, after its first failure. Without it the
# hourly cycle is the retry: 24 attempts a day at the same dead URL from
# every worker. Each further consecutive failure doubles the wait
# (api.page_refresh.fetch_parked_sql).
FETCH_RETRY_AFTER_HOURS = ConfigKey[int](
    key="fetch_retry_after_hours",
    label="First retry of an empty page fetch",
    group="Posting pages",
    unit="hours",
    section="Fetching",
    default=24,
    value_type=PositiveInt,
    help="Hours a posting whose page fetch came back empty waits before any "
    "automatic path tries it again. Each further consecutive failure doubles the wait.",
)

# The longest the doubling wait grows to. A week: with the 24 h base the
# retries land on days 1, 3, 7, 14 and 21, so a page that is down for a
# weekend or blocked for a few days still comes back inside a month.
FETCH_RETRY_MAX_HOURS = ConfigKey[int](
    key="fetch_retry_max_hours",
    label="Longest wait between page retries",
    group="Posting pages",
    unit="hours",
    section="Fetching",
    default=168,
    value_type=PositiveInt,
    help="Longest wait, in hours, between automatic retries of a posting whose "
    "page keeps coming back empty.",
)

# Consecutive empty fetches after which no automatic path tries the page
# again; an admin re-check still does, and a success resets the count.
# Six spans about three weeks under the two defaults above. Before this
# the 3,511 postings that had never fetched averaged 9 attempts and
# reached 50 (production, 2026-10-04), on a flat day each.
FETCH_GIVE_UP_AFTER_FAILURES = ConfigKey[int](
    key="fetch_give_up_after_failures",
    label="Empty fetches before giving up on a page",
    group="Posting pages",
    section="Fetching",
    default=6,
    value_type=PositiveInt,
    help="Consecutive empty fetches after which a posting is unfetchable: no "
    "automatic path retries it until a manual re-check succeeds.",
)

# The longest a board that keeps failing waits between pulls. After the
# k-th failure in a row the wait is the board's own interval times
# 2^(k-1), never less than the interval. Every failure run that ended on
# its own in the 30 days to 2026-10-04 (502s, 403s) ended within 53 hours,
# so a three-day cap still pulls a board that came back within three days
# of its return.
# The hour a daily board is pulled. An age check alone set it to wherever a
# board's first pull landed and could only drift later: in the two days to
# 2026-10-13, 7,740 of the 3,987 daily boards' pulls were queued in one
# evening hour, so their batched verdicts landed the next morning. In the
# instance's time_zone rather than UTC, so the pull stays at the same
# wall-clock hour across daylight saving (api.queue.daily_pull_anchor).
DAILY_INGEST_HOUR = ConfigKey[int](
    key="daily_ingest_hour",
    label="Daily pull hour",
    group="Board pulls",
    unit="hour_of_day",
    section="Fetching",
    default=17,
    value_type=Annotated[int, Field(ge=0, le=23)],
    help="Hour of the day, in the instance's time_zone, at which boards pulled once a day "
    "(or every few days) are pulled. Boards pulled hourly or every few hours are "
    "unaffected. A change applies from the next occurrence of the new hour.",
)

# Each source's pull interval is computed (api.sources.cadence): this after
# a pull that saw a posting appear, come back or close, doubled after
# each pull that saw none, up to ingest_ceiling_hours. Three hours is the
# first step towards discovering a posting within the hour; the ramp is
# in docs/agents/sources-and-boards.md, "Pull cadence".
INGEST_TARGET_HOURS = ConfigKey[int](
    key="ingest_target_hours",
    label="Hours between pulls of a changing board",
    group="Board pulls",
    unit="hours",
    tier="basic",
    section="Fetching",
    default=3,
    value_type=Annotated[int, Field(ge=1, le=168)],
    help="Hours between pulls of a board whose last pull found a posting new, back or "
    "closed. Each pull that finds nothing doubles its interval, up to the ceiling.",
)

# Where a quiet board's doubling stops. Twelve hours at a 3 h target came
# to about 1.5 times the requests of the fixed intervals before it
# (#2161's capacity table: 2,500 requests an hour then).
INGEST_CEILING_HOURS = ConfigKey[int](
    key="ingest_ceiling_hours",
    label="Longest wait between pulls of a quiet board",
    group="Board pulls",
    unit="hours",
    section="Fetching",
    default=12,
    value_type=Annotated[int, Field(ge=1, le=168)],
    help="Longest interval, in hours, between pulls of a board whose pulls keep finding "
    "nothing new. A board's own cap, when set lower, wins.",
    tier="advanced",
)

# The share of the live ingest workers' slot time each scheduling cycle may
# fill with pulls, each pull estimated at how long its source's last pull
# held its slot (api.sources.pull_budget). Half: every pull a cycle enqueues
# is queued at its start, and the fleet's ingest workers kept about 64 percent
# of their slots busy draining one (production, 2026-12-14), so half
# drains within the cycle and leaves room for the other kinds sharing them.
# Served pulls averaged 3 to 3.6 slots of the 19 from 2026-12-07 to 12-13.
INGEST_SLOT_SHARE = ConfigKey[int](
    key="ingest_slot_share",
    label="Share of worker time for board pulls",
    group="Board pulls",
    section="Fetching",
    default=50,
    value_type=Annotated[int, Field(ge=1, le=100)],
    help="Percent of the task slot time of the live workers that pull boards which each "
    "cycle's pulls may take, each pull counted at how long its board's last pull ran. Due "
    "pulls past it wait for the next cycle; pulls past their board's cap or the ceiling go "
    "first. A host's own limit is its request rate and gap, not this.",
    tier="advanced",
)

INGEST_RETRY_MAX_HOURS = ConfigKey[int](
    key="ingest_retry_max_hours",
    label="Longest wait between failing pulls",
    group="Board pulls",
    unit="hours",
    section="Fetching",
    default=72,
    value_type=PositiveInt,
    help="Longest wait, in hours, between pulls of a board whose pulls keep failing. "
    "Each failure in a row doubles the board's interval up to this.",
)

# Failed pulls in a row after which the board is switched off, which
# retires its postings. Eight spans about five days on an hourly board and
# eighteen on a daily one under the cap above. Before this a failed pull
# did not count toward the interval: twelve boards, most answering 404,
# were pulled every hour for up to eleven days, and every board together
# failed 1,509 pulls in the week to 2026-10-04.
INGEST_GIVE_UP_AFTER_FAILURES = ConfigKey[int](
    key="ingest_give_up_after_failures",
    label="Failed pulls before a board is switched off",
    group="Board pulls",
    section="Fetching",
    default=8,
    value_type=PositiveInt,
    help="Failed pulls in a row after which a board is switched off and its postings "
    "retired. Switch it back on once its listings URL is fixed; one more failure "
    "switches it off again, and one success ends the run.",
)

# Every source pulls at least weekly, so 30 days holds several of its
# pulls: one address's good pull that recent still shows the board is up.
INGEST_OTHER_ADDRESS_DAYS = ConfigKey[int](
    key="ingest_other_address_days",
    label="How long another address's pull counts",
    group="Board pulls",
    unit="days",
    section="Fetching",
    fleet=True,
    default=30,
    value_type=PositiveInt,
    help="Days back another address's good pull of a board still shows the board is up. "
    "A 403 on one address while a live address pulled the board this recently is that "
    "address's refusal: the pull goes to another address and no failure counts. "
    "Otherwise the 403 counts toward switching the board off.",
)

# Host -> page fetches per hour, fleet-wide. Empty means no host is paced;
# a host that blocks bursts (www.tesla.com blocked 19 of 32 in a day
# after 12 in an hour) is added here, from the alert, at the rate it
# tolerates. Hosts are data, so none is written into code.
FETCH_HOST_LIMITS = ConfigKey[dict[str, int]](
    key="fetch_host_limits",
    label="Page fetches per host",
    group="Posting pages",
    unit="per_hour",
    section="Fetching",
    default={},
    value_type=dict[str, PositiveInt],
    kind="hosts",
    help="Host to page fetches per hour, fleet-wide. A host that blocks bursts is "
    "drip-fed at this rate instead of being pulled off; the fetch-failure "
    "alert names the host.",
)

# Host -> seconds between LISTING requests per worker process. Workable
# limits by address, and two workers sharing one address measured six
# seconds as not enough and twenty as holding. Read by core.fetching.client through the ingest task.
# "eightfold.ai" paces every Eightfold tenant's pages together, whatever
# domain it serves from, because one WAF fronts them: on 2026-10-05 about
# 110 requests a minute from one address held for ten minutes, and
# thirteen tenants pulled at once with no pace put that address behind a
# captcha on every tenant tried but Microsoft. The limit itself was not
# measured. One second keeps a worker near 60 a minute.
# "myworkdayjobs.com" spaces each Workday tenant's pages this far apart
# per worker (core.fetching.hosts.slot_key): concurrent pulls of different
# tenants on one worker do not wait on each other.
# It had no floor until 2026-11-20, when its pulls came back after four
# days of refusals (core.fetching.client.stdlib_session); the floor is a
# margin, not a measured limit, and the budget still widens on a 429.
INGEST_HOST_PACE_SECONDS = ConfigKey[dict[str, int]](
    key="ingest_host_pace_seconds",
    label="Gap between pulls per host",
    group="Board pulls",
    unit="seconds",
    section="Fetching",
    default={"apply.workable.com": 20, "eightfold.ai": 1, "myworkdayjobs.com": 5},
    value_type=dict[str, PositiveInt],
    kind="hosts",
    help="Host to the smallest gap in seconds between pulls from one address, "
    "and between pages inside a pull. The fleet learns the actual gap per "
    "host and address from refusals (GET /admin/host-budgets); this is the "
    "floor it never goes under, not a ceiling.",
)

# Host -> requests one address's pulls may make to it an hour
# (api.hosts.take, settle, room). Posting reads are not in it: they keep
# to the gap, and the defaults leave room for them. Both defaults are what the
# host served before the computed cadence (#2190) multiplied its load,
# spread over the hour instead of in bursts. "myworkdayjobs.com": about
# 1,450 requests an hour across the fleet before the 2026-12-01 stall,
# 1,264 of them listing requests (#2161) and the rest posting reads; 300
# an hour on each of the four addresses that pull is 1,200 listing
# requests. The stall followed one hour of about 8,000 listing requests
# and 2,841 reads from two addresses. "apply.workable.com": about 42
# listing requests an hour across the fleet before 2026-12-06; it
# refused every address within eight hours of the cadence's 140 an hour
# from one. 15 on each of four is 60 pulls an hour, each one request
# (boards.workable). Raise a rate one step at a time while GET
# /admin/host-budgets shows no refusal streaks.
HOST_REQUESTS_PER_HOUR = ConfigKey[dict[str, int]](
    key="host_requests_per_hour",
    label="Pull requests per host an hour, per address",
    group="Board pulls",
    unit="per_hour",
    section="Fetching",
    default={"apply.workable.com": 15, "myworkdayjobs.com": 300},
    value_type=dict[str, PositiveInt],
    kind="hosts",
    help="Host to the requests one egress address's board pulls may make to it an "
    "hour. A pull takes the address's time for every request it makes, and the "
    "scheduler queues no more pulls than the addresses can make at this rate, so a "
    "host's boards are pulled as often as it allows. Posting reads are not counted "
    "here; they keep to the gap. A host not listed is limited only by its gap.",
)

# Each refusal in a streak doubles the address's hold off the host, up
# to this (api.hosts.refused); the gap itself is slowed at most
# api.hosts.SLOWEST times and eases back within the hour. 900 s
# held every Workday address at one refused pull per 15 minutes from
# 2026-11-16 with no success between them; a host that refuses that far
# apart should be probed about daily, not four times an hour.
HOST_PACE_CAP_SECONDS = ConfigKey[int](
    key="host_pace_cap_seconds",
    label="Longest hold refusals can add",
    group="Board pulls",
    unit="seconds",
    section="Fetching",
    default=86400,
    value_type=PositiveInt,
    help="Longest hold in seconds that refusals can push one address's pulls "
    "from one host to. A refused host is retried at this interval at worst.",
)

# Which engine fetches a posting page after the ATS resolvers decline.
# static_first tries a browserless fetch with a real Chrome fingerprint
# and falls through to the browser unless the page plainly came back
# whole; chromium goes straight to the browser as before. Switchable
# without a roll, so the share each engine serves can be read off the
# content rows (reason 'static' vs 'scraped') and the choice revisited.
FETCH_ENGINE = ConfigKey[str](
    key="fetch_engine",
    label="Page fetch engine",
    tier="basic",
    group="Posting pages",
    section="Fetching",
    default="static_first",
    value_type=str,
    help="Which engine fetches a posting page after the ATS resolvers decline. "
    "static_first tries a browserless fetch and falls back to the browser "
    "unless the page came back whole; chromium goes straight to the browser. "
    "A host that runs without the browser (JOBTRACKER_BROWSER_FETCH=0) always "
    "tries the browserless fetch and stops there.",
    choices=("chromium", "static_first"),
)

# The text-length gate under static_first; see api.fetching.fetch_static
# for the measurement behind 1,500.
STATIC_FETCH_MIN_CHARS = ConfigKey[int](
    key="static_fetch_min_chars",
    label="Shortest page served without a browser",
    group="Posting pages",
    unit="characters",
    section="Fetching",
    default=1500,
    value_type=PositiveInt,
    help="Characters of text a browserless fetch must return to be served instead of the browser.",
)

CONTENT_BACKFILL_PER_CYCLE = ConfigKey[int](
    key="content_backfill_per_cycle",
    label="Unfetched postings fetched per cycle",
    group="Posting pages",
    section="Fetching",
    default=100,
    value_type=PositiveInt,
    help="Never-fetched postings the hourly content backfill fetches per cycle, newest "
    "first. A manual run may pass its own limit.",
)

CONFIG_KEYS = by_key(
    FETCH_RETRY_AFTER_HOURS,
    FETCH_RETRY_MAX_HOURS,
    FETCH_GIVE_UP_AFTER_FAILURES,
    DAILY_INGEST_HOUR,
    INGEST_TARGET_HOURS,
    INGEST_CEILING_HOURS,
    INGEST_SLOT_SHARE,
    INGEST_RETRY_MAX_HOURS,
    INGEST_GIVE_UP_AFTER_FAILURES,
    INGEST_OTHER_ADDRESS_DAYS,
    FETCH_HOST_LIMITS,
    INGEST_HOST_PACE_SECONDS,
    HOST_REQUESTS_PER_HOUR,
    HOST_PACE_CAP_SECONDS,
    FETCH_ENGINE,
    STATIC_FETCH_MIN_CHARS,
    CONTENT_BACKFILL_PER_CYCLE,
)
