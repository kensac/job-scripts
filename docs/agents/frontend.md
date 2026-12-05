# User-visible surfaces

The frontend is `web/` in this repository: the tracker at `/`, the
administration at `/admin` and the public lists at `/lists`. A second copy
runs in the `personal-portfolio` repository, under `app/(jobs)/`, until it is
retired; a change to a job surface lands in both, and
[web/SYNC.md](../../web/SYNC.md) says how to check the two agree. These are
the standards a change to those surfaces must meet.

To run `web/` against the generated corpus: start the API over it
(`make dev-api`), then in `web/` run `npm run dev` with
`JOBTRACKER_API_URL` pointing at it. The app reaches the API only through
its own `/api/*` proxy, which forwards the person's `jt_session` cookie.
Until the API issues sessions, a dev server can act as one corpus user
through `lib/identity/dev-identity.ts` (its header names the variables); it
is off in a production build.

They are recorded here rather than there so a feature can be specified
completely from this repository: an API change and the surface that consumes
it are one piece of work, and whoever owns the frontend half needs to be told
what the whole thing is, not just the endpoint.

## Components

**Resume text loads when the editor opens.** Read its ordered parts, then show
the complete text. Send edits and new pasted text in bounded UTF-8 parts, and
mark a version complete only after every part succeeds. Keep the current text
visible if a part fails so the person can retry.

**Use the shared component kit. Do not hand-roll what it already provides.**
If a pattern recurs and the kit has nothing for it, add it to the kit and
convert the call sites, then delete the hand-rolled versions. Leaving both is
worse than either.

Consistency across pages matters more than any single page being clever. When
the same question is answered two ways on two pages, pick one and make it the
only one.

**A shared class that carries design tokens must not also paint a background.**
Applied to anything full-viewport, it covers the page rather than sitting on
it. Keep tokens and paint separable.

**Required parameters over defaulted ones** in shared helpers. A default is how
a wrong assumption hides inside shared code; requiring the caller to state it
makes a deliberate choice one visible line instead of an invisible property.

## The four states

Every asynchronous surface has four states: loading, empty, error, and loaded.
All four are part of the feature.

**A failure must never render as an empty result.** "You have no filters" when
the API is down is a lie the reader cannot detect. Empty means "there is
nothing"; error means "we could not find out".

**An early return on missing data makes every error branch below it dead
code.** If a component returns a skeleton while data is null, an error that
leaves data null shimmers forever. Check for that shape specifically.

Never swallow a failed fetch into an empty default.

## Mobile

Every surface works at 390px wide. Test at that width; a window resize that
reports success is not proof the viewport changed.

**Anything that exists only in a desktop-only element does not exist on
mobile.** A navigation rail hidden below a breakpoint takes its contents with
it. When a rail holds something load-bearing, a way out of the app or a warning,
that thing needs a home that no viewport can hide.

Wide content scrolls inside its own container. The page body never scrolls
sideways.

## Strings, accessibility and boundaries in web/

- **Strings.** User-visible text in `web/` lives in `web/messages/en.json` and
  is read with next-intl (`useTranslations`, `getTranslations`). Keys are
  typed from that catalog, so a key it lacks fails the typecheck, and
  `npm run lint` fails on a key no code uses or a catalog out of key order
  (`npm run messages -- fix` sorts it). New code is held to this by
  `react/jsx-no-literals`; the surfaces copied from the portfolio move over
  in their own change, and the rule's file list grows as they do.
- **Accessibility.** jsx-a11y's recommended rules apply to every file.
- **Boundaries.** `web/` never imports another tree of the repository by
  path (`extension/`, `src/`); what they share is a package under
  `packages/`, which imports neither.
- **The baseline.** A finding in copied code that predates one of these
  rules is recorded in `web/eslint-suppressions.json`. It may only shrink:
  lint fails when a suppression no longer matches, so a fix removes its
  entry (`npx eslint . --prune-suppressions`). Never add to it for new code.

## Talking to the API

**Resume PDF transfer is resumable.** Start a transfer with
`POST /user/resume-uploads`, send the file in numbered byte parts, then call
`POST /user/resume-uploads/{id}/complete`. The status route reports the next
part and processing result. Re-selecting the same file resumes at that part.
Send pasted or edited text through resume text versions and their numbered
parts. The old `POST /user/resumes` JSON/base64 write returns 410.
`PATCH /user/resumes/{id}` changes only the name; text or PDF fields return
410.
The proxy streams request and response bodies; it never converts a PDF to
text or holds the whole file. A resume appears in the library only after the
worker extracts its text. Keep the uploaded parts if extraction fails so the
person can retry processing.

The personal board's `GET /user/jobs` accepts `column_filters`, a JSON array of
at most 32 AND conditions. Render available fields and operators from its
`filter_fields` response, not a separate client whitelist. These predicates
refine the authorized board before paging, totals and facets. Never filter
only the loaded rows. Invalid conditions return 422, not an unfiltered board.
Persist the JSON expression intact in saved views, including commas inside
values. If an older API omits capabilities while conditions are requested,
show an error instead of silently dropping them.

The admin catalog, `GET /admin/jobs/catalog`, takes the same `column_filters`
over every posting, checked or not, minus the person's own fields (notes,
recruiter, applied date and the rest of `user_jobs`), which it refuses with the
same 422. Its `filter_fields` says which. `GET /admin/jobs` is the verdict
ledger's view and never lists a posting nothing has checked; do not build a
catalog browser on it. With `board_user`, each row says whether it is on that
person's board and `on_board` filters by it. It is a connection, and its
`total_count` is opt-in (`with_total`) because an exact count over the
catalog takes over a second.

Date conditions use UTC calendar dates for posting and ingestion timestamps.
Numeric pay comparisons require explicit currency and period equality
conditions and perform no conversion. Empty text includes whitespace-only
values; negative text conditions do not include empty values. Private fields
such as notes are scoped to the current user's joined row. The field mapping
and parameterized compiler live in `api/board/column_filters.py`.

A field whose values are a known set is picked, not typed. `any_of` and
`none_of` take a JSON array in `value`: OR within the condition, AND across
conditions, and `none_of` is the exclusion. Text fields compare them
case-insensitively and whole. The `place` field matches the classified
`locations` rows, never the raw text: a pick is `remote` or
`COUNTRY[/REGION[/CITY]]` (REGION may be empty), and a country takes every
region and city in it, by jsonb containment on `locations.places`. A location
not yet classified matches no pick. Offer picks from the list's
`facets.place` and `facets.company` (on `with_facets=true`), which count the
board under every other condition except the field's own, so a selected pick
never hides its siblings. Labels are the client's: country codes through
`Intl.DisplayNames`.

**A public list is served only when the instance says so.** Every
`/public/job-lists` route, the forms included, answers 404
`PUBLIC_LISTS_OFF` while `public_job_lists_enabled` is off, which is the
default. Say that the instance publishes no lists, not that the list is
missing. A board stays published and keeps running while it is off;
`GET /admin/managed-boards` carries `public_lists_enabled` so the admin page
can say that published boards are not being served.

**A public list takes feedback without an identity.** `POST
/public/job-lists/{slug}/feedback` stores a note about the list;
`POST /public/job-lists/{slug}/jobs/{job_id}/report` stores a report about a
posting on it, with a kind from the detail response's `report_kinds`, whose
`message_required` says whether that kind needs words. Both answer only
`created_at`: report ids are shared with people's own reports. Both
take an optional `contact`, an email address, stored as typed and shown only
to administrators. Neither authenticates, and the proxy must not add a
session: an authenticated request provisions a user. The intake is one
hourly limit across every visitor (`public_feedback_hourly_limit`): 429
`FEEDBACK_BUSY` past it, 503 `FEEDBACK_CLOSED` when it is zero. Say so as
the service's state, keep what the person wrote in the form, and never show
either as a problem with their message. Notes read in
`GET /admin/job-list-feedback`; posting reports read in `/admin/reports`
beside people's own, where an anonymous one has no `user_id` and names its
`job_list_slug` instead.

**A refusal is `{detail: {code, message, ...}}`, built by `api.problem.refuse`.**
`code` is what a client branches on and stays stable; `message` is for a
person and may be reworded. Extra keys (a `task_id`, the `in_flight` run) ride
beside them as keyword arguments. Nothing outside `api/problem.py` constructs
an `HTTPException`; `tests/test_refusals_declared.py` fails on one, because a
bare `HTTPException` can carry a string and the client then shows a status
instead of the reason.

**The client, its types, and any test fixture can each drift from the server
independently.** Verify shapes against the server source, not against your
expectation or your own fixture.

Response schemas are frequently undeclared, so nothing mechanical catches a
response-shape disagreement. Where you can declare one, do. It is the only
place this class of drift becomes detectable.

**Eligibility is decided by the server, never by the client.** The server
declares what is available and why something is not; the client renders that.
A client that decides what may be offered must be changed every time the rules
change, and will disagree with the server in the meantime.

**A default is served, not assumed by the client.** `GET /user/settings`
resolves an unset `column_layout` from `board_default_column_layout` in
`app_config`. Render the returned layout for both a new account and a reset.

**Named views live only in `saved_views`, through `/user/views`.**
`column_layout` in settings is the board's default layout, not a view.
Never read or write `prefs.views`. A page that cannot reach `/user/views` keeps views in the browser,
never in `prefs`. A count of a person's views is the length of
`GET /user/views` with no `page`.

**A config-driven reader's table can be published, and the bundled copy is
the fallback.** `tools/publish_recipes.py` publishes a table as 64 KiB byte
chunks, validates them in order, and publishes only a complete recipe.
The revision chains the SHA-256 of each chunk with its index and length.
`GET /v1/extension/recipe?schema_version=2&adapter=<id>` serves the current
revision, digest algorithm and chunk count. Fetch each chunk with that
revision and `chunk_index`; verify the named digest before parsing or
caching them. The extension pins a revision per fill and keeps an unexpired
verified copy through an outage. Publishing an earlier table again
re-enables its row. Each published recipe row must point to an
upload; its bytes live only in stored chunks. The version 1 single-response
read is kept for older clients. This channel is for a
developer-mode or self-hosted install: the Chrome Web Store's MV3 policy
treats a behaviour-driving config as remote logic.

**Keep the recipe reader split by domain behavior.** In this repository's
`extension/adapters/`, `recipe.js` owns
adapter selection, form flow and the public reader contract.
`recipe-selectors.js` owns XPath expansion and lookup; `recipe-controls.js`
owns browser control events; `recipe-values.js` owns profile value and date
mapping; `recipe-actions.js` owns recipe action execution and option matching;
`recipe-fields.js` owns question discovery. Pass the active recipe through a
getter where a helper reads it, because `useConfig` can replace it between
reads. Keep each adapter instance's trace and observed options separate.

### Updates and resets

Do not infer update semantics from the HTTP verb or a nullable request type.
Check the request model and write path before building a form or reset action.

| Write | Omitted fields | Explicit values |
|---|---|---|
| `PUT /user/settings` | Preserve saved values | Null clears `column_layout`, `ai_model`, and `writing_style`. Null preserves `prefs`, `ai_params`, `criteria`, `bypass_sponsorship_filter`, and `email_digest`. Supplied objects replace the whole object; false is saved. |
| `PATCH /user/filters/{id}` and `PATCH /user/views/{id}` | Preserve saved values | Null is rejected. An empty patch is rejected. False, zero and empty objects are saved where the field allows them. |
| `PUT /user/profile` | Restore profile defaults | Replaces the entire profile. Unknown top-level keys are rejected. Send the complete intended profile, including collections. |

An empty or whitespace-only writing style clears the override. Empty criteria
clear the location/date constraints, but the non-admin age limit still applies.
A null model removes the saved choice; read the returned effective model and
availability rather than assuming which model will run.

Admin config saves append `app_config_changes` in the same transaction as the
current value. `GET /admin/config/history` pages newest-first by `before_id`,
optionally filtered by `key`. A repeated effective stored value is a no-op;
`old_value_present=false` means no row existed, not that its default was null.
History begins with writes through this API after deployment. Seeding and
direct database edits have no recorded actor and are not reconstructed.

`GET /admin/config/filter-scopes` serves current personal filter and managed
filter names, exact prompt hashes, current activity and managed revisions.
It excludes sponsor-reuse boards because they do not own an independent
filter. Recipes are every name in `core.screening.RECIPES`. Scope
opt-in (`title_screens`) is still an exact prompt hash, so multiple named filters may share it
and a prompt edit does not silently opt the new revision in. Show unmatched
saved hashes rather than deleting them. These controls and their history are
administrator-only; personal surfaces explain decisions without exposing
other people's filter names or global policy editing.

The implementations are `SettingsPut` and `FilterPatch` in `api/models.py`,
`put_settings` in `api/routers/users_routes/settings.py`, and the request
models and writers in `api/routers/saved_views.py` and
`api/routers/apply_routes/profile.py`. Filter and view updates share
`api.updates.NonNullUpdate`; preserve its distinction between omission and null.

## Actions

One primary action per view. A page of rows each carrying a primary button is a
wall.

A control that navigates is a link, so it can be opened in a new tab. A control
that acts is a button. Quiet, dotted treatment is for links inside prose, used
beside a real control it reads as a caption.

An action whose effect reaches beyond the row must say so before it is taken,
and its response must report what it actually touched rather than acknowledging
success.

## Application answer updates

Extension suggestions can belong to an application fill without a catalog job.
When posting text is missing, the suggestion service uses the owning user's
stored fill URL to read supported hosted Ashby, Greenhouse or Lever posting
APIs. It does not create a catalog or board row. Arbitrary application URLs
are not scraped, and unavailable context remains explicit in the request.
Saved answer revisions and usage accounting are the same as for catalog jobs.

Jumping from the unanswered-field checklist focuses the form control without
collapsing the extension. Panel minimization is an explicit user action.

After a fill with populated fields, the extension calls the owning fill's
`track` endpoint. It adds the canonical posting through the shared import
service, links the fill, and records personal tracking intent atomically.
Tracking never assigns application status or date and preserves existing
notes and hidden state. Submission remains a separate confirmation.
Failures leave the form intact and offer a board-save retry. New postings
use the existing extraction task; retries share that task.

Apply context includes the current user's saved status, application date and
latest confirmed fill submission for a matched job. The extension displays
them before autofill, without presenting an arbitrary saved status as proof
of submission. Another user's private posting or application state is not
part of this context.

The extension's per-field review uses `GET /user/apply/fills/{id}` and
`PUT /user/apply/fills/{id}/answer`. The latter requires the field's
`answer_revision`, saves `review_value` and feedback, and appends history without
claiming that anything was written to the employer's form. A stale revision or
submitted fill returns 409. The submission receipt still records actual final
values and alone updates the board. These are private, owner-scoped records;
the extension's existing report capture includes review state for issue triage.

An explicit refinement sends one field, `review_only=true` and its saved revision
to `/user/apply/suggest`. It returns a draft for review, not permission to overwrite
a form. Generation reservations and completion checks live in
`api/apply/fill_answers.py`; model calls run outside transactions, and consumed
usage remains recorded when a newer edit or submission supersedes the answer.
Resolve can opt into `resume_open` to recover an owned, unsubmitted fill with the
same URL, posting and matching field identities. New pages must still be read.

A manual draft request reserves the selected answer generations when queued;
it supersedes older automatic work. Edits, clears and refinements invalidate
older results. A refinement that loses this race returns `409 ANSWER_CHANGED`:
keep the newer answer and reload it instead of replacing it with the response
from an earlier request. The model call can still have consumed usage.

Automatic drafting only fills untouched answers. An explicit clear remains a
person's edit and must not be treated as a request for another automatic draft.
The request and write rules live in `api/apply/writes.py` and
`api/routers/application.py`; do not reproduce generation checks in the client.

## Spend reporting

Use `/admin/spend`'s `ledger.totals`, `ledger.by_model`, `ledger.by_day`, and
`ledger.by_purpose` for recorded usage estimates. They share one population;
daily buckets are UTC. `ledger_rows` counts usage records, which may contain
batch aggregates; the legacy `calls` field is the same record count. Show
`priced_calls`, `unpriced_calls`, and
`unknown_model_calls` alongside costs: a zero known subtotal can still have
unknown cost. The basis is `recorded_estimate`, not an invoice or proof that all
provider calls were recorded.

The old top-level totals and breakdowns remain compatibility fields for
`verdict_diagnostics`, not ledger spend. Verdict rows need not correspond to
unique calls; current source reach is not historical reach. `by_source_reach`
itemizes unreachable sources only; `by_reach` totals all three buckets. The legacy
`batching.unrealized_savings_usd` is a hypothetical half-cost scenario. Missing
batch IDs and recorded batch flags do not establish historical transport, and
superseded verdicts do not establish wasted spend.

`/admin/spend/balance` carries each provider's reported spend and its money
left. **Show every headroom as derived, with its derivation in words, beside
the figure.** Neither provider reports a balance, so a figure shown without the
label reads as the provider's own. A provider whose `status` is not available,
or a headroom with `unavailable` set, shows unknown and no number.

## Extension configuration

`GET /v1/extension/config?schema_version=1&adapter=<reader.host>` is public,
nonsecret configuration. The typed response grants bundled features only;
permission never overrides a person's preference. Admins replace the single
`extension_policy` object through the validated config registry. Rollback
replaces it with earlier settings; the content-derived revision returns with
those settings. Revisions are identities, not ordered counters.

The background worker owns the cache. Refresh before each fill, pin the
validated response during it, and use an unexpired compatible cache only when
refresh fails. Expired or invalid configuration pauses new automation; it must
never re-enable a cached disablement. Keep manual submission and receipt
recovery available. Report schema, revision, adapter and extension versions
with outcomes, not field values. Older extensions without this protocol ignore
these controls and require a packaged update first.

All selectors, DOM operations, conditions and navigation stay bundled. Never
serve the current ATS action recipes as remote configuration. New browser
operations require a store release; remote answers and feature switches do not
establish store approval or adapter stability.
