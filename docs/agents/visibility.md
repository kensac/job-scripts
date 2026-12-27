# Visibility and ownership

Who sees which posting, who owns a row, and the response shapes every list
endpoint keeps to.

## Mail reads and corrections stay person-scoped

A person's mailbox list, message detail, candidate picker and conversation
routes belong under `api.routers.mail`. Keep mailbox filtering in `mailbox`,
assignment in `message_assignment`, history and manual classification in
`message_detail`, and thread reads in `conversations`. Both thread reads and
thread assignment use the provider-derived key in `conversation_identity`.
Never group by subject or sender.

**Check ownership before reading or changing a message.** Object routes use
`api.mail.store.owned_message`; mailbox and conversation queries constrain
`email_messages.user_id` to the authenticated person. A conversation key may
exist for another person, so the key alone never grants access. Keep manual
classification as an append-only correction.

## The working set is scope, not visibility

Two tables, two questions.

`user_job_working_set` is what a person's filters picked. `materialize_passing`
writes it and `demote_closed` prunes it. Paid scope (`core/reach.py`
`ON_A_BOARD`) reads it plus person rows, and the re-verification sweep finds
its candidates in it, leaving out a pair the person acted on. It does not make
a posting visible: FULL admits a picked posting only through its structural
branch. Deleting a pair removes nothing from anybody's board.

`user_jobs` is what a person did: a status, a note, a date, a hide, or a
tracking stamp (`person_touched_at`). A row with a status, a note or a date
applied is visible whatever the criteria or the verdicts say. Nothing writes
an empty machine row here; a legacy all-default row is working-set
membership, not person state.

`tests/test_worker_board.py` pins the two apart.

## Visibility is computed, never evaluated on read

Job visibility is one predicate, spelled once (`api.board.visibility.FULL`), and it
is COMPUTED. A worker runs it per person into `board_visible`. Every board
read, per-object route and requirements slice then goes through
`api.board.visibility.FAST`, a lookup. Evaluated per read, it cost 2 to 7
seconds a sort.

Membership changes when a preference changes or a verdict lands, so a
preference write asks for a recompute within a minute, and the scheduler asks
every `board_refresh_minutes` (persisted config, default 3) for everyone the
predicate can admit anything for: a subscription, any `user_jobs` row or an
upload. A users row with none of those is skipped; one such row drew 825
recomputes in a day for zero rows. Neither asks while a recompute for that
person is pending (`visibility.RECOMPUTE_PENDING`): the pending one reads
everything as of when it runs. A running one does not count, because it may
have read the board before the change. Without this a queue that fell behind
held 66 pending recomputes for three people on 2026-10-10. A posting the
person uploaded or acted on is visible without waiting.

**Never write a fresh "can this user see this" predicate, and never evaluate
FULL on a request.** The board task's materialise and candidate queries share
`criteria.SQL` and the structural gates with `FULL` and must stay consistent
with it.

**A recompute writes only the rows that changed.** `visibility.store` deletes
the members that left, inserts the ones that joined and leaves the rest alone,
in one transaction under the person's advisory lock (7001, user_id). Replacing
the whole set rewrote 1.28M rows and 3.97 GB of WAL in 36 hours on 2026-10-03
for boards that had barely moved; an unchanged board now costs one row.

So a `board_visible` row's `computed_at` is when that posting joined the board,
not when the board was computed. The recompute's own time is
`board_visible_recomputes`, one row per person. Read it through
`visibility.computed_at` or `visibility.COMPUTED_AT`, never `MAX(computed_at)`
over the rows: the reader takes the later of the two, which is what a writer
that replaces every row would have reported, and is still correct while such a
writer runs beside this one. A person with no rows reads as never computed.
`tests/test_board_visible_diff.py` pins all of it, including that writer.

**A managed board rebuild writes the same way.**
`managed_boards.replace_projection` brings `managed_board_jobs` to the
run's answer in one statement: delete the members that left, update the ones
whose sort moved, insert the ones that joined. It runs inside the
transaction that holds the board row `FOR UPDATE` under the revision check, so
two rebuilds of one board never interleave and a public list reader sees the
old board until the new one commits. Deleting and reinserting every row cost
78k of each on a 1,332-row table by 2026-10-10. `projected_at` is when the
posting joined; the rebuild's own time is `managed_boards.projection_updated_at`.
`tests/test_managed_board_projection_diff.py` keeps the old writer as the
oracle and checks a reader during an open rebuild.

`api.managed_boards.configuration` owns a board's definition: create, edit
under the expected revision, the bootstrap boards, and the new revision when
a source the board reads leaves the catalog. The board's sources are written
through `api.sources.selection` in the same transaction.
`api.managed_boards.selection` owns candidate and verification-question selection.
`api.managed_boards.admission` plans a run, stores its verified candidates
outside a transaction, then takes the sponsor's advisory lock (7002,
sponsor_user_id), locks the board, and rechecks the board revision, active
task, and sponsor reservation before inserting the task. The allowance is the
sponsor's across all their boards, so the board lock alone let two of one
sponsor's boards both pass; sponsor before board is the one order.
`tests/test_managed_board_sponsor_budget.py` interleaves two admissions. Publish only
after that transaction commits. `api.managed_boards.records` owns run summaries,
token accounting, and the projection write. `api.managed_boards` keeps the
public entry points stable. A moved check must retain its original transaction
boundary and must not drop stored candidate data or verdicts.

`FAST` enumerates the three authorized ID sets first: computed membership,
uploads, and acted-on rows. `UNION` deduplicates overlaps before joining jobs
and the current user's private state. Keep this set-first shape: an OR over
the whole catalog makes a small board scan unrelated postings. The regression
in `tests/test_board_read_plan.py` checks examined catalog rows rather than
elapsed time. Predicates, totals, facets and per-object checks still consume
the same `FAST` template.

## A board row is a grant only when the person acted on it

A picked posting is bookkeeping, not a decision, so it obeys the whole
predicate like any other posting: the person's criteria (locations, posted
date) and the verdicts. Re-checking only the criteria left rejected postings
on boards after a filter changed its answer.

A status, a note or a date applied is a decision, and the row is theirs
whatever the criteria or the verdicts say.

## The criteria are the first paid rung

A person's criteria (`user_settings.criteria`: a posted-after date, a rolling
`max_age_days`, included and excluded places) are applied by the same SQL
in two places: the board membership and the filter's candidate selection.
So a posting outside the criteria is never sent to the filter model, and
the criteria are the cheapest place to narrow spend. The verify and comp
sweeps run on every verified-open posting regardless, because their results
are shared across people. The rolling window reads the date the board gave
the posting and falls back to the day the catalog first saw it, so an
undated posting still expires.

**One enabled filter per person.** Enabling a second is refused (409
`ONE_FILTER`, naming the one that is on) on create, on turning it on and on
adopting a preset; a disabled second may exist. One prompt holds every
condition, and a new account's first pass judges the whole open catalog
once per enabled filter (23,000 postings and 10 dollars for one account on
2026-09-08), so the rule is a cost rule as much as a product one. When the
shared weekly budget is spent, every refusal says so in numbers (spent of
cap, counted over the last seven days) and names the way past it: the person's own key,
under AI & keys, which has no cap and is billed to them; the frontend's
onboarding checklist carries that as its fifth step.

**"Is this person an admin" has one answer: `api.identity.is_admin(groups)`.**
It reads `JOBTRACKER_ADMIN_GROUPS` (default `jobtracker-admins`), and
`require_admin` is that test as a route dependency.
Code never names the group: the seed that needs it (the uncapped group
budget) reads `api.identity` too.

**A non-admin's board keeps postings at most 30 days old.** The age window
(`criteria.max_age_days`) is 30 when a non-admin saves criteria without one
and 30 at most; a wider value is refused at the write (400 `MAX_AGE_DAYS`)
by `PUT /user/settings`. Admins (the `JOBTRACKER_ADMIN_GROUPS` groups) keep
the full range. Checked at the write only; a stored value is what applies. `GET /user/usage` carries both caps as `limits`
(`enabled_filters`, `max_age_days`, null for an admin) beside the weekly
allowance, so the Usage page states every limit in one place instead of
each surfacing only as a refusal.

**A run may go past the shared cap without the cap moving.** A
`run_filter` or `run_all_filters` task row written by hand with
`ignore_budget: true` in its payload, and the chunks it splits into, load
their entitlement with the weekly cap lifted for that run alone, the spend
still recorded in `model_calls`. No route sets the flag. Raising
`group_budgets.weekly_token_budget` for a run and putting it back is not the
tool for this.

**Everyone reaches the shared key unless the default says otherwise.** A
person whose groups hold no `group_budgets` row runs on the instance's keys
under `default_weekly_token_budget` (app_config, default 1,000,000 tokens a
week, the capped model policy), so a new built-in account works without an
administrator first assigning a group. Any group budget of theirs replaces
the default; zero turns the default off, leaving such people on their own
key. `api.budget.entitlements._grants` is the one place that decides, and
the admin user detail says which applied (`entitlements.by_default`). The
queries that pick whose work to run (verification and pay demand, scheduled
filter runs) read the same grant through
`api.budget.entitlements.entitled_sql`; a copy of the predicate there left
people on the default out of every one of them.

**A filter save does not re-judge the board unless the person's group is in
`filter_rejudge_on_change_groups`** (app_config, default `[]`, `"*"` for
everyone). Three edits on one new account cost 10.27 dollars in a day
(2026-09-08): every save queued a full live run under the new hash while the
previous run kept judging under the old one. Outside the list a save returns
`run_blocked: "DEFERRED"` with the sentence the page shows, and the hourly
ingest sweep judges the board under the new hash at batch price; the person's
Run button still runs it at once. The board thins to acted-on rows until
verdicts land, because visibility keys on the current hash; carrying old
verdicts across an edit is the larger change this flag defers.

**The instance decides whether the clearance check applies at all.**
`clearance_check_enabled` (off by default) is read through
`api.clearance_check`. Verification asks the question and stores the
verdict either way, because it rides in the closed check's request (about a
tenth of verification spend, 2026-12-05) and a check switched on later must
not hide every posting until the catalog is asked again. Off, the verdict is
absent to every reader, never a pass: `clearance_check.set_aside` sets
aside the gate for every person's board and every managed board whatever
their `bypass_sponsorship_filter`, `verdicts.reads.verified_open` binds
`%(clearance_check)s` so the extractors read restricted postings, a public
list ignores `hide_restricted`, and job detail and the posting path leave
the verdict out. `GET /user/settings` carries `clearance_check_enabled` so
the settings page can say the person's toggle changes nothing.

**A managed board decides its own clearance gate.** Board candidates pass
the same structural gates as a person's board, closed and clearance, with
`managed_boards.bypass_sponsorship_filter` standing where a person's
`bypass_sponsorship_filter` does (default false). The closed gate always
holds. Bypass is for a field the restriction defines rather than narrows:
94 of 117 decided aerospace-titled postings in the week to 2026-10-05 were
rejected on clearance, citizenship or ITAR. A viewer of a published list can
take those rows back out with `hide_restricted=true`, which drops a posting
whose latest clearance verdict is a rejection and keeps one with no verdict.

**A published list filters by the tracker's place and company picks.** The
public list takes `place`, `not_place`, `company` and `not_company`, each
repeatable, and compiles them with the same rules as the board's place and
company column filters (`api.board.column_filters`), so a pick means the same
thing on both. `with_facets=true` returns the place, company and terms counts
on the list under every other filter but the field's own, which is what the
public page builds its menus from instead of the loaded page.

**Every title screen is a named recipe in `core/screening.py`.** A recipe
decides from title and source alone. It is an ordered rule list that `screen`
reads in Python and `skips_sql` writes as SQL, so the two spellings come from
one source, and `tests/test_screening.py` holds them equal on every recipe. A
recipe is never edited in place: the same test pins a digest of each, and a
different rule is a new name, measured before anything enforces it. The board
title gates, the screens `title_screens` names per prompt hash and the
verification volume gate's occupation list are separate recipes there, kept
separate because each was measured against its own consumers; widening one to
another's list is a measured change of its own.

A filter's screen may encode what its own prompt rejects, measured on that
prompt's verdicts and then by a paired re-run of the filter on postings the
screen would skip. `levels_occupations_v1` (user 1's pay_tier_200_resume_match)
adds internships and titles naming only a rejected level (senior, staff,
principal, lead) to `nontechnical_occupations_v1`; a title naming a second,
accepted level stays the model's call. `levels_roles_occupations_v1` adds
its Bar A roles (technician, field, operations, operator, part-time and other
hourly titles) when the title names nothing the prompt accepts (engineer,
software, data, platform, product, analyst and the like); support-desk titles
stay the model's, because it kept one.

**A posting a screen skips leaves the candidates.** A skip writes no verdict,
so a screen applied after selection meets the same posting on every run (on
2026-10-10, 3,501 of 3,802 filter batch chunks in 7 days read pages only to
skip them again).
Each screen applies where candidates are chosen: `tasks.filtering.personal_runs._run_filters`
per filter, `managed_boards.admission._plan` per board run (the run payload records
`title_screens`), and `verification_candidates.reachable` per target. It is
evaluated on every run, so switching it off returns the posting on the next.

**A pay screen answers a filter's pay bar from the posting's own figures.**
`pay_screens` maps an exact filter prompt hash to a named rule in
`core/pay_screen.py`. In a batched filter chunk, once page text is in hand and
before anything is submitted, a posting the rule settles is stored as
rejected under that prompt and model with config_name `filter-pay-screen` and
no call; unlike a title skip it writes the verdict, because it needs page text
that planning does not read, and an unanswered posting would be chunked again
every run. A rule answers only when every dollar figure is under the bar, a
yearly-scale range is stated, and no range is tied to a place (a range for
listed states says nothing about the rest). It is listed only after it settles
no keep that a re-run of the same request keeps: stated_base_under_150k_v1
settled 1,638 of 12,000 rejects and one of 1,906 keeps (Anduril, $114,000 top,
which the request itself rejected 5 of 5 times on re-asking).

**A backfill names its postings and passes the screens.** A screened posting
has no verdict, so its path records nothing. To buy one, name the postings:
`verify_new` with a `urls` payload verifies them past the reachability gate
(`verification_reachability_gate_enabled`, on by default; its readers are
`verification_candidates.TARGETS`: an entitled person's enabled filter, a
person without a filter, whose board is their subscriptions inside their
criteria, and a published managed board)
and the per-cycle cap (`tasks.verification.selection.listed_sql`). A `run_filter_batch_chunk`
built from an explicit job list never meets the filter's title screen. Every
other condition still applies: available, a verdict missing, not in flight,
page text present.

**A board's title gate is the cheap rung before the model.** A gate that is
set is enforced; there is no shadow mode. A recipe's recall is measured
before a board names it, as a query: run `skips_sql` over the postings the
board has judged and count the keeps it would have dropped. Measured on Tech
Internships 2026-10-05, `internship_v1` skips
96.7% of calls and dropped 7 of 1,494 model keeps. `aero_major_v1` would drop
70 of the Aerospace board's 268 keeps and `new_grad_v1` 59 of Tech New Grad's
1,068 (2026-10-07), so neither is enforced.

**A board for a new field is gated before it has keeps to measure against.**
With no verdicts under its prompt, recall is checked against the field's
known postings instead: list the early-career programs the catalog holds at
the field's employers and read every one the recipe skips. `finance_new_grad_v1`
(Finance New Grad) keeps a finance title at an early-career level and skips
internships, senior, manager and partner titles, software and engineering
titles that are not quant work, and branch, retail-banking and advisor-sales
titles. On production 2026-11-01, over 14 days of postings from Tech New
Grad's sources, it passed 1,281 available postings inside the board's
criteria (about 90 a day) out of 225,613 new postings. Of 2,247 live
analyst, associate and program titles at 100 named banks and funds in 30
days it skipped 1,438; a sample of 80 skips held branch bankers, client
service, operations and technology roles, and one FP&A title ("Forecasting,
Budgeting & Reporting Analyst") that the recipe now keeps.
`finance_new_grad_v2` widens it to the board's full scope: consulting,
audit and tax, restructuring, valuation, and banking leadership programs.
A consultant title is judged when it names an early-career level or a
business discipline, and skipped when it names technology implementation
work (SAP, Salesforce, cloud, data). Sales, accounts payable and
receivable, payroll, claims, customer service and quality assurance titles
go with the branch ones, and "Experienced", managing consultant and
associate partner titles with the levels. On production 2026-11-01, over
the board's 61,624 available postings inside its criteria, it passed 889
(v1 892), skipped none of the board's 49 keeps and 28 of its 619 rejects,
and matched `skips_sql` on 2,082 titles.
`finance_experienced_v1` gates both experienced finance boards (Finance
Mid-Level and Finance Senior); which level a posting is stays the model's
call. It keeps v2's role rules and turns its level rules around:
internships, apprenticeships and named early-career programs go, and so do
executive titles (chief, managing director, head of, managing, general or
equity partner, president but not vice president). Vice president, director
and manager are corporate titles and stay. Experienced consulting, tax and
audit titles that name the discipline after the level ("Senior Consultant,
Strategy", "Senior Tax Manager") are kept by their own rule. On production
2026-11-20, over the 81,601 postings Finance New Grad's sources and criteria
admit in 30 days, it passed 5,455 (about 180 a day) and matched `skips_sql`
on 10,000 of them. `finance_experienced_v2` replaces it on both boards. v1 read "audit" only as
a whole word, so auditor titles ("Senior Internal Auditor", "Staff Auditor")
had no signal, and read tax and audit levels as senior, manager or director
only, so "Experienced Associate", "Supervisor" and "Principal" titles in tax,
audit and assurance were dropped. v2 keeps those, and skips the hotel,
quality, field, premium and other non-finance auditors the wider word reaches
first. Most of what both gates drop is outside the boards' prompts by
design: general accounting and controllers, financial advisors, insurance and
mortgage underwriting, quality assurance, and managing director and C-level
titles. On production 2026-11-20, over the 693,890 live postings the boards'
sources created in 30 days, v1 passed 43,168 and v2 43,714 (546 more, the
same in Python and in `skips_sql`), and v2 dropped 3 that v1 kept (hotel
income auditors).
`finance_experienced_v3` replaces v2 on both boards after a full check of
every listed posting on 2026-11-20. Levels held (about 1 to 2% of Finance
Senior asked for 3 or 4 years), but the role family did not: about 60 of
Finance Senior's 928 postings and 13 of Finance Mid's 631 were wealth,
investment and trust advisors, business and regional banking relationship
managers, wealth relationship managers, treasury sales officers and branch
area managers, which both prompts leave out. v3 skips those titles before
the model sees them. Commercial and corporate banking relationship managers
still pass on the core finance rule, and business banking credit analysts and
underwriters match nothing new. Over the 30-day pool it skips 1,005 postings
v2 passed and passes none v2 skipped.
Tech Mid-Level and Tech Senior run without a gate, as
Tech New Grad does: about 12,900 candidates in 7 days, 330 a day.

**A new board is not culled by another target's screens.** `title_screens`,
the verification volume gate's `scopes` and every board's `title_gate` key on
one prompt hash, so a board with a new prompt meets none of them. What it
does meet is verification reach: a board is a verification target only once
published (`verification_candidates.TARGETS`), so before then its candidates
are only the postings some other target had verified. On 2026-11-01, 1,068 of
4,539 finance-titled postings inside the criteria (24%) had no verdict,
mostly from bank sources the volume gate skips for the tech boards (U.S.
Bancorp, Wells Fargo, Bank of America, PNC, Huntington, State Street), and
936 of them had page text. The first run of an unpublished board therefore
undercounts; publishing it lets the verify sweep reach them, freshest first.

**A posting a board would verify gets its page text, subscribed or not.**
Verification reads only postings with page text. Ingest stores it for a dated
posting, and `fetch_missing_content` fills the rest, for subscribed sources'
postings and for the postings a published board would send to verification
(`verification_candidates.BOARD_READS`: its sources, criteria and title
screens). It walks them freshest first by the age the criteria read, the
posting date or else the day it was found. A Workday tenant's first pull lists
its older postings with no date. Before this, a source only a board read never
had those pages fetched, and an undated posting waited behind every dated
one: on 2026-11-01, 1,414 of 2,099 recent postings on board-only Workday
sources had no text, and 108,788 of the 110,462 postings waiting for a fetch
were undated.

**A board's question rides on the posting's verification request.** Every board
candidate has passed verification, so verification has always read the posting
first, and each board then paid to read the same text again. `verify_new` asks
each published board whose run would buy an answer
(`managed_boards.verification_questions`: its sources, criteria, enforced
title screens admit the posting, it has no verdict under its
prompt and model, and it runs on verification's model and effort) inside the
same request (`core.answers.joint_verification`). The board's verdict is
written under its own prompt hash, and its run finds it through
`decided_custom_urls` like any cached verdict. A posting no board admits keeps
the plain verification request, byte for byte. The board's closed and
clearance gates still apply to the cached verdict when its run projects.

Judged against re-running today's separate requests, not against stored
verdicts: re-asking the identical request flipped 56 of 188 past Tech New Grad
keeps (2026-10-07). On the same postings the joint request kept 136 of 400 for
Tech New Grad against 133 (sign test p=0.76), 32 against 29 for Aerospace
(p=0.45), found 173 against 169 of 300 stored closures (p=0.34), and agreed on
clearance. Inside the joint request verification writes a reason only for an axis
it flags (a passed axis's reason is empty and the board shows none); measured
equal on every axis and 8 to 12% cheaper (2026-10-09). The call is booked once, to verification: a board's cost page counts
only what its own runs still buy. `verify_answers_board_questions` turns it off.

**A posting that is a near copy of a verified one is not read again.** Many
employers list one role per location with the same text. `verify_new` keys
every candidate with `core.near_copy.key` (title and text, short location lines
and numbers removed) into `jobs.near_copy_key`; a candidate whose twin from the
same source already holds closed and clearance verdicts takes those and the
twin's verdicts under every live board and filter prompt, as `verify-near-copy`
rows that cost nothing, and one whose twin is in this sweep or a parked one
waits for it. The posting's own location, date and gates still apply where each
board and filter reads the verdict. Measured on 51,114 postings verified
2026-10-06 to 10-08: 17.6% had a twin, and across 674 twin groups Tech New
Grad agreed in 673, Aerospace in 674, closed in 672 and clearance in 671
(re-asking the same request flips about 10% of borderline keeps).
A person's filter answers after verification, so the twin often has no filter
verdict yet when the copy is made: the filter run (`_take_twin_verdicts`) takes
a decided twin's verdict under the same prompt and model as a
`filter-near-copy` row, and reads one twin per run while the rest wait. Before
it, 2,708 of 60,799 paid filter reads in the 7 days to 2026-10-18 were a
twin's second. `verify_near_copy_reuse` turns both off.

**Verification does not read what no board or filter keeps.** Reading a posting
is most of what a posting costs, and most new volume is store, clinic and warehouse roles reposted under the same
titles. `verification_volume_gate` lists the prompt hashes that opt in; for
those targets `verification_candidates.reachable` skips a posting whose (source,
title) was judged `title_min_judged` (50) times in `window_days` with no keep by
any board or filter, except a fixed `audit_percent` sample of urls so a title
that starts producing keeps comes back by itself, and a posting whose title
the `occupation_words_v1` screen skips. Both dropped no keep on three held-out splits. A posting someone tracks is
always read. A new or edited prompt is not covered until its hash is added,
because both rules were measured against these prompts' keeps.

**A company's board that boards and filters do not keep is not read.** This one
is a volume decision, not a zero-loss one (the maintainer's, 2026-10-09).
A source with `source_min_judged` (50) postings judged in `window_days` and a
keep rate at or below `source_max_keep_rate` (0) is skipped, with the same
audit sample. Over the 30 days to 2026-10-08 that was 164 sources, 22% of the
last week's judged volume, and none of their postings was kept in those 30
days; a 0.2% rate would reach 35% for 68 of 18,566 keeps. On held-out splits a
zero-keep source occasionally produced a later keep (Bank of America, RR
Donnelley); the audit sample is what returns such a source.

## A posting's path is one read, in the drawer

`api.posting_path` answers "why is this posting on, or off, this board or
filter" in the order the pipeline decides it: catalog, stored text,
verification (and where each verdict came from, including the twin a
near-copy verdict was copied from), then per board or filter: source,
criteria (each named criterion), the verification volume gate, the title gate,
the title screen, the closed and clearance gate, the verdict and its origin, and
membership. A step is `recorded` when a row says what happened and
`evaluated_now` when the rule leaves no row (criteria, title gates, the volume
gate, reachability decide by leaving a posting out of a SELECT) and is run
again for this posting today. GET /admin/jobs/path?url= covers every published
board and enabled filter, and with `board_user` gives that person's own view,
personal board included; GET /user/jobs/{id}/path covers the caller's own
filters and board, gated like every per-job route. Both job drawers render it;
a new rule that reads, skips, judges or shows a posting adds its stage here, or
the drawer goes back to having no answer for it.

`api.posting_path.models` owns the response shapes.
`api.posting_path.verdict_provenance` owns shared verdict origins and reads. `api.posting_path.catalog` owns catalog admission, stored text
and verification stages. `api.posting_path.gates` owns current criteria, volume,
title and verdict decisions. `api.posting_path.consumers` assembles managed board,
filter and personal board paths from those stages; `api.posting_path.assembly`
selects the posting and the consumer set. The verdict cache resets for each path request,
and the personal path includes only the caller's filters and board. Keep
recorded membership distinct from stages evaluated under today's rules.

## Location criteria match places, not words

Every distinct location string a board writes is one row of `locations`,
classified once by a model into the places it names (country, region, city, as
many as it lists) and remote (`tasks.derivations.locations`).

A user's excluded and included locations are rows of the same table. A country
criterion takes every city in it, a city criterion that city, a bare Remote
criterion remote postings.

Excluded hides a posting with any matching location. Included shows only a
posting with one, a posting with no location staying.

There is no word match: a string not yet classified excludes nothing for at
most the one cycle that classifies it. A wrong row is a PUT to
/admin/locations, never a deploy; the sweep never re-asks about a string that
has a row.

## An admin closes a posting the way the closed check does

POST /admin/jobs/{id}/close writes a rejected closed verdict naming the admin
and the reason, so the posting leaves every board on the next read and nothing
re-runs. `active` stays the catalog's fact about whether the board still lists
it. The report row says `posting_closed` from the same verdict.

## A person's claim about a shared verdict queues a recheck

closed and clearance verdicts are shared: `ai_queries` has no user column and
every board reads the latest row per (url, check_type). So nothing a person
runs on their own model settings writes one. `POST /user/jobs/{id}/explain`
runs a shared check on the caller's settings and records it under
`explain:<check>`, which no shared reader matches; a custom `filter:<id>`
verdict is the caller's own and is recorded as `custom`. When the caller's
answer disagrees with the standing verdict, and whenever a person files a
`closed` report, `api.reports.request_recheck` queues a forced single-row
`reverify_chunk`, the fleet's own fetch and model, deduped per url per UTC
day. The fleet's answer is the one boards read. `tests/test_cross_user_writes.py`
pins it.

A report from an anonymous visitor to a public list never queues one. It
joins the same queue, and the administrator decides; otherwise whoever submits
the public form sets the fleet's spend.

## The For you page ranks the catalog, so it is an administrator's

`GET /user/recommendations` ranks a person's recent tech postings they have
not touched (`posting_scopes`, `core.tech_scope`) by their taste model
(`core.taste`), and `GET /user/jobs/{id}/similar` lists the ones nearest to a
posting (`core.recommendations`). Both read the whole catalog, past the
person's board: of the first 40 postings the study ranked for one person, 4
came from sources they subscribe to and 18 were on their board. Seeing
postings beyond one's board is what visibility grants administrators alone,
so both routes are `require_admin`. A person acts on a posting there through
`PATCH /user/jobs/{id}`, which lets anyone pin a public catalog posting, and
opens its drawer: the per-posting gate (`api.board.access`) admits an
administrator to any catalog posting but another person's private upload
(`visibility.ADMIN_CATALOG`), and holds everyone else to `FAST`.

**A person chooses what it ranks.** `user_settings.for_you_scope` is the
software, data and ML scope (`core.tech_scope.SOFTWARE_DATA_ML`, the one
scope there is) or NULL, which ranks nothing: the page answers `scope: null`
with no rows, similar postings list none, a rebuild is refused with 409
`FOR_YOU_OFF`, and no taste fit or ranking is scheduled for them. A row from
before the column holds the scope, which was everyone's; a new row starts
with none (`PUT /user/settings` sets it). The tech scope itself is fitted and
scored only while an administrator's For you ranks it; another person's
scope is kept for when the page opens to them. A whole-catalog scope is not
offered: on 2026-12-05 the 30-day pool was 413,807 recent postings against
53,962 in scope, and the ranking holds every pooled embedding in memory and
folds copies pairwise.

**It holds the person's board conditions, less where a posting is listed.**
`api.for_you.GATE` applies their criteria (`criteria.SQL`) and hides a
posting a shared check (closed, clearance unless they bypass it) or one of
their enabled filters rejected. A posting nothing has looked at yet stays,
since the pool reaches past the sources they subscribe to, where their
filter's work stops; each row says whether every enabled filter `kept` it,
and `kept_only` shows only those. On one person (2026-11-27) the gate took
57,738 pooled postings to 12,413, 769 of them kept by their filter.

**The ranking is computed, never evaluated on read**, as board membership is:
evaluated per request the gated ranking took 6.8 s a page and its copies 6.6
s. `rank_for_you` (`tasks.for_you`, `api.for_you.compute`) scores the gated
pool with the person's latest taste model, folds copies, and replaces
`recommended_postings` for them, after every fit of their model and every
cycle; `recommendation_runs` names the run. The page reads the run's rows,
dropping only what was touched or closed since. A cursor names the run it was
read under and is refused after another, and a person whose stored run used
an older model is told the ranking is being computed.

A node says why it is there: the application it is nearest to, and whether
it is a copy of an application. A job listed several times (reposted, in
other cities, on other boards) is one row: a posting with a copy ranked above
it is folded into that row's `copies` instead of being a row
(`api.for_you._fold`), kept when the person's filters kept any of its
listings. **A copy is near text (`NEAR_COPY`) and the same job
(`core.recommendations.JobIdentity`: one employer, one title once places,
work arrangement and intake are set aside), never near text alone.** A
company's scraped pages share navigation, theme and lists of other openings,
so two of its roles out-score a true copy: text alone folded 26 Google
titles into one row. A folded posting is hidden, so a wrong fold costs a job
and a missed one costs a duplicate row; the rule leans to the second.
"Similar" lists other rows however near their text, since the fold already
decided they are other jobs. A cursor names the model it was read under, so a cursor from before
a refit is refused rather than read in another order. The page asks for a
fit when the person has no model or theirs is from before today, and says so
(`training`). The administrative surface has no version of this page: it is a
person's own ranking.

## A person's settings have one owner

`user_settings` is read and written only by `api/user_settings.py`. It holds
six kinds of a person's data in one row: board layout and page preferences,
their own AI credentials, their criteria, digest state, the apply profile and
their writing style. Each kind has a typed read (`criteria`, `credentials`,
`prefs`, `profile`, `writing_style`, `digest_recipients`); a statement that
needs settings beside other tables takes its SQL piece from the module
(`join`, `has_own_key_sql`, `CRITERIA_LOCATIONS_SQL`). The defaults a person
without a row reads live there once. The table is declared private to its
owner, so `tests/test_table_owners.py` fails on SQL reading or writing it
anywhere else (layers.md, "Every table has one owner").

The kinds stay in one table. Measured 2026-10-10: two rows, no stored API
key, every kind read by person id. A table per kind adds a join to every
reader and removes nothing; revisit when a kind gains a reader that is not
by person, or a second row per person.

## Authorisation

**Route-level authorisation says nothing about object-level authorisation.**
Owning a parent does not imply owning a child: a nested identifier must be
checked against the caller, not assumed from the path.

A per-job route on the board resolves its job through
`api.board.access.require_visible_job`, never a bare `WHERE id = %s`. A route
that addresses a posting by something other than the board (the apply
extension's url match, its suggest call, the board row a submitted fill
writes) uses the touchable rule instead, `person_state.touchable_job_ids`:
the public catalog or the person's own upload, never another person's
private upload.

Any authenticated request auto-provisions a user row. Treat authentication as
a write.

## Response shapes

**A vocabulary the frontend renders is served with its meaning, never copied.**
Board statuses come with `status_meta` (terminal, outcome), report kinds with
their labels, pipeline stages with their order and which are terminal, task
rows with `cancellable`, tunables with type and help. The frontend renders
from the response and keeps no parallel list; a new value is one backend entry.

**A set-shaped filter takes a comma list and the response echoes `filters`.**
`status=pending,running` goes through `api.params.csv`. The envelope carries
`filters: {status: [...]}` with what was applied, empty when nothing was, so a
client can tell "lists accepted" from an older build by the key's presence.

A comma list has two parsers and no others: `api.params.csv` for query
parameters and headers, `core.env.env_list` for environment variables (in
core so core can use it). User ids go through `scoping.user_ids`, which keeps
plain non-negative integers and drops the rest. `tests/test_comma_lists.py`
fails on a module that splits its own.

**A saved view is a name that returns a page to a state.**
`api.routers.saved_views` owns `/user/views`, backed by `saved_views`. Each
row holds, per user and per page, the filters, the sort order across columns, the columns and
the search a person wants back; several per page, one default, ordered. The
state is the page's canonical request shape, the same names the API echoes in
`filters`, `sorts` and `sortable`, never a build's private wording, so a view
outlives the frontend that wrote it. A single column layout or filter set on
`user_settings` is the pre-view form.

The user board retains exact scalar `status` and `source` filters because
stored values may contain commas. Their set parameters are `statuses` and
`sources`; each merges with its scalar counterpart and echoes under canonical
`filters.status` and `filters.source`. `ats` accepts a comma list and echoes
lowercase values. Totals use the full selection; ATS facets omit only the ATS
selection so they describe the available alternatives.

List endpoints sort through `api.sorting` against a per-endpoint whitelist of
column expressions. `sort=a,b&dir=asc,desc` is several columns at once, and a
`dir` shorter than `sort` repeats its last value. Unknown keys drop rather
than refuse, and the response echoes `sorts` as applied and `sortable`. **A
sort parameter never reaches SQL as text.**

Every sort key orders NULLS LAST, except keys the caller passes to
`sorting.clause` as NOT NULL, read off the ORM model rather than listed by
hand. Those get no NULLS clause: the order is the same, and `DESC NULLS LAST`
does not match a btree read backwards, so the index goes unused. The admin
queries list's default `id DESC NULLS LAST` was a seq scan of 2.07M rows, 4 s
warm; `id DESC` is 3.6 ms. A list sorting a NOT NULL column of a large table
passes its set.

**Every admin list that returns rows a person owns takes `user=<id>[,<id>]`,
and the predicate per table lives in `api/scoping.py`.** Rows, summaries and
totals narrow together. The envelope carries `filterable`, the parameters the
endpoint filters on, beside the `filters` echo, so a client renders a User
control from the former. An endpoint with no user dimension (fleet workers,
the shared checks, source analytics) leaves `user` out of `filterable` rather
than pretending.

**Lists are connections (`api.connections`).** A client asks for the
`first` nodes `after` a cursor and is given `nodes`, `page_info`
(`end_cursor`, `has_next_page`) and `total_count`. There are no page numbers
and no offsets, and no default page size: the client names how many it shows
(the frontend's one ledger step), bounded by `MAX_FIRST`. A cursor is opaque,
names the query it was read under (a cursor from another query is refused
with 400) and the last node's position in the order (its sort value, then a
unique tie-break), so rows added or recomputed between requests neither
repeat nor go missing. This is the owner's rule (2026-11-26): no pagination
anywhere. Source analytics, For you, the apply queue (`GET /user/apply/queue`),
a person's pipeline, mail and conversations (`GET /user/pipeline`,
`/user/mail`, `/user/threads`), the admin companies, the catalog,
the checked postings (`GET /admin/jobs`), the admin users ledger, the
classified locations, the list feedback inbox and the source requests inbox
are connections. A SQL list reads its order through
`connections.Keyset` (one sort expression, then a unique tie-break, NULLs
last) and cuts its page with `page_of`. A list that keeps `api.sorting`'s
multi-key sort stack orders through `connections.SortStack` instead: each key
in its own direction, then the unique key, compared as one predicate over the
computed rows, since no index carries an aggregate's order. The pipeline
derives every stage in Python before it filters, so its cursor is the last
node's sort key over the derived set.

Older lists still page in other shapes and are to be converted, not copied:

| Shape | In | Out | Where |
|---|---|---|---|
| Page number | `page`, `page_size` | `page`, `page_size`, `total`, `has_more` | `api.pagination.Page`: admin queries, catalog reports |
| Id or keyset cursor | `limit` and `before_id` or `cursor` | `has_more`, and `next_cursor` where there is a cursor | the task queue (`before_id`), public job lists (opaque keyset on the sort value and id) |
| Limit and offset | `limit`, `offset` | `has_more`, sometimes `total` | `GET /user/jobs`, and older admin lists: sources, screened postings, batch rows, spend rows, filter insights |

Rows, totals and summaries share the same selection: a cursor never narrows
a total or summary.

## The ATS on the board

Every board row carries `ats`, the applicant tracking system its url lives
on (ashby, greenhouse, lever, workable, workday and a few more by host;
anything else is "other", usually the employer's own careers site, of
which a real board has a couple of hundred, so listing them would make
the select useless). One SQL expression, `ATS_SQL` in `api.board.ats`, feeds the row,
the `ats=` filter on GET /user/jobs and the counted list in
GET /user/jobs/options, so the filter offers what is on the board rather
than a fixed list. It exists because assisted apply works one ATS at a
time: "only the Ashby ones" is the first question a person asks of the
board once the extension can fill Ashby. The counts a select shows come
from `with_facets=true` on the list, taken under every other filter the
page has on, so they agree with what choosing one will show; the
board-wide counts in the options describe the board, not the lens.

## Administrative people route ownership

`api.routers.admin.people` assembles the user, invitation and group budget
routes in that order. `people_users` reads the user ledger and a single user's
detail, with secret keys represented only by their presence. `people_invites`
owns enrollment calls and reports creation separately from email
delivery. `people_budgets` owns persisted group limits and model permissions.
A null weekly budget means uncapped, and null allowed models means the whole
catalog; keep those as explicit response values. Resolve a person's effective
budget on the server before returning their detail, and scope their activity
to that user's id.

## Application route ownership

`api.routers.application` assembles the resume library before the application
form routes. `application_resumes` owns a person's stored resume text, uploaded
PDF and resume list. `application_answers` owns one visible job's form state,
questions, draft admission, edits and refinement. Every job-specific route
checks that the person can see the job before reading or changing its answers;
resume reads and writes remain scoped to that person's id. Keep the form's
unanswered questions visible alongside stored answers, and keep a concurrent
refinement from overwriting a newer edit.

## Filter route ownership

`api.filters` owns `user_filters` and `filter_presets`. `saved` writes the
person-scoped filter rows under one set of rules (valid `on_ambiguous`,
unique names, one enabled filter, the user row locked). `runs` owns manual
run permission, budget admission, in-flight task lookup and the run a save
starts. `presets` edits the shared library and adopts a preset or applies a
search preset through `saved`, so a preset is adopted under the same write
rules as a hand-written filter.

`api.routers.filters` assembles the person's filter CRUD routes, run controls,
shared presets and prompt assistance in that order, from
`api.routers.filtering`; each route calls `api.filters` for its write.
`presets` also serves a preset's current coverage. `search_presets` serves
the search presets (`core.search_presets`), the starting point a first-run
picker offers: `GET /search-presets` says what each sets, and
`PUT /user/search-preset` applies one or records `none`.
Applying writes ordinary settings and nothing hidden: a filter holding the
preset's prompt, under the same one-enabled and unique-name rules, and the
person's `for_you_scope` when the preset names one. The answer is kept in `user_settings.search_preset`
so never asked and chose none stay apart; nothing reads it to decide. A
preset's title and pay screens are keyed by its prompt's hash, so they
screen an unedited adopter's filter and an edit drops them, as for any
filter. Every screen reader goes through `api.prompt_screens`, which lays
the instance's `title_screens` and `pay_screens` over the presets' own; a
null entry there turns a preset's screen off.
Filter presets (`filter_presets`) are a different thing: prompts an
administrator offers, stored as rows. Keep
permission to start a run separate from admission right now, so a person who
cannot start one can still see a run already in flight. Keep every filter read and write scoped to the caller's id.
