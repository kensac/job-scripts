# Sources and boards

How postings enter the catalog: what a source is, how a board is paced, what
every pull stores, and when a row goes inactive. For the detectors that watch
these, see [observability.md](observability.md).

## A source is a row, never a code path

The format is read off its listings URL by `core/fetching/boards/formats.py`. A new board in a
known format is added on the Sources page, and a new format is one fetcher
returning the same `JobPosting` as the rest.

**Keep board format identity and its rules together.**
`core/fetching/boards/formats.py` owns each `BoardFormat`: its listings URL
matcher, reader, whether the source must name its company, and whether a
complete pull can mark absent postings unlisted. Resolve the format once with
`formats.format_for_url` when a caller needs a rule; do not keep a second
provider-name list at a call site. The same module holds the public `kind`
and `fetch_listings` entry points and derives the public `NEEDS_COMPANY`,
`AUTHORITATIVE` and `TEXT_NEEDS_BROWSER` sets from those objects; the
package initializer imports nothing, so a caller of one reader does not
load every format. The order of
format matchers matters when a provider serves from an employer's own domain.
Keep each provider's requests, pagination, completeness proof and posting
parser together in its `boards/<provider>.py` module. Shared request pacing
and posting construction live in `boards/common.py`; date interpretation
lives in `boards/dates.py`. Markdown tables have their own parser in
`boards/markdown.py`. Its public result is still a `JobPosting`, and a pull
that cannot prove completeness raises `PartialPull` with every posting it did
read.

**A posting detail resolver owns one provider format.**
`core/fetching/ats/resolvers.py` registers, selects and logs resolvers and keeps
their URL identity rules; `ats/mail_domains.py` distinguishes posting hosts
from mail-sender domains. Each provider
resolves detail and availability in `ats/<provider>.py`; result types, request
handling and shared listing text extraction live in `ats/common.py`. Eightfold
is source-bound on a tenant's own domain: a posting URL there cannot prove its
tenant, so its resolver runs only with the configured listings URL. On
`<tenant>.eightfold.ai` the host proves it, and the resolver matches the URL. A resolver returns
`AtsResult` with `GONE` only on an authoritative closure signal; a request
failure or uncertain tenant is `ERROR` or `UNSUPPORTED` as appropriate.

**Every request a fetcher makes goes through `core.fetching.client`.** Board
pulls, ATS resolvers, form reads and the aggregator feeds share one session:
one user agent, one timeout, one transport retry (three retries on a 5xx or
a dropped connection, idempotent methods only) and the host's page pace. A
fetcher builds its request and parses the answer; it never sets any of those.
A 429 is returned at once, never retried there, because the host budget
answers a refusal for the whole address. A fetcher does not catch its own
failures: a feed that answered with something it cannot parse fails the pull,
so the failure run backs it off and switches it off.

The row carries what ingest needs and nothing derived: `company` (required
where the system never names it), a `title_pattern` that normally gates which
titles enter the catalog, and an optional cap on how long it may go
unpulled (`pull_cap_hours`: "Pull at least every N hours (optional)"). How
often it is pulled within that is computed ("Pull cadence" below).

**A board that needs its company does not pull without one.** The API
refuses such a source (`COMPANY_REQUIRED`), and `formats.fetch_listings`
refuses the pull too, so a row that reached the table another way fails on
the failure path and ends on the `sources_switched_off` list. Before that
check, 884 Lever and Ashby sources inserted by hand on 2026-09-12 pulled
"successfully" for seven weeks and stored 71,070 postings with no company,
which leaves a posting with no company link to open it by.

`source_title_patterns_enabled` is the fleet-wide admission switch. When true,
only titles matching a source's pattern enter `jobs`. When false, every fetched
posting enters `jobs`; the pattern remains stored and `listings.kept` continues
to record whether it matched. Enforcement is read where availability is read,
so turning it back on makes unmatched (`filtered`) rows unavailable at the
next hourly reconcile, with no pull needed, and the experiment is reversible
without discarding its counterfactual.

`sources.active = false` stops both the scrape and every AI check on that
board's postings, and retires the postings themselves within the hour (below).
It keeps every subscription to it: a person can keep or leave a switched-off
board, only not join it. A bundle (`source_groups`) or a
format is a way of selecting rows for that flag and the interval through
`POST /admin/sources/switch`, not a second layer of state.

**A board has one active reader.** Two active sources whose listings URLs
match without regard to case read one board. A case-only difference gives
every posting a second URL, so it is verified, filtered and shown twice. An
identical URL pulls the board twice. `api.sources.catalog.check_one_active_per_board` refuses a create or patch that
would add one. A bulk switch on leaves such a copy off, so a bundle can hold
the switched-off copy next to its keeper. To retire a copy, switch it off.
Give the keeper the copy's bundles, managed boards and picks. Then move the
postings the copy stored on the same URL to the keeper's `jobs.source`.
Boards and filters read a posting through `jobs.source`, so a posting left
on a switched-off copy drops out of every followed bundle.

**Who reads which source is written in one place.** A person's picks
(`user_sources`), a managed board's sources (`managed_board_sources`) and a
bundle's members (`source_groups.members`) are written only by
`api/sources/selection.py`, and so are the bundles a person follows
(`user_source_groups`). It is their declared owner, and `user_sources` is
private to it, so `tests/test_table_owners.py` fails on a write of any of
them anywhere else, and on a read of `user_sources`. Deleting a source takes
it out of every selection through `forget_source`.

**Joining a bundle is following it.** A person's sources are their one-by-one
picks plus every active member of every bundle they follow, so a member added
to a bundle later reaches them (2026-10-10). Read them through the
view `user_source_set`, or, in a predicate over postings,
`core.reach.PERSON_SOURCE` / `SUBSCRIBED_SOURCE`, which read the two parts as
two IN lists: the union's distinct count is a planner guess of 200, and the
plan it picks walked the jobs index once per source, about three times
slower. Leaving one board of a followed bundle leaves the bundle and keeps
the rest as picks; leaving a bundle (`leave_group`) keeps what it reached as
picks; a deleted bundle leaves its followers what it reached; a whole-set
save (PUT) ends every follow.

**A person's selection changes from a shell through the page's own code.**
`selection.edit` leaves bundles, follows bundles, then picks and drops
sources one by one, in one transaction that first runs the checks the
Sources page's routes run (`check_groups`: the bundle exists, and is
switched on to be followed; `check_sources`: the source exists, and is
switched on unless already held), so a refused edit writes nothing. It
reports the bundles followed and left and the sources the person's whole set
gained and lost; with `apply` false it is a rehearsal (`db.rehearsal`) that
reports what applying would do.
`python -m api.source_follow --user <id or email> [--follow <bundle>]
[--unfollow <bundle>] [--add <source>] [--remove <source>] [--dry-run]`
calls it, each option repeatable; the person is found by
`api.accounts.users.find`, which refuses an email more than one account
holds. An applied change to the set asks for a board recompute, as the page
does.

The list shape (`GET /admin/sources`) carries everything but `title_pattern`;
one row (`GET /admin/sources/{name}`) carries it. At 1,732 sources the pattern
was more than half of a 1.8 MB body, and only the edit form reads it.

**The source catalog is one package, `api.sources`, and it holds every
write to `sources`, `source_requests`, `source_groups`, `user_sources`,
`user_source_groups` and `managed_board_sources`.** Its members:
`catalog` (add, edit, remove and bulk switch, with the row checks above, and
ingest's switch-off after `ingest_give_up_after_failures`), `cadence` (the
computed pull interval, "Pull cadence" below), `pull_budget` (how many due
pulls a cycle enqueues), `selection` (who reads which source) and `requests`
(boards people ask for, and the answers). A route or a task calls it and
writes none of these tables itself. It sits with the platform services,
because the queue, the scheduler and host pacing read a source's cadence.
Removing a source is the one write that spans two owners: the route moves
every managed board that read it to a new revision
(`api.managed_boards.lose_source`) and then removes it (`catalog.remove`), in
one transaction, boards locked first.

`api.routers.source_admin` assembles the routes in
`api.routers.source_management` in this order: listing, starter catalog,
catalog writes, bulk switches and title screening. `listing.py` owns the
names, counts and full ledger shapes. A source's last pull there is its last
finished one (`done` or `failed`); one queued or running is the row's `task`.
`catalog.py` and `bulk_switch.py` parse
a request and call `api.sources.catalog`. `title_screening.py` previews a
candidate against current catalog and screened listings and reads screened
rows. Keep source format derived from the listings URL, not stored as another
source field. Keep the title pattern out of the full ledger, and include it on
the single-source edit read.

**A paged listing stops on the count its first page states.** Workday sends
`total` on the first page only and 0 on every later one; a fetcher that re-reads
it per page stops after two pages, and because the pull is authoritative,
marks everything past them unlisted. A source pinned at a round multiple of
its format's page size is the symptom to look for.

**An iCIMS board is one of two formats, and the listings URL says which.**
A portal (`https://careers-<tenant>.icims.com/jobs/search`, kind `icims`) is
HTML: cards in pages of 20 or 50 as the tenant set it, `pr=` zero-based while
the "Page 1 of 35" heading is one-based, and `pr=` past the end a 200 with no
cards. The heading counts pages, never postings, so the pull is complete only
when it read every stated page, every page but the last held as many cards as
the first, and no posting came twice; anything else is a sort that shifted
mid-pull, and the fetcher raises `PartialPull`. Fields are whatever the tenant
labelled them: a location is a field named "Location", "Job Location" or "Job
Locations" ("Seat Location" is a building), and a date only where the tenant
shows "Posted Date". A tenant that moved to iCIMS's hosted career site
(Jibe, kind `jibe`) answers its portal with a script redirect, and the fetch
fails naming the URL to store instead: `https://<careers host>/api/jobs`.
That API is JSON, `page=` one-based, `limit=` at most 100, `totalCount` on
every page, and each job carries its full text and its employer's name. The
portal search, the portal's own `sitemap.xml` and Jibe's `totalCount` agreed
posting for posting on 16 tenants on 2026-10-05.

**An offset walk needs a sort that cannot tie.** IBM's careers search sorts an
empty query by score and page views, every posting ties, and its 20 shards
break the tie differently per request: a `from`/`size` walk of 2,002 postings
returned 1,890 distinct on 2026-10-05, and the 112 it never saw would have been
retired as closed. `read_ibm` walks by `search_after` on `_id` instead, which reads
the index to its end (2,002 of 2,002), and keeps the first page's count only as
the check. Before trusting an offset, pull a board twice and count distinct
urls against the stated total.

**An offset walk is held to distinct postings, not rows.** A posting opened
mid-pull moves every later row down one, so the walk reads one row twice and
can reach the stated count in rows without the last. One closed moves them up,
so the walk skips a row while a count read again drops to match. A reader keys
what it read by url and raises `PartialPull` when it holds fewer than the
first page's count (`read_oracle`, `read_smartrecruiters`).

**A refusal inside a 200 fails the pull.** A GraphQL endpoint answers a bad
request with HTTP 200, `errors` and no data; Goldman's roleSearch does so for a
`pageSize` above 250. Read as a page, that is an empty board. `read_goldman`
raises on `errors`.

**An XML feed is read through `boards.parse_board_xml`.** It refuses a
DOCTYPE, and it drops a character reference to a code point XML 1.0 has no
character for (`&#x2;`, a surrogate), which a posting's text pasted from a
document can carry and which otherwise fails the whole feed: Nutanix's Jobvite
feed failed four pulls on one such reference (2026-12-08).

**A board that lists a posting once per place is held to its rows, then
folded.** Rippling's board API
(`https://ats.rippling.com/api/v2/board/<board>/jobs`) returns one row per
posting and location, and its `totalItems` counts rows: Loop listed 44 rows
for 24 postings on 2026-10-16. `read_rippling` reads pages of 1,000 (1,001 is a
400) until it holds `totalItems` rows, raises `PartialPull` short of it, and
folds rows by id into one posting with every place. Rows carry no company,
text or date; the resolver reads the text and `createdOn` from
`/api/v2/board/<board>/jobs/<id>`.

**A board with no count is checked against its page before it is trusted.**
Gem's board API (`https://api.gem.com/job_board/v0/<board>/job_posts/`)
answers every published posting in one reply with no count and no paging,
each with its text and no company. Its urls matched the board page's links
one for one on Function Health (29) and Bilt (19) on 2026-10-16, so a pull is
authoritative. The posting page is a 7 KB script shell, so a re-check reads
`/job_posts/<id>` through the Gem resolver.

**A small-company system with one public feed is read in that one call.**
Each of these answers every open posting in one unpaged reply, states no
count (BambooHR excepted), and matched the employer's careers page one for
one on 2026-11-01, so each pull is authoritative. The listings URL is the
feed, never the careers page, except for Jobvite:

| Kind | Listings URL | Text | Matched on |
|---|---|---|---|
| `jazzhr` | `https://app.jazz.co/feeds/export/jobs/<subdomain>` | listing | Space Dynamics Laboratory (23) |
| `jobvite` | `https://jobs.jobvite.com/<slug>/jobs` | listing | Nutanix (270), MTA (322) |
| `bamboohr` | `https://<tenant>.bamboohr.com/careers/list` | browser | its own `totalCount` |
| `pinpoint` | `https://<tenant>.pinpointhq.com/postings.json` | listing | Impulse Space (216) |
| `breezy` | `https://<tenant>.breezy.hr/json` | static page | JND (25), NucleusTeq (28), Reveleer (17) |
| `teamtailor` | `https://<tenant>.teamtailor.com/jobs.rss` | listing | Oatly (20), Polestar (13) |
| `pageup` | `https://careers.pageuppeople.com/<instance>/cw/<language>/rss` | listing | Mutual of Omaha (68) |
| `recruitee` | `https://<tenant>.recruitee.com/api/offers/` | listing | Hard Rock Digital (62) |
| `personio` | `https://<tenant>.jobs.personio.com/xml` (or `.de`) | listing, or static page | Personio (63), LiveEO (20), planqc (18), Ohpen (15) |
| `homerun` | `https://feed.homerun.co/<slug>` | listing | Homerun (5), Gradium (7), Bitonic (2) |

Jobvite's XML feed (`app.jobvite.com/CompanyJobs/Xml.aspx?c=<company id>`) is
keyed by a company id that only the careers page names, and its rows link
app.jobvite.com, so `read_jobvite` reads the id off the page and builds
`jobs.jobvite.com/<slug>/job/<id>` from the listings URL's slug. A slug
Jobvite does not know redirects to www.jobvite.com's job seeker support page
(`?invalid=1`), which is `BoardNotFound`. A Jobvite
posting open in several places is one feed row per place, `<id>-<suffix>`
with a `parentId`; the rows fold into one posting with every place. The feed
also names each posting's hiring team, which is not stored. app.jobvite.com
answered 429 after seven feeds read two seconds apart; every Jobvite listings
URL is on jobs.jobvite.com, so its one pace key backs them all off. A missing
BambooHR tenant redirects to bamboohr.com, so `read_bamboohr` refuses the
redirect rather than read a marketing page. Pinpoint rows can link the
employer's own domain (careers.wolve.com); the posting is kept on the tenant
host, which serves the same path and is what the aggregators link. A
BambooHR posting page is a script shell under 10 characters of text, so the
static gate rejects it and the browser reads it; a Breezy posting page is
server rendered and the static tier reads it whole. PageUp's `/ci/` feed is
the internal careers site and is not a board. A Teamtailor career site on the
employer's own domain serves the same feed at its own `/jobs.rss`, which its
head links, so the format's marker is the path on any host; the reader
refuses a feed whose root does not declare Teamtailor's locations namespace,
as some other site's `/jobs.rss` would not. A site in several languages links the feed
under the page's language (`careers.humand.co/en/jobs.rss`), and each
language's feed lists the same postings, so the board is the host's own
`/jobs.rss`. Teamtailor's jobs widget on another page of the employer's
(Linaro's) renders only once run, as links to the career site's postings
(`/jobs/<id>-<slug>`), which name the site (2026-12-14).
A Personio careers site is served on `jobs.personio.com` and on the older
`jobs.personio.de` alike, and its feed spells each posting's link with the
host it was asked on, so `personio_board_of` keeps the domain the tenant's
page was written with rather than collapsing the two. The feed's root is
`workzag-jobs`, and a board with no openings is that root empty; a tenant
that left Personio answers 404 (six of the 28 boards the 2026-12-13 survey
named). A position's text is its `jobDescriptions` sections, each read under
its heading. Some tenants publish positions with no sections at all (planqc,
LiveEO, Personio itself, 2026-12-14); such a posting is stored with no text,
not its title and place, so the static tier reads its page, which is server
rendered with JSON-LD (7,779 characters for a planqc posting). A position's
`subcompany` is a legal entity, so the source names the company.
A Homerun careers site, on `<slug>.homerun.co` or the employer's own
domain (careers.ghost.org), links its Atom feed at `feed.homerun.co/<slug>`;
the feed also links a copy of itself at `/<slug>_atom_<hash>.xml`, which is
not the board's address. An entry's `summary` and `content` are one sentence
Homerun writes for every vacancy ("We're looking for a ... at ..."), so the
text is its `description`, and an entry without one is stored with no text.
Its `updated`, written without a zone, is UTC (the feed's own `updated`
writes the newest entry's time with +00:00) and is the day the posting
page's JobPosting data gives as `datePosted`. A slug Homerun does not have
redirects to `404.homerun.co`, which answers 404, as Quaderno's and
Friendly Captcha's did on 2026-12-14.

**A small-company system with a careers page of its own is read through the
call that page makes.** Every one of these needs its company (no row names
the employer) and is authoritative (2026-11-28):

| Kind | Listings URL | What the call needs | Completeness | Text |
|---|---|---|---|---|
| `dover` | `https://app.dover.com/api/v1/careers-page/<client id>/jobs` (or `.../careers-page-slug/<slug>`) | for the slug form, the lookup that names the client id | `count`, paged by `next` | browser |
| `gusto` | `https://jobs.gusto.com/boards/<slug>-<board uuid>` | the standard library, which its Cloudflare serves | one page; an empty board says so | static page |
| `trinet` | `https://app.trinethire.com/companies/<company number>/jobs` | nothing | one page; an empty board says so | static page |
| `jobscore` | `https://careers.jobscore.com/jobs/<code>/feed.json` | nothing | one unpaged feed | listing |
| `comeet` | `https://www.comeet.com/jobs/<slug>/<company uid>` | nothing; the page embeds its positions | one page | browser |
| `careerplug` | `https://<tenant>.careerplug.com/jobs` (or `apscareerportal.com`) | nothing | every page the first page's pager names, each as full as the first | static page |
| `clearcompany` | `https://careers-api.clearcompany.com/v1/<site id>` | nothing | `totalCount` | listing |
| `harri` | `https://gateway.harri.com/core/api/v1/profile/slug/<slug>` | the brand id the profile names | the search's `hits`, read in one request | browser |
| `zoho` | `https://<tenant>.zohorecruit.com/recruit/v2/public/Job_Openings?pagename=<page>` | nothing | one unpaged reply | listing, or the page where a tenant sends a teaser |
| `recruitcrm` | `https://recruitcrm.io/jobs/<page>` | the jobs page's `Origin` header | offsets to an empty page, no row twice | browser |
| `freshteam` | `https://<tenant>.freshteam.com/hire/widgets/jobs.json` | nothing | one unpaged reply | listing |
| `paycor` | `https://recruitingbypaycor.com/career/CareerAtomFeed.action?clientId=<client id>` | nothing | one Atom feed | listing |
| `talentlyft` | `https://<tenant>.talentlyft.com/` | the layout and theme the site names | one card fragment | page |
| `join` | `https://join.com/companies/<slug>` | nothing | the `island-page-data` script's `total` | page |
| `curately` | `https://careers.curately.ai/<short name>/find-jobs` | the client id behind the short name | `total`, to the search's 1,000 window | listing |
| `hibob` | `https://<tenant>.careers.hibob.com/api/job-ad` | a `companyIdentifier` header naming the tenant | one unpaged reply, matching the page's "Total" | listing |
| `kula` | `https://careers.kula.ai/<account>` | nothing; the page carries its jobs | one page, matching its job links | listing |
| `keka` | `https://<tenant>.keka.com/careers/` | the portal id the careers page names | one unpaged reply | listing |
| `manatal` | `https://core.api.manatal.com/open/v3/career-page/<slug>/jobs/` | nothing | `count`, paged by `next` | listing |
| `recruiterflow` | `https://recruiterflow.com/<slug>/jobs` | nothing; the page embeds its jobs | one unpaged list, matching the page's links | the posting page's JSON-LD |

APS's career portal is CareerPlug's under another domain, and every
HRMDirect host redirects to the ClearCompany career site of the same name,
so neither has a format of its own; Paycor's older newton.newtonsoftware.com
feed redirects to its own. JobDiva has no public listing: its portal API asks
a Cloudflare Turnstile token of every call and answered 403 "Captcha
verification failed" without one. Factorial's career site is server rendered
with no feed (every feed path answered 404, 2026-11-28). A Dover board is named by its client id
or its slug, whichever the page carried; the slug form costs one lookup.
A Recruiterflow careers page embeds every open job as `window.jobsList`,
the same jobs grouped by department, by group and by location. A job's
`details` is its name under the other grouping (its location in the
department grouping, its department in the location grouping), so its places
are the location groups that hold it. The list has no text. The posting page
is a script shell the static fetch rejects, but its JobPosting JSON-LD holds
the whole posting, which the `recruiterflow` resolver reads; a job the board
no longer has answers 404 (2026-12-14).
A Kula careers page is a Next.js page whose React payload
(`self.__next_f.push`) carries every listed job with its offices and launch
time. Each job names its text as another row of that payload ("$24"), a text
row written as its byte length and the text with no line end, so the
payload is read row by row rather than searched. Kula's API answers only an
account's token (`ERR_TOKEN_MISSING`, 2026-12-14), so `api.kula.ai` links
name no board.
A HiBob careers site is a script shell whose page asks its own
`/api/job-ad` with the tenant (the host's first label) in a
`companyIdentifier` header; without it the call answers 401. A HiBob
customer with no careers site answers 404 and a name with no tenant 401,
and both are `BoardNotFound` (2026-12-14). An ad open in two places is two
ads. Its place is what the page shows: each posting location's display
value, else the ad's site, which can differ (Diraq's Santa Monica ad has
Palo Alto as its site). Its sections (`description`, `responsibilities`,
`requirements`, `benefits`) are stored under the headings the tenant gave
them in `sectionLabels`, because the posting page, `/jobs/<id>`, is a shell.
A Keka careers site is a script shell that loads its portal by an id only
the page names (`/ats/documents/<portal id>/careerportal/`), then asks
`/careers/api/embedjobs/default/active/<portal id>` for every active job.
That call answers a portal id the tenant does not have with `[]`, exactly as
it answers a board with no openings (2026-12-14), so the listings URL is the
careers page, spelled `/careers/`, and each pull reads the id off it: a
stale id can never read as an empty board and retire every posting. A
tenant Keka does not have redirects to `/careers/Content/TenantNotFound.html`,
which is `BoardNotFound`. A tenant's host outside `/careers` is its HR app,
not its board. Titles arrive HTML-escaped; a job's places are its
`jobLocations` by the names the tenant gave them.
Manatal's open career-page API is the data its career pages are built from,
both the classic `www.careers-page.com/<slug>` and a tenant's
`<slug>.careers-page.com`. It answers 100 jobs a page, states `count` on
every page and links `next`; a slug it does not have answers 404. A job has
no date, and no link: it is stored at the classic page's
`www.careers-page.com/<slug>/job/<hash>`, which serves it. The newer
`<slug>.careers-page.com` page links each job by a UUID the API does not
carry, and showed another title than the API's `position_name` for 10 of
Syfe's 44 jobs on 2026-12-14 (the classic page shows the API's).

**A payroll suite's careers site is read through the call its own page
makes.** Each answers JSON to the careers page's script, which the reader
calls as the page does; every board needs its company and is authoritative
(2026-11-28):

| Kind | Listings URL | What the call needs | Text |
|---|---|---|---|
| `paycom` | `https://www.paycomonline.net/v4/ats/web.php/portal/<client key>/career-page` | the session token the page carries | browser |
| `applicantpro` | `https://<tenant>.applicantpro.com/core/jobs/<domain id>` (or `isolvedhire.com`) | nothing | browser |
| `dayforce` | `https://jobs.dayforcehcm.com/<culture>/<client>/<site code>` | the site's CSRF token | listing |
| `hirebridge` | `https://hbapi.hirebridge.com/careercenter/v2/GetJobListings?cid=<cid>` | nothing | listing |

Dayforce's search stops at 500 postings, so a board stating 500 is partial.
A Workday career site on the data center's shared host
(`wd5.myworkdaysite.com/recruiting/<tenant>/<site>`) is the same site the
tenant's own host serves, search included (Clorox, Sysco, Syssero,
2026-11-28), so it reduces to the one `workday` listings URL.

**A YC company's jobs page is that company's board.**
`https://www.ycombinator.com/companies/<slug>/jobs` is server rendered with
every posting the company publishes on Work at a Startup in its `data-page`
props (Rippling 15 on both, 2026-11-28): one reply, no count, each row
naming the company, so the `ycombinator` format is authoritative and needs no
company. A row's age is relative and rounded ("about 1 year") and is not a
date. Work at a Startup's company page spells the same slug and reduces to
it. The resolver takes it only where the company's own website, as the YC
page names it (`BoardFormat.employer_site`), names no board of its own.
An ApplicantPro domain id or a Hirebridge cid that no tenant has answers an
empty list, exactly as an empty board does, so both are only ever read off
the tenant's own page, never guessed.

**Every format reduces its own pages to its listings URL.** A
`BoardFormat`'s `board_of` maps any URL on its hosts (a careers page, a
posting, an embed script, an older API) to the `Board` its matcher accepts,
and maps that listings URL to itself; `board_on_page` reads a tenant id that
only the HTML carries (ApplicantPro's domain id, Rippling's embed container,
an Oracle site the tenant named itself, a Paradox career site's asset bundle,
the career site a Teamtailor jobs widget lists); `board_page` names the page
that does when neither the URL nor its own page names the board (an Oracle
tenant's bare host, a Teamtailor "powered by" link).
Both live beside the reader and are built from its matcher's constants, so
they cannot disagree (`tests/fetching/boards/test_board_of.py` holds each to
its matcher). `core.fetching.boards.resolve` uses them to find the board a
switched-off source's stored URL points at: a URL on a platform is reduced
directly; any other URL is fetched as the employer's page, every URL in it
reduced, and one level of its own careers links followed. A URL a reader
already matches is pulled as it stands unless its format reduces it to
another listings URL: Avature reads any page of a tenant's avature.net host,
and its sign-in page reads as an empty board (Jack Henry's, 2026-12-14), so a
portal's root, sign-in, registration or posting reduces to its `SearchJobs`
page and a filtered search to the whole one. A candidate counts
only once its reader pulled it (zero postings is a board, a partial pull
that read none is not), to at most 24 requests. A link to a reader's platform on a tenant's host that names no
board by itself (a `<tenant>.hrmdirect.com` link) is followed like a careers
link, because only its page names the board. A page whose static HTML names
no board, or that refused the plain request, is rendered in the browser
(`boards.rendered`, the page fetch's headless Chrome with its DevTools
performance log on), and the same detection runs over its DOM and every
request it and its frames made, because an embed loaded by script names its
board only there: the page once, then its best careers link once. Rendering
belongs to the resolver only; a listings URL is always a reader's own call,
which ingest reads without a browser. It writes nothing:
`python -m core.fetching.boards.resolve --csv <name,url rows> --out <report.json>`
writes a report an administrator applies.

**A report is applied by the bulk import, which adds each row as a single
create would.** `api.sources.bulk_import.import_sources` takes rows (name,
listings URL, company, an optional title pattern and interval) or the report
itself, and passes each through `catalog.add`, so an imported row meets
every check a single one does and no rule has a second copy. A row whose
board a source already reads (as `check_one_active_per_board` compares URLs,
an earlier row of the import included) is a duplicate of that keeper and
writes nothing; a refused row carries its check's code. A report row whose
company, label or listings URL is over a source's limits is refused
`INVALID_ROW`, and the other rows are added. A report row is
named `<format>_<company in snake case>`; when another source holds that
name for a different board (a second iCIMS tenant of one employer), or an
earlier row of the import took it, the row is named after its board too,
`<format>_<company>_<board>`, the board being the resolver's slug, else the
tenant the format's `board_of` reads off the listings URL, else its host
(`icims_daifuku_careers_jbw`). Only when that name is taken as well is the
row refused `DUPLICATE_NAME`. A row given with its own name keeps it or is
refused. A named bundle gets
every created source and every keeper. The import is one transaction, and
its preview runs the same steps in a transaction that is rolled back
(`db.rehearsal`), so the preview is what applying would do. The Sources
page's Import action and `python -m api.source_import --report <report.json>
[--bundle <name>] [--title-pattern <regex>] [--follower <id or email>]
[--dry-run]` both call it (POST `/admin/sources/import`). Each `--follower`
follows the bundle in the same transaction through `selection.join_group`,
so a preview keeps no follow either; following a switched-off bundle refuses
the whole import.

**Existing sources change in bulk through the single edit.**
`api.sources.bulk_update.update_sources` takes rows naming a source and any
of its listings URL, company, active and title pattern, and writes each
through `catalog.edit`, the owner of PATCH `/admin/sources/{name}`, so a
repointed or switched source meets every check a single edit does and no
rule has a second copy. Rows apply in order, each checked against the
catalog the rows before it left. A row ends updated (with the columns it
moved), unchanged (it passed and moved nothing, so nothing is written),
refused with its check's code, or not found. It is a catalog batch like the
import (`catalog.batch`: one transaction under the lock both take, and a
preview that is rolled back).
`python -m api.source_update --file <rows.json> [--dry-run]` calls it.

No title pattern is a default for new sources: a create that names none
admits every title, and each import says its own (`title_pattern`). On a
production copy of 2026-11-26, 3,149 of 9,569 sources held a pattern, every
one set by whoever added the batch: 2,639 shared one of 583 characters,
longer than `TITLE_PATTERN_MAX` allows a new write, and 509 a 312-character
pattern for software, data and product roles below senior.

## A posting has one URL, whichever feed spelled it

`jobs.url` is the posting's identity, and every row, verdict and link keys on
it, so two spellings of one posting are two postings. Every URL that enters
from outside goes through `resolvers.canonicalize`, directly or through
`urls.normalize_url`: the board fetchers, the sheet-era lists, uploads, the
apply panel's lookup (`forms.posting_urls`) and mail matching. A host whose
postings arrive under several spellings gets a canonical form there, chosen
as the one spelling every form reduces to without a request. amazon.jobs is
the worked case: the board lists `/en/jobs/<id>/<slug>`, the aggregators link
`/jobs/<id>/apply`, every form redirects to the slug page, and the slug
cannot be derived from the id, so the canonical URL is `/en/jobs/<id>`.
A Rippling posting drops a locale (`en-GB/`) or `embed/` prefix, which the
aggregators carry and the board's own urls do not. A
host that is not an applicant-tracking system gets a function, not a
resolver, because a resolver's markers also make its host an ATS mail domain,
unless the marker carries a path, whose slash no mail domain matches (Apple's
and Google's resolvers). Google is the second: its feed links
`careers.google.com/jobs/results/<id>-<slug>/`, which redirects to
`www.google.com/about/careers/applications/jobs/results/` with the same tail,
and the aggregators link that path with the bare id, which answers the posting
too. So the canonical URL is the bare id on www.google.com (111 of the 121
Google rows in production were already spelled so on 2026-10-16). Both live in
`resolvers.employer_canonical`, Google's through its resolver.
Rows stored before a host's rule existed keep their old spelling; nothing
rewrites `jobs.url`.

**A link that only redirects is resolved to the posting.** The vanshb03 lists
(`internships_ouckah`, `fulltime_ouckah_2027`) link every posting through
go.vansh.nyc, a link shortener that answers 302 to the employer's posting.
No rule reduces such a link without asking, so the posting arrived twice: 252
of 300 sampled links (2026-11-27) pointed at a posting the catalog already
held. Ingest resolves every link on a host in `core.fetching.redirects.REDIRECTORS`
before anything is stored: it asks for the redirect only (the page is never
loaded), follows it while it stays on a redirector, canonicalises where it
lands, and keeps the answer in `url_redirects`, so each link is asked once.
The posting is stored under that URL with the link as its `raw_url`, and a row
stored under the link before is observed `unlisted` by the source, which now
lists the posting at its own URL: the row leaves every board while the posting
stays open. A link that does not resolve stays as listed and is asked again on
the next pull.

## A board host is paced per egress address, and the pace is learned

`host_budget` holds one row per upstream host and egress address. A worker
takes the host's next slot for its address before a pull (`api.hosts`), and
the claim query skips pulls whose slot is closed, so the queue is a buffer the
host's own rate drains.

A 429 holds the address off and defers the pull (`Deferred`: back to
pending with `not_before`, no attempt spent); the first after an answer also
slows the address (below). A deferred pull is claimed by when it is due again, not by when it
was made (`CLAIM_ORDER`), so a refused tenant goes behind the host's other
pulls instead of taking every slot the host opens. A 429 is per host and
address, but a host can refuse one tenant and serve the rest: on 2026-11-17
Workday refused gdit and answered kohls from the same address. A response carrying `x-amzn-waf-action` is the
same refusal: an AWS WAF challenge, which Eightfold answers with a 405.
Counted as a failure it would switch the board off.

**Workday listing pulls and posting reads go through the standard library,
not the requests session** (`client.stdlib_session`, used by `paced_post_stdlib`
and `ats.Workday.get`). From
2026-11-16 Workday's Cloudflare answered the session 429 from every fleet
address while urllib from the same address got 200; on 2026-11-20 FHLBNY
refused the session four times in four and served urllib four in four,
alternated 15 seconds apart. The posting reads stayed on the session until
2026-11-21, when it got 429 for every tenant from both fleet addresses while
urllib got 200, so half of Workday's postings went to the browser and fired
`ats_text_collapse` on dozens of tenants. It returns a `requests.Response`,
so the refusal handling above reads it unchanged, and the pulls still wait
on the `myworkdayjobs.com` floor in `ingest_host_pace_seconds` (with no
floor the gap decays to zero) and the host budget.

The standard-library client retries a 5xx as the session's adapter does
(three more tries, one, two and four seconds apart) and never a 429, and the
Workday pager asks once more for a page whose body is not JSON. A tenant read
through thousands of sliced searches otherwise fails whole on one server
hiccup: Walmart failed every pull from 2026-11-21, on a 502 and then an empty
answer.

**A Workday posting its tenant took down answers 403 with error S22.** The
body is Workday's own JSON (`{"errorCode": "S22", "message": "permission
denied"}`), and `ats.Workday` reads it as gone, as it reads the 404 (S21) of
an id that never existed. S22 belongs to the posting, not the career site:
the read ignores the site segment, so under a site name that does not exist
a live posting still answered 200 and a taken-down one S22 (2026-11-25), and
a renamed or private site cannot close live postings. Any other 403 stays an
error, so a blocked address never closes a posting. Read as an error, the
takedown fell through to the browser and was recorded as a fetch that
returned nothing: advanceauto's 661 failed reads of 2026-11-24 all answered
S22 a day later, none had been closed, and Workday as a whole had 1,578
available postings retrying and 255 given up (2026-11-25).

**A posting read takes a slot from the same budget, and a waiting pull
goes first.** `api.page_refresh.refresh_page` takes this address's slot for the
board host (`hosts.take_read`) before it asks the resolver, and for the
posting page's own host before it fetches that, when the two differ. An open
slot goes to a pull instead while one is waiting on the host that this
address can take: pending, due, not refused here, with a live worker on the
address that claims ingest. A pull discovers postings; a read fills in one
already found. A read without a slot asks nothing, writes no row, and is
deferred like `host_paced`; ingest's page caching counts it as `deferred`,
apart from `fetch_failed`, which `worker_fetches_failing` reads. Every read
path goes through it: ingest's page caching, `fetch_missing_content`,
uploads, filter runs, reverification, the explain and admin re-check routes;
the apply flow's `external_posting` takes the same slot before its ATS read,
and `read_form` takes a pull's. Until 2026-12-06 reads took none: after the
holds were made to end, reads kept asking Workday while every address was
held, their 429s renewed each hold as it lapsed, and 735 due Workday pulls
started none in 20 minutes.

A posting read the board answers 429 (`Status.REFUSED`) is a refusal
like a refused pull's and is deferred like `host_paced`: no row is
written and it does not go on to the browser, which would ask the same host
again. A read the board answers ends the address's refusal streak, as an
accepted pull does.

**A host with a request rate books each address's time for every request a
pull makes.** `host_requests_per_hour` names a rate per address for a pace
key (set by default for `myworkdayjobs.com` and `apply.workable.com`). A pull of it
takes the slot for its estimated requests (the scheduler's, in the task's
payload) and pushes `host_budget.pulls_open_at` that many request intervals
out, times the address's slowdown; `hosts.settle` corrects that to the
requests it made once it ends. A pull of it keeps only the floor as its gap,
so the rate is the one thing spacing a rated host's pulls. The
claim starts no pull of the host on that address before `pulls_open_at`, so
a backlog drains at the rate however long it is, and a thousand-page Workday
tenant costs the address a thousand requests' time, not one slot. Posting
reads keep to `next_allowed_at` alone and yield only to a pull the address
could start now, so a pull booked far ahead does not starve the reads that
fill in what it found. The scheduler takes a rated host's boards only while
the host has room (`hosts.room`): its open addresses (a live worker that
claims ingest, not held off) at their slowed rates over the cycle, less what its
waiting pulls are estimated to make. A board the rate cannot reach as often
as its interval asks is pulled less often instead of queued: before the
rate, the computed cadence (#2190) asked Workday for about 140,000 requests
a day against the roughly 35,000 it had served, and Workable refused every
address within eight hours of the cadence's first cycle.

**A refusal holds an address off once per streak step, never again while
the hold lasts.** A refusal sets a hold (`host_budget.held_until`): the
host's `Retry-After` when it sends one, else 30 seconds doubled by each
refusal since the last answer, capped at `host_pace_cap_seconds` and
shortened by up to a fifth at random so held addresses do not probe
together. A refusal before `held_until` came from a request already in
flight when the hold began; it raises neither the
hold nor the streak, and only a longer `Retry-After` extends it. Every row
is per address, so a block on one address leaves the others pulling.

**The first refusal after an answer slows the address, and the clock
undoes it.** It doubles `host_budget.slowdown` (at most `hosts.SLOWEST`,
16, and once per 30 seconds, so one burst of in-flight refusals slows it
once), and the slowdown halves every `hosts.RECOVERY_HALF_LIFE` (15
minutes) after `slowed_at`, so the most slowed address is back at its
configured pace in an hour whether or not it made a request meanwhile. It
divides a rated host's rate for pulls, and multiplies the gap posting reads
and unrated hosts keep: the floor unslowed, then the longer of the floor
times the slowdown and 30 seconds times one less. `pace_seconds` is that gap
as of the last take or refusal. Until 2026-12-09 the refusal doubled the gap
itself and each answer took a tenth off: an answer comes one gap after the
last, so a gap of hours took a day back, and Workday's reached 11,769 s on
an address it was answering while its request rate already spaced the
pulls (20 of 770 due Workday pulls ran in 40 hours). Until 2026-12-06 every refusal
restarted the hold: posting reads, which take no slot, kept each Workday
address held for a day at a time from 2026-12-01 (streaks up to 1,873), and
739 Workday pulls, the only requests that could end a streak, waited five
days unclaimed.

**A pull due for `ingest_overdue_hours` and still unclaimed is a critical
`ingest_pulls_overdue` alert, one per host**, naming each address held off
that host, until when, and its streak. The claim and `queue_stalled` skip a
pull whose slot is closed, so neither sees a hold that does not end;
`ingest_backlog` counts the whole queue and fires at the daily burst whatever its cause. An
alert listing held addresses means the hold is the cause: read the host's
rows in GET `/admin/host-budgets`. One listing none means no live worker that
claims ingest is taking the host's pulls.

**A pace is kept under one key, and `core.fetching.hosts.pace_key` is the
only thing that computes it.** The `host_budget` row a pull takes, the
`ingest_host_pace_seconds` entry, the floor of the page pace inside a pull
(`client.pace`, which every pull request waits on whatever its format) and a
form read's budget all ask it, so a refusal learned by one is the pace of the
others. A key can cover many hosts: Workday tenants are `myworkdayjobs.com`,
every Greenhouse host is `boards-api.greenhouse.io`, and every Eightfold
tenant is `eightfold.ai` whatever domain it serves from. One WAF fronts the
Eightfold tenants, and once it challenged an address on 2026-10-05, Lockheed
Martin, Northrop Grumman, CACI, PayPal and Netflix all answered 405 for a few
minutes (Microsoft's tenant did not). About 110 requests a minute from one
address held for ten minutes; the limit itself was not measured. A change to
the key folds the rows kept under the old one in the same change, widest gap
and summed counts, or they sit on the host budgets page and in the blocked
detector forever (`bc1978f126b4`). A host matched against a URL prefix
(`fetch_host_limits`) is the literal `hosts.hostname`, not the pace key.

**Whose turn a page waits for is `hosts.slot_key`, and only Workday splits
it.** Inside a worker a page waits out the floor since the last request of
the same slot. Workday refuses per tenant (gdit and kohls above), so each
tenant is its own slot under the shared floor and budget. With one slot,
every Workday pull in a worker took turns at one page a second: from
2026-11-20 Walmart's pull averaged 182 minutes (114 before), Citi's 67 (18)
and Accenture's 50 (3), with up to 10 pulls on one worker queued behind it.
A worker now asks Workday at most its concurrent pulls times the floor's
rate: at production's 1-second floor (2026-11-25) and peak concurrency of 4
pulls a worker, 10 on the largest (2026-11-22 to 11-25), 4 to 10 a second,
which the platform served unpaced until 2026-11-19. Eightfold and Greenhouse keep
one slot: one WAF fronts the Eightfold tenants.

**A pull reports its requests while it runs.** `client.on_request` sees
every request of the pull it wraps, named by its url, parameters and body,
and ingest writes the count of distinct ones as the task's progress at most
once a minute (`total` is 0 until the pull ends). A pager asking the same
page again adds nothing, so a looping pull still reads as stalled. The
write is best effort, and a task that is cancelled or no longer this
worker's stops its pull without counting as a failed one.
Before, progress moved only after the pull, and a sliced tenant read for an
hour or more raised `task_progress_stalled` on a pull that was working.

**A 403 only one address gets is that address's, for that board.** When a
pull is answered 403 and another address pulled the same source within
`ingest_other_address_days`, still has a live worker that claims ingest, and
has not been refused on this task, the address goes on the task's
`refused_by` and the pull is deferred, spending no attempt and no failure
(`tasks.ingest.refused_here`). Without a live worker on the other address the
pull would wait for nobody, and no new pull is made while one is pending. The claim and `queue_stalled` skip a task for
an address it lists. With no such address the 403 is the board's and fails
as before, so a board that refuses everyone is still switched off. It widens
no host gap, because one host key covers every Workday tenant. oracle_inova
answered one address 403 on every pull from 2026-10-29 while two others
were never refused, and it reached 7 of the 8 failures that switch a board
off (2026-11-25).

apply.workable.com refused 143 of 172 boards the hour a bundle first pulled,
on one address two workers shared. That is why the row is per address, and why
the worker names its address in `JOBTRACKER_EGRESS_GROUP`. The
`ingest_host_failing` detector names the host when pulls fail against one
upstream. A worker idle beside pulls whose slots are closed is not stalled.

## Everything a board returns is stored, once

Every pull records every listing in `listings`, matched by the pattern or not.
Each row holds the posting text the listing call carried and the raw record
minus that text. Greenhouse (with `content=true`), Lever, Ashby and Gem carry the
text; it is assembled by the same function in each vendor's
`core/fetching/ats/` module that its resolver uses, so it is what a
per-posting fetch would have returned. ByteDance carries it too, as a description and a requirement, and Jibe carries it; neither has a
resolver. Amazon carries it too (the description and both qualification
lists); it has no resolver, so a re-check fetches the posting page. Goldman
carries it (`ats.goldman.goldman_text`), and its resolver reads the same text back
from the site's GraphQL `role`. Google's feed carries it, and the `GoogleCareers`
resolver reads the same text back from the posting's page. The page's text is
the site, its navigation and a search sidebar with the posting about 4,500
characters in, which the static tier stored over the feed's text on every
re-check (239 postings on 2026-12-01, #1792); the posting is the row in the
page's first data block (`ds:0`), and that block is empty for a closed
posting (6 of 6 gone from the feed, 3 of 3 still in it answered their row),
which is the resolver's GONE. A browser reads the same site, so a Google
posting the resolver could not read is never fetched as a page: `refresh_page`
records a failed fetch, which waits and gives up like any other, and the
posting keeps the feed's text (#1913). JazzHR, Jobvite, Pinpoint,
Teamtailor, PageUp and Recruitee carry it whole and have no resolver. Workable
carries it (below), and its resolver reads the same text back. Workday,
SmartRecruiters, Oracle Recruiting, Rippling and Apple list without the text,
so their postings get it from the matching resolver, one call each, when a
check needs it. An iCIMS portal card holds a snippet, which is not
the text and is not stored; the iCIMS resolver reads the text from the
posting's frame. Taleo, IBM, Avature, BambooHR and Breezy list without the text and
no resolver returns it, so their postings get it from the page fetch tiers
below. Every careers.ibm.com page answers the static tier with an AWS WAF
challenge (202), so IBM's text always comes from the browser (7 of 7 listed
postings read on 2026-10-05); the static tier read Bloomberg's and Two Sigma's
Avature posting pages whole the same day. Eightfold lists without the text,
and its resolver reads it from the tenant's detail endpoint. A BrassRing row
carries one section of the posting as its summary, which is not the text and
is not stored; the `BrassRing` resolver reads the text from the posting page,
whose fields sit as JSON in its `preLoadJSON` input, which no page tier reads.
A delisted id and a made-up one both answer that page with `Jobdetails` null
(2026-11-01), so the resolver never says GONE.
A Phenom search
row carries a teaser, which is not stored, and the Phenom resolver reads the
text from the site's `jobDetail` widget. A SuccessFactors Career Portal export
carries each requisition's whole description.

**A Workable board is read from its widget feed, one request a pull.** The
listings URL keeps the paged search's form
(`https://apply.workable.com/api/v3/accounts/<account>/jobs`), which names the
account; `read_workable` asks
`/api/v1/widget/accounts/<account>?details=true` for it. That one unpaged reply
holds every published posting with its whole text: the description,
requirements and benefits the resolver's detail call (`/api/v2/.../jobs/<id>`)
returns as three fields, as one body with a heading before the last two. It
lists a posting once per place, and the rows fold by shortcode. Its postings
matched the search's one for one on three boards (26, 10 and 232) on
2026-12-07. The search answers ten postings a reply and no text, so a pull was
a request per ten postings and each new posting one more read: from 2026-12-06,
with every board due at once under the computed cadence, that was about 1,000
requests in three hours, and Workable refused every fleet address with
"Access is temporarily blocked" and a Retry-After of about eight hours.

**A board on its employers' own domains is known by its sources, never by a
URL's shape.** An Eightfold tenant posts on its own host
(`jobs.northropgrumman.com/careers/job/<id>`), so `refresh_page` looks for
a source whose listings URL is an Eightfold search on the posting's host and
hands that URL to `resolvers.resolve`; without one the resolver does not answer.
A posting on `<tenant>.eightfold.ai` is on Eightfold's own host, which the URL
does prove, so it resolves without a source: aggregators link PayPal's and
Micron's postings there, and their stored pages were the shell (218 postings
on 2026-12-01, #1792).
A posting host that differs from its listing host (Bayer lists on
bayer.eightfold.ai and posts on talent.bayer.com) is not resolved. Phenom is
known the same way: a posting `https://<host><prefix>/job/<id>` resolves only
beside a source whose listings URL is `https://<host><prefix>/search-results`,
the same host and language. `resolvers.listing_prefixes` names the listings URL
either format would have, and `resolvers.resolve_listed` picks the resolver by it.
Phenom's page is a shell too: the static tier read 445 to 922 characters of
navigation from six sites' postings on 2026-11-01, and 8,869 from Merck's,
which clears the gate with no line of the posting. Its `jobDetail` answers a
made-up id with 200 and no job, so the resolver never says GONE. The page is
a shell that clears the static gate: on 2026-10-05 the static tier returned
139,000 to 163,000 characters for eight Lockheed and Northrop postings, the
title and the site's theme JSON with no part of the description, and a removed
posting's page is the same shell. So a posting with an Eightfold source, or
on eightfold.ai, whose resolver did not answer skips the static tier and goes
to the browser. On eightfold.ai that holds for any page under `/careers/job/`,
including `/careers/job/private?pid=<id>`, which a tenant's listing links and
no resolver reads (`Eightfold.serves_shell`).

**A board whose page is a shell gets a resolver, because the static tier
cannot tell a shell from a posting.** The static tier accepts any page whose
extracted text clears `static_fetch_min_chars`, and a careers site's navigation
alone can clear it. Apple's posting page builds its text from JSON embedded in
the page: on 2026-10-05 the static tier returned 3,268 to 3,322 characters for
nine postings, none of them the posting's own text, and a check would have
judged the site's menu. The `Apple` resolver reads
`GET https://jobs.apple.com/api/v1/jobDetails/{id}` instead (45 of 45 listed
postings, 2,014 to 6,655 characters, every one with its qualifications). Its
404 is the closure: 68 of 68 requisitions the board no longer listed answered
it. Its 200 is not proof of listing, since one requisition the board no longer
listed still answered 200 with full text, so that closure comes from the
board's authoritative pull. A new board gets the same check before it is
switched on: does the static tier's text contain the posting.

**A resolver says GONE only on an answer the board gives a closed posting and
nothing else.** Measure it against ids the board no longer lists (an
aggregator's history against a fresh pull) and ids it does, and open a few of
each in a browser. Anything that also answers an outage or a made-up id is
ERROR, and the page tiers and the board pull decide. Goldman's `role` gives
44 of 44 delisted roles the same INTERNAL_ERROR a made-up id and an upstream
failure give, and their pages read "Oops, something went wrong", so the
`Goldman` resolver never says GONE. IBM's Avature host redirects a closed
posting to `/careers/Error` before any WAF challenge: 19 of 19 delisted ids
did, and 9 of 10 listed ids went to the posting instead. The tenth was a
posting the search index still listed and IBM's own page called closed, so
the `Ibm` resolver reports that closure, and a closed posting can stay in an
authoritative pull until it does. An open IBM posting is UNSUPPORTED there,
and its text comes from the browser.

Rippling answers a posting its board no longer lists with 404 and
`{"ok": false}` (20 of 20 delisted, 9 of 9 listed answered 200, 2026-10-16),
and a board that does not exist with 404 and `RESOURCE_NOT_FOUND`; only the
first is GONE. Gem's 404 ("Job post with ID ... not found") was seen only on
made-up ids, with no delisted id on record, so the `Gem` resolver never says
GONE and its closures come from the board pull.

Every resolver asks through `AtsResolver.get` or `post`, so a request that got
no answer is ERROR the same way everywhere. `from_response` (404 and 410 are
GONE) is for an endpoint whose path names the posting. A resolver whose
endpoint does not (Goldman's GraphQL gateway answers a missing role 200 and a
wrong path 401, measured 2026-10-10; IBM answers with a redirect) maps the
status itself, because a 404 there is the endpoint moving, and reading it as
GONE would close every posting on the board at once.

**A listing's text is stored only when it is the whole posting.** Ingest stores
a non-empty `description` as the posting's content and never fetches the page,
so a partial text is judged as if it were complete. IBM's index carries a
256-character snippet and a `body` that drops the headings, the education and
the years of experience (posting 134730: 3,668 characters of a 7,663-character
page, 2026-10-05), so `read_ibm` stores neither. A Goldman role without
`descriptionHtml` (5 of 953) stores none, rather than its title and place.
A SuccessFactors feed item carries the posting's whole body as HTML, stored as
title, location and the cleaned body (L3Harris posting 1407143600: 4,312
characters against the page's 4,243-character job description, ending on the
same line, 2026-10-05).

A row stays after the board stops listing it; nothing deletes `listings`
rows (see "Always retain all data" in
[engineering-standards.md](engineering-standards.md)). So a row existing says
only that some pull once listed the url. **A reader that means "the board
lists it now" filters with `catalog.LISTED_NOW`:** the row's `last_seen_at`
is no more than `listings_seen_refresh_hours` behind the newest `last_seen_at`
of its source. A pull refreshes every row it lists that is older than that
interval, so every listed row passes; a dropped row stops passing within the
interval plus one pull; a source whose pulls fail keeps its rows current,
because nothing newer moves its newest row. The admin screened list and the
pattern preview's `would_add` and `would_drop` read it.
The preview's title counts and samples read every row, so a candidate pattern
is judged against every title the board has listed.

**A pull rewrites a listings row only when the row would change.** Equal
content is filtered out before the insert, so an unchanged row gets no new
version, no lock and no WAL (rewriting every row was 9.17 GB of WAL a day,
99.2% unchanged, 2026-10-03). Four rules keep it
that way, and a change to the upsert must keep all four:

- Compare what the row would hold after the update, not what the board sent.
  `date_posted` keeps the first date seen, so a board that dates by age
  ("Posted 3 Days Ago" on Workday, "5d" on the markdown lists) sends a new
  timestamp every pull and that is not a change. An empty description means
  the listing did not carry the text, and keeps the stored one.
- Filter in the `SELECT` feeding the insert, never in a `WHERE` on
  `DO UPDATE`. `DO UPDATE` locks the conflicting row even when its `WHERE`
  refuses the update, and the lock is a logged page write.
- Set `description` and `raw` from the old row when they are equal. Postgres
  reuses a TOASTed value only when it is handed the old row's own pointer. A
  value from `EXCLUDED` is a fresh copy and is written out again in full.
  A field's reference columns (below) move with it: all four from the old
  row or all four from the new one, so no reference outlives its value.
- No index on a column a refresh moves. `last_seen_at` was in the source
  index, and no update could be heap-only (860 of 1.17M a day). The index is
  on `source` alone, with fillfactor 80 so a page has room for the new
  version.

`last_seen_at` is refreshed only once it is older than
`listings_seen_refresh_hours` (24 by default). It can therefore lag the last
pull that listed the row by up to that interval. The admin screened list
returns it with that lag.

**A listing points at the pattern that judged it; it does not copy it.**
`title_patterns` holds each distinct pattern text once, keyed by the SHA-256
of the text (a btree entry cannot hold a long pattern), and
`listings.pattern_id` points at the one whose match set `kept`. Readers join
it. A digest match is accepted only when the text is equal
(`catalog.title_pattern_id`), and rows are never updated or deleted, so a
pointer cannot outlive its text. The upsert's change check compares
`pattern_id`.

A candidate pattern is judged against this table (`pattern-preview`) before it
replaces the live one. A posting a wider pattern admits arrives in `jobs` on
the next pull, and ingest stores the carried text as the posting's content
instead of fetching the page.

Scraping is the action that gets the fleet blocked, so a backtest or a
backfill reads this table rather than asking a board twice. The content
backfill (`tasks.content`) stores a listing's carried text as the posting's
`listing text` before it fetches any page: ingest caches only the postings it
dates, and a backfill that ran between a pull's upsert and its caching read
the page of a posting whose text was on record (3,911 such first reads in the
8 days to 2026-12-07, Amazon's and Allianz's ATS text collapse alerts among
them). Nothing else downstream reads it.

## A listing's text and raw record can be held by reference

`core.payloads.objects` owns verified object storage and bundle rules.
Where the objects live is `core.payloads.backends`: an S3-compatible bucket
when `JOBTRACKER_S3_BUCKET` is set, else the directory `JOBTRACKER_DATA_DIR`,
with the same keys and bytes either way. A directory serves one machine only;
`core.payloads.stores` records the store each process opens in
`payload_stores` and refuses to start a process whose store disagrees with
the instance's, so a second host cannot write payloads the first cannot read.
`python -m api.payload_moves to-s3|to-directory` copies every object between
the two, resumably, and its `--finish` pass records the move
(`payload_stores.moved_to`): a reference naming the old store is then read
from the new one (`stores.moved_into`), so no row is rewritten.
Tests run on a directory store (conftest); a test that inspects or breaks the
store uses `tests.payload_store_support`.
`core.payloads.listings` owns listing fields stored inline or by reference.
Keep listing readers and writers on that module so both shapes resolve to the same value.

**An object no row names is collected; a writer claims a key before it names
it.** `core.payloads.collection` lists the store once a day
(`collect_payloads`, `payload_collection_mode`: `dry_run` by default,
`collect` to delete), marks every `payloads/` object no row in its
`REFERENCES` names and last written more than `payload_collection_grace_days`
ago, and deletes it on a run at least `payload_collection_settle_hours`
later if still nothing names it. A bundle stays while any row names any
member. `uploads/v1/` is never touched. A writer claims every key before a
row names it (`core.payloads.objects.claim`, over `payload_reference_claim`),
which removes the key's mark, or refuses a key whose object is being deleted
with `PayloadUnavailable`. Every upload claims its key; a writer that names
an object it did not upload in the same call claims it itself before its
write, as `core.payloads.listings.reference_columns` does for a reference
reused from a stored listing. A new column or payload key that names an
object goes into `REFERENCES`, and its writer claims, in the same change;
`tests/test_payload_collection.py` fails on a bytea `*_object` column the
collector does not read. There are no triggers: one on listings could not be
created behind a long upsert and stopped a roll on 2026-12-09. The module docstring
holds the protocol and why no reference loses its object. By hand:
`python -m tasks.payload_collection [--collect]`.

**A reference names an object's canonical JSON, never how it is stored.**
Every digest and size a row holds is of `encode_payload(value)`; the bytes
under the key are either that JSON or a zstd frame of it
(`core.payloads.objects.stored_form`), and say which by their first bytes
(canonical JSON is ASCII, so it never opens like a frame). Every reader
decodes at most the referenced size plus one byte, then checks size and
digest (`verified_bytes`). `payload_compression_mode` decides what an upload
stores: `off` (the default) plain JSON, `write` the frame whenever it is
smaller, `migrate` that plus `compress_payloads`, which rewrites each
referenced object still stored as JSON at its own key. Never put the
encoding in a reference or a key: version 1 did (`.json.gz`, version 1), and
leaving it meant rewriting every row that named one (#908) before its reader
could go (#919). With the encoding in the bytes, a store can hold both forms
of any object, change one into the other in place, and no row knows.
`BUNDLE_MAX_BYTES` bounds a bundle's canonical JSON, which is what a reader
holds once it decodes one. The rewrite, why it works with the bucket at its
quota and how it cooperates with the collector are in
`core.payloads.compression`; the rollout is in observability.md.

Each field of `description` and `raw` can be a
member of a verified bundle object: `<field>_sha256` is the SHA-256 of
`encode_payload(value)` and names the member, `<field>_object` is the bundle's
SHA-256 (the key is `payloads/v3/sha256/<hex>.json` in the configured bucket)
and `<field>_object_size` the length of its canonical JSON. The three are set together or not at all
(`ck_listings_<field>_reference`). A referenced field's inline column holds its
default, `''` or `'{}'`, which is not the value. An empty description is never
referenced: `''` with no reference is "the board never carried the text".

**Every reader of `description` or `raw` selects `core.payloads.listings.COLUMNS`
and goes through `core.payloads.listings.resolve`.** Selecting the inline columns
alone reads `''` and `'{}'` for every referenced row. A reference that cannot
be read, or reads a value whose digest differs, raises `PayloadUnavailable`;
it is never a listing without text.

**The change check trusts a digest only beside its reference.** A stored
referenced value equals an incoming one when the digests match; an inline
value is compared as itself. A writer that stores a value inline writes no
digest, so no older writer can leave a digest that disagrees with the value
beside it.

**A pull writes references, uploaded before its upsert.**
`core.payloads.listings.reference_columns` reads the reference columns of the rows
the pull lists (never their text), reuses a stored reference wherever an
incoming value's digest matches one, and uploads every other value with
`PayloadStore.put_bundle`, outside any transaction: one bundle per pull, split
at `BUNDLE_MAX_BYTES`, members named by their own digest. A re-pull of
unchanged content uploads nothing and writes no row version, as before.
Objects are content-addressed and never deleted; an upload whose rows lost a
race stays unreferenced.

**An outage writes inline, never fails the pull.** Unconfigured or failing
storage puts the values that needed an upload inline with no digest, and the
pull counts them as `listings_inline` on its task and in a
`listings_stored_inline` event. Failing the pull instead would stop the
catalog upsert and the page caching that ride on it, for an archive nothing
downstream reads. Nothing stays half moved: an inline value never equals a
referenced one in the change check, so the next pull that lists the row moves
it, and the backfill reaches rows no pull lists again (switched-off sources,
rows no board lists any more). An empty description cannot be compared, so a
pull without text leaves a stored inline description to the backfill.

**Rollout order.** Deploy the compatible reader (the release that added the
columns) to every API and worker before the reference writer: an older
writer compares `description IN ('', stored)` and would write new text
inline beside a reference every reader still follows. Rolling back past the
reference writer is safe to the compatible reader, which writes inline and
clears the reference it replaces; rolling back past the compatible reader
needs `restore` over the whole table first.

`python -m api.migrate_listings MODE --limit N` is the backfill. Each
invocation takes at most N rows after `--after URL` in url order, in pages of
`--chunk-size` rows (default 1,000) with `--workers` pages in flight. Repeat
from the printed `after` until `exhausted` is true.

- `count` classifies rows `inline` or `referenced` without reading TOAST or
  objects.
- `externalize` reads a page's inline values, uploads them as bundles outside
  any transaction, then in one short transaction locks the page with
  `FOR UPDATE SKIP LOCKED`, requires each row unchanged, and replaces each
  value with its reference and the column default. A row a pull holds or
  rewrote in between is `changed`: left as it is, listed under `failed`
  (exit 1), and reached by a rerun. An upload failure is `unavailable` and
  stops the cursor before its page, with nothing written.
- `verify` reads every reference through `resolve`, each bundle once per
  page; a missing or altered object is `unavailable`.
- `restore` is the rollback: it writes each referenced value back inline and
  clears its reference, leaving the row exactly as an inline writer stored it.

Done means `count` from the start reports no `inline` and `verify` no
`failed`. A page of rows is one bundle, so the table is about 650 PUTs, not
one per value. The TOAST a move frees is reused after vacuum; the files shrink
only with a rewrite.


## A page's text is held by reference

`core.page_fetches` owns both shapes of a fetch's text, as
`core.payloads.listings` does for listings. Page text was most of the
database (5.2 GB of 22 GB on 2026-11-26), so it lives in object storage: a
fetch's text is a member of a verified bundle object, `content_sha256` names
the member, `content_object` and `content_object_size` the bundle, and
`content_chars` keeps the text's length. `content` is then NULL. The four
are set together or not at all (`ck_page_fetches_reference_whole`).

**The writer uploads before the row exists.** `page_fetches.record` and
`record_many` upload the text with `PayloadStore.put_bundle`, which reads it
back, then insert the row holding the reference, outside any transaction.
Ingest stores listing text a page bundle at a time. Storage that cannot take
the text leaves it inline rather than losing the fetch, as a pull does for
listings; nothing else writes text inline.

**Page bundles are `PAGE_BUNDLE_MAX_BYTES` (256 KB) wide.** A bundle is read
whole to resolve one member, so its width is what one page read costs. With
the 8 MB bundles first used for page text, 2,000 random held pages took 16 s
beside the store and 153 s from a remote worker; a 10 KB GET took 4 ms and 220 ms
(2026-11-26). The constant's comment carries the measurement.

**Every reader of page text selects `content_ref` beside `input_content` from
`page_texts` and passes its rows through `core.page_fetches.resolve`.** A held
row reads NULL in `input_content`, so a reader that skipped it fails on None
rather than judging an empty page. `resolve` reads the bundles its rows name
concurrently, once each, before filling any row; an inline row costs
nothing. A link that cannot be read, or reads something else, raises
`PayloadUnavailable`; it is never a page without text. Resolve outside a
transaction. `core.page_fetches.text_of` reads one fetch by id.

**Read only the text that will be used.** Every read is an object GET, so a
reader resolves the pages it will send to a model, not every candidate's. A
managed-board run reads text only for jobs without a decided verdict
(`tasks.managed_boards._with_pages`), as the personal filter run does
(`execute_live`): a board's candidate list reaches 40,029 jobs, almost all
decided on any run after the first.

**Length is `page_texts.chars`, never `length(input_content)`.** It is the
stored length on a held row and `length(content)` on an inline one, so "longer
than MIN_CONTENT_CHARS" is answered the same in both shapes.
`idx_page_fetches_url_text`'s predicate spells the view's condition and
`CONTENT_LATERAL`'s exactly, which is what keeps the lookup index-only.

**SQL that computes on the text cannot see a held row.** A hash or a cut of
the text is computed in Python from resolved text (the comp sweep's
`content_hash`). `ledger_rows` rebuilds an answer's input in SQL and reads
NULL for a held fetch, so the admin ledger rebuilds it from the resolved
text through the same `core.verdicts.inputs.sql`, every row of a page in one
resolve. The admin ledger's search does not match page text.

**Inline text stays inline.** A row written while storage was unavailable,
or before references, keeps its text in `content`; every reader takes both
shapes through `resolve`. The move that once took every such row to object
storage is finished and removed.

## A page that is not its posting is never the posting's text

A fetch can bring back a page that is not the posting: Workday's maintenance
notice ("Workday is currently unavailable"), saved as a passed fetch for 1,304
postings across 113 Workday sites by 2026-11-27, most on its weekend
maintenance windows; a career site's shell that renders without the posting
(Tower Research's 37 roles shared one text); a cookie wall; "page not
found". Every posting with such text embedded the same, read as a perfect
match for every other, and was judged by filters on the notice: 385 custom
verdicts were rejections read off the maintenance page.

**Such a fetch is named in `page_text_rejections`, and `page_texts` leaves it
out.** The fetch stays, as the record of what the page said, and keeps its
status: re-verification judges the page it has just fetched, so it still
reads a closure page ("This job is no longer available"), which is evidence.
New-posting verification reads the posting's text through `page_texts` and
does not see one. Every reader of a posting's text goes
through `page_texts` and so falls back to the posting's newest fetch that is
its own (`CONTENT_LATERAL` is `ORDER BY id DESC LIMIT 1` over the view), or
finds none and fetches again. A reader asking what one fetch held, by id,
reads `page_fetch_texts`, which keeps them: what an answer read
(`core.page_fetches.text_of`, the admin ledger) and what a managed-board run
froze.

**The rule is `core.page_fetches.foreign`.** A text stored for postings with
different roles is a page that came back the same whatever was asked for. It
is still a posting's own when it names that posting's role, every title word
of three letters or more as the start of a word of the text, without level
numerals ("Engineer II" is the role "engineer"). So a fetch is rejected when
its text is shared across roles and does not name its own role. ATS text and
listing text (`BOARD_RECORDS`) are the board's own record of one posting and
are never rejected: of the 4,826 texts stored for more than one title
(2026-11-27), what the role test would reject among board records was nearly
all real postings under variant titles (a feed's "Associate I" and
"Associate II", a curated list's renamed title, French and English names),
where among pages the fetcher read itself it was nearly all notices, shells
and cookie walls.

**Judged when written, and again when a text becomes shared.**
`page_fetches.record_many` judges each fetch it writes against the text's
fetches so far, so a page already known to come back the same is never
served as a new posting's text. A text becomes shared later, when another
posting's page comes back the same; the `judge_page_texts` task
(`tasks.page_text_judging`) walks `page_fetches` in id order, judges every
text a new fetch carries across all of that text's fetches
(`idx_page_fetches_content_sha256`), and resumes from the latest run's
`through`. A fetch whose text is inline has no stored digest, so the walk takes it from
the text. It runs only beside the database: it reads the shared texts from
object storage.

**A wrong rejection backs off like a failed fetch.** The rule's known miss is a
title carrying a word its page never says: a location or seniority suffix on
one description shared by several postings ("Software Engineer - Austin" and
"- Denver" on a page that says neither). Such a posting has no text and its
next fetch is rejected again, so a rejected fetch counts toward the fetch
streak (`api.page_refresh.FETCH_STREAK`) and the posting is retried less often, then
not at all, as any page that keeps failing is.

**An answer read off a rejected page is no evidence.** The `verdicts` view,
which every reader of a decided answer goes through, leaves out an answer
whose `page_fetch_id` is rejected, so the posting reads as not yet answered
for that check and is asked again on its own text. The maintenance page alone
had carried 385 custom rejections, 67 closed checks read as open and 70
clearance passes (2026-11-27). A closed check's rejection stays: a closure
page is shared across roles and names none, and it is still what the closed
check reads. The sweep marks a newly rejected fetch's postings in
`latest_posting_checks_dirty` in the same transaction, so the projection is
folded again and read live from `verdicts` until it is.

**A page that is not the posting is never asked about it.** `refresh_page`
returns a page its writer rejected with `Page.own` false. A filter run and
filter preparation skip it, so no custom check is paid for on a notice, and
`refresh_content` returns no text for it, so an upload's parse and the
content backfill treat it as a fetch that brought nothing. Verification
still reads it, for the closed check's sake.

**What was derived from a rejected text is redone.** The sweep removes a
newly rejected fetch's embedding in the same transaction, so
`embed_postings` embeds the posting again from its own text, or leaves
it unembedded when it has none. Pay and requirements compare their stored
`content_row_id` with the posting's
current text (`CONTENT_LATERAL`) and re-derive when it moved; a posting with
no text of its own left keeps what they derived until a fetch brings one,
since none of them is a candidate without text.

## A pull rewrites a catalog row only when the row would change

`catalog.upsert_postings` follows the first two listings rules above for
`jobs`.

- The filter is the update's `SET` evaluated against the stored row, column
  for column. A feed row keeps the company and title it was first stored with
  unless they are empty, `date_posted` keeps the first date seen, `raw_url` is
  written on insert only, and an `upload` row is taken over by the first feed
  that lists it. None of those is a change unless the `SET` would apply it. A
  change to the `SET` changes the filter in the same edit.
- It filters in the `SELECT` feeding the insert, never in a `WHERE` on
  `DO UPDATE`, for the reason the listings rule gives.

`jobs` has no seen-at or updated-at column for an unchanged pull to refresh,
and its columns stay inline (the largest `locations` was 1,680 bytes), so
neither the refresh interval nor the TOAST rule has anything to apply to. The
upsert does not touch availability: a return is a `reappeared` observation.

**A person's upload is its own row, not catalog state.** `posting_uploads`
holds who added a posting by url and where reading it stands (`pending`,
`done`, `failed`), one row per upload, written only by `core.catalog`. A
takeover marks it `done` in the upsert's transaction. Saving a url the
catalog already holds, or an admin's forced reparse of a posting nobody
uploaded, writes no row: the reparse's outcome is its task's. Every reader of who
uploaded a posting, or of its extraction status, reads `posting_uploads`;
a predicate takes the non-correlated form `j.id IN (SELECT job_id FROM
posting_uploads ...)`, which plans as one hashed subplan (the board reads
measured the same rows and buffers as on the jobs columns, production,
2026-10-10). `jobs.extraction_status` is frozen, kept as retained data (the
sheet import's `done` stamps); `tests/test_catalog_one_writer.py` fails on a
write of it. A
takeover is found by reading which listed urls are still uploads before the
upsert, since afterwards their source is the feed's. A writer of both tables
takes the jobs row first.

**A UKG board is read through the search its page calls, and its text
through the posting page.** UKG Pro Recruiting (UltiPro, kind `ukg`) serves
boards at `https://recruiting.ultipro.com/<tenant>/JobBoard/<board>/`, on
`recruiting2.ultipro.com` for other tenants, and on a host of the tenant's own
under `rec.pro.ukg.net` for a tenant moved there, whose board the ultipro hosts
answer 404 (Weyerhaeuser, `weyerhaeuser.rec.pro.ukg.net`, 217 of 217 and its
posting pages the same, 2026-12-13). The listings URL is the board's
search endpoint, `.../JobBoard/<board>/JobBoardView/LoadSearchResults`, a POST
taking `Top` and `Skip` that states `totalCount`. A page past the end is empty
and states 0, so the count is read off the first page; a board that does not
exist is a 404. Walks at 50 and 100 returned Salas O'Brien's 447 of 447
distinct on 2026-11-01, and `read_ukg` raises `PartialPull` short of the count.
The tenant's robots.txt disallows `*/JobBoardView` and allows `*/JobBoard/`,
so the search runs once per pull and never per posting. Rows carry no company
and a summary only. The posting page
(`.../OpportunityDetail?opportunityId=<id>`) embeds the opportunity as JSON,
which the `ukg` resolver reads for the text and date. A delisted posting and an
id the board never had both answer that page with no opportunity at all, so
that answer is `ERROR`; only `OpportunityIsClosed: true` is `GONE`, and the
board pull is what closes the rest.

**Dayforce has no board format.** The candidate portal
(`https://jobs.dayforcehcm.com/<locale>/<tenant>/<site>`) lists postings
through `POST /api/geo/<tenant>/jobposting/search`, which answered 403 to a
plain client on 2026-11-01 while the same path answered a GET with the
backend's own 405. Reading it would mean imitating the browser session, so
Dayforce employers stay off until a public feed exists.

## A company board's pull is the closure signal for its rows

**Every pull is recorded as observations, and availability is read from
them.** `catalog.observe` appends
to `source_observations` what the pull says about each catalog row whose
source's latest observation said something else: `appeared`, `reappeared`,
`filtered` (listed, the pattern does not match), `unlisted` (left out of a
complete authoritative pull, or flagged inactive by its feed) or `not_listed`
(left out of an aggregator's pull). A partial or empty pull records no
absence: an aggregator list is not a closure signal, and an empty pull is a
broken fetch rather than an empty board. Its inserts share-lock job rows
through the foreign key, so they run in url order in their own transaction.
A row left out of a complete authoritative pull becomes unavailable; one the
pattern stopped admitting is unavailable while enforcement is on. Listed and
admitted again, it is `reappeared` and available. Unavailable rows
(`catalog.IS_AVAILABLE`) are excluded from every sweep and leave boards
through `demote_closed`. What each kind means, and how `jobs.available` is
stored, is phase 3 of [architecture-migration.md](architecture-migration.md).

**A pull that cannot prove it saw everything retires nothing.** Some Workday
tenants stop a search at 2,000 results (first page total=2000, later pages wrap
to the first): 19 of 355 measured on 2026-10-05, among them Airbus, NVIDIA and
Walmart. `read_workday` then reads the tenant again one value of its own facets at
a time, the two widest facets whose every value is under the window, and raises
`PartialPull` with the union. Ingest admits those postings but records
no absence, because a posting outside the slices is not evidence of a
closure; re-verification closes them instead. Airbus went from 2,000 to 2,883
of about 2,940. A tenant that pages past 2,000 without wrapping (CVS, 18,841)
is read to its stated total. A pull of any size is complete only when it
reaches the first page's total without a page repeating a posting; otherwise
it is partial, because a posting opened or closed mid-pull moves every later
row. Sources filter at our gate, the title pattern, and not at the
board: a listings URL carries no search. An Oracle site is named by its
number (`CX`, `CX_<n>`), which a candidate experience URL or posting
carries; a URL that names a site by the tenant's own name (Carnival's
`CORP`) is read off the page's `data-sitenumber` (CX_4001), and a bare
tenant host through `/hcmUI/CandidateExperience/`, which Oracle redirects
to the tenant's default site, the active one its site list orders first
(American Express CX_1, Fortinet CX_2001, Carnival CX_4001, 2026-12-14).
Oracle serves at most 10,000 rows of a search, newest first,
and a pull that ends short of the stated count raises `PartialPull` the same way.
So do IBM and Goldman. A role Goldman closes mid-walk shifts the next one back
past a page boundary unseen, and the count is what catches it.

**A Taleo careersection is read to its count, and its count is never met.**
Any page of a section (its job list, a posting, `mysubmissions.ftl`)
reduces to that section's search: a tenant runs several (UnitedHealth
Group's sitemap names eight) and only the one the URL names is the board it
was given for. Weyerhaeuser's site links section 10000, empty on
2026-12-14, while its section 100002 counts 23 requisitions and renders
none. UnitedHealth Group's section 10000 search redirects to its Radancy
site, so the section is no board.
The listings URL is the section's own search page,
`https://{tenant}.taleo.net/careersection/{section}/jobsearch.ftl?lang=en&portal={portal}`;
the section names the posting URL (`jobdetail.ftl?job={contestNo}`) and the
portal is what the search endpoint takes (a URL without it costs one GET to
read `portalNo` off the page). The endpoint,
`POST /careersection/rest/jobboard/searchjobs`, needs no cookie or token,
only a `tz` header, without which it answers 500. Its contract, measured on
2026-10-05:

- Pages are 25 rows and every page repeats `totalCount`. A page past the last
  returns the last page again (Kautex: pages 5 to 500 held the same posting),
  so the loop stops at the page the count implies, never on an empty page.
- Never send `pageSize`. It is echoed back, but the server caches a page by
  query and number, not size, for some minutes and for every caller: after a
  run at other sizes, a pull at 25 saw 100-row pages and 616 of Textron's 691.
  Postings are keyed by url, so a repeated row counts once.
- Pages come back short of 25 because the count includes requisitions the list
  never renders, on Bell the same ones under twelve sort orders and every
  job-type slice, so no re-reading recovers them. Textron listed
  691 of 751, Bell 111 of 133, Textron Aviation 97 of 106, AAR 187 of 193. A
  public posting can also be absent from the search entirely. So `read_taleo`
  raises `PartialPull` whenever it holds fewer postings than the count, which
  on every section measured is every pull: Taleo boards close postings through
  re-verification, not by absence.
- Rows carry no text and no company. Which column holds the title, the
  locations (a JSON list inside a string) and the date is per section; the
  date is `10/02/2026` on Textron and `Oct 5, 2026` on AAR, both `lang=en`.

A section with no `portalNo` on its page has no faceted search: the endpoint
answers it `careerSectionUnAvailable`. Kearney's `jobsearch.ftl` redirects to
a server-rendered `joblist.ftl`, and the Port of Seattle's is a basic search.
The page states the list's page size and length
(`listRequisition.size!|!10!|!listRequisition.nbElements!|!48`), and its pager
is a POST to the same page as `.ajax`, with no session or token, answering a
page as one `!|!`-separated string of cells. Every page comes from the pager,
the first too, because the page's own first page is sorted differently:
mixing them read 40 of Kearney's 48, the pager alone 48 of 48. The length
matched each section's `/careersection/sitemap.jss` (48 and 10, 2026-11-01),
so a pull short of it is partial. Cells are positional, so a row is found by
its leading number, title, number, title; the code is the one its "Job
Number" cell names; and no place is read, because the location column cannot
be told from the job type's.

**A Taleo Business Edition career site is read from its RSS feed.** TBE is
not a careersection: a tenant is an `org` and a career site number `cws` in
the query, on an instance of a data center's host
(`https://phe.tbe.taleo.net/phe03/...`). The listings URL is the site's feed,
`https://<data center>.tbe.taleo.net/<instance>/ats/servlet/Rss?org=<org>&cws=<cws>`
(kind `taleo_business`): one document of every posting the site lists, each
with its whole text, its place and its requisition id, unpaged and with no
count. The site's search (`/ats/careers/v2/searchResults`) is server rendered
ten rows a page, states no count, and pages through a next link bound to the
session cookie its first page sets. Walked to its end, it listed the feed's
requisitions one for one on nine tenants on 2026-12-13: Tucson Medical
Center 326, Recology 93, NVR 69, 1199SEIU Funds 54, Costco's internships 26,
Seneca College 19, ALLETE 19, Alexandria Real Estate Equities 18 and
Conservation International 12. So a
pull is authoritative, and a row it cannot read (no title or link) makes it
partial. The feed links the older `requisition.jsp?org=&cws=&rid=`, which
redirects to the posting, `/ats/careers/v2/viewRequisition?org=&cws=&rid=`,
the spelling the catalog and the aggregators hold; `read_taleo_business`
builds that from the link, whose host and instance are the tenant's own even
when the feed was asked on another instance and redirected. The posting page
is server rendered with JobPosting JSON-LD, so no resolver is needed; a
requisition the site no longer lists (Costco's 11001 and 11021) or never had
answers 200 with "This job has moved or is no longer available." A feed item's `pubDate` is later than the page's
`datePosted` (Alexandria's requisition 1394: 19 November against 5 October),
so no date is read. The place is the item's city, state and country; its
`location` is the tenant's own label ("Newnham Campus", "1148 - Recology Eel
River - Fortuna") and is read only where no city is given. An org that left
its instance, and a `cws` the org does not have, redirect to an HTML error
page, which fails the pull. The feed's title is the tenant's legal name
("ALEXANDRIA REAL ESTATE EQUITIES, INC. Job Feed"), so the source names its
company. `board_of` reduces any page of a career site (search, posting,
`jobSearch.jsp`) to its feed.

**A paged pull is held to its distinct postings, not its rows.** A sort with
ties lets each page request order the tied rows afresh, so a pass can return
exactly the stated count while serving some rows twice and others never.
jobs.apple.com does this: sorted newest, its managed pipeline roles carry the
request's own timestamp and tie at the top, and one pass on 2026-10-05
returned 6,192 rows of 6,192 with 6,190 distinct, the same in three runs.
`read_apple` re-reads the pages that held those roles until the distinct count
reaches the stated one or a round finds nothing new (one round of five pages
recovered both), and raises `PartialPull` short of it. Its search body must
carry `format`: without it every page is an empty 200 stating 0, which reads
as an empty board.

**A board read by offset is complete only when it saw its stated count of
distinct postings.** ByteDance's careers API (TikTok and ByteDance, one
fetcher) pages by offset over a live board, so a posting closed between two
pages shifts the rest and one goes unseen; `read_bytedance` counts distinct urls
against the first page's count and raises `PartialPull` when short. Its search
also stops at 10,000 rows: a request whose offset plus limit passes that
answers no rows and a count of 10,000, which a loop paging until an empty page
reads as the end of the board. The fetcher never asks past the window, and a
count at the window is a partial pull (2026-10-05; neither board was near it).

**A page advances by the rows it returned, never by the size asked for.**
Eightfold returns ten rows a page whatever `num` says, so a loop stepping by
its own page size reads one row in ten. Its listings URL is the tenant's
search endpoint with its `domain`
(`https://jobs.northropgrumman.com/api/pcsx/search?domain=ngc.com`, or
`/api/apply/v2/jobs?domain=` on a tenant still on the older site); a tenant
answers one generation and refuses the other with 403. Both state the count
on every page and answer an empty 200 past the end, with no result window up
to 21,774 (Starbucks, 2026-10-05). The search does not hold its order from
one request to the next: a posting re-dated or removed mid-pull shifts later
pages, and the order also moves while the count holds still (Qualcomm stated
2,052 on every page of two pulls on 2026-10-05, which held 2,009 and 2,043
distinct postings). `read_eightfold` raises `PartialPull` when it holds fewer
distinct postings than the largest count any page stated, so on such a
tenant closures mostly come from re-verification.

**A listings URL names the board when the host does not.** Both ByteDance hosts
serve both boards; the `website-path` header picks one, and without it the API
answers 400. The listings URL therefore carries it as a query parameter
(`?website-path=tiktok`, `?website-path=en`), sent as the header, and the
fetcher refuses a value it has no public posting page for.

**A capped count is not a count.** amazon.jobs stops a search at 10,000 rows
and reports `hits` 10,000 for any search that reaches it, so the unfiltered
search said 10,000 for a board of 22,295 (2026-10-05). It refuses a page
past the window with HTTP 200, `hits` 0 and an `error`, so an unchecked loop
reads that as the end of the board. `read_amazon` reads one job category at a time,
because categories partition the board and none was near the window (the
largest held 3,279). The pull is complete only when the category counts sum to
at least the country facet's total, every category's count is under the window,
and each category returned as many distinct postings as its first page stated.
That last check catches a posting closing mid-read, which moves every later row
up and makes a page boundary skip an open one. Anything else raises
`PartialPull`. When a format's total can equal its window, treat that total as
"at least", never as the size of the board.

**A feed that states no count is checked against a list that does.** A
SuccessFactors Career Site Builder board (an employer's own domain, listings URL
`https://<host>/services/rss/job/`) publishes one RSS feed with no total and no
paging: it returns its first `rows` items, 20 without the parameter, and
ignores `startrow`, `start`, `page` and `offset`. `read_successfactors` asks for
far more rows than any board holds, then compares the requisition ids against
the site's `/sitemap.xml`, which lists the same `/job/` urls; an id in the
sitemap and not in the feed raises `PartialPull`. The sitemap is either a
`urlset` (its namespace varies) or a Google Base RSS feed of every posting read
by `<link>` (Deere, Halliburton, Boston Scientific, SAP); any other shape
proves nothing and the pull is partial. On 2026-10-05 the two agreed exactly
on nine boards, 115 to 2,233 postings. Quirks the fetcher depends on:
the feed answers 406 unless the request accepts `application/rss+xml`; a
malformed query answers 200 with `<xml>Error: ...</xml>`, which is a failed
pull; the feed spans every language the site posts in (Hensoldt's English and
German search pages said 535 and 512, the feed held 1,051), so the search
page's "Results 1 to 25 of N" is not the board's count; and an item's title is
`<title> (<primary location>)`, and either half can carry parentheses of its
own ("Saône (Haute), FR" on Deere), so the location is the balanced group that
closes the heading.

**A Career Portal export is the whole board, one language at a time.** A
SuccessFactors tenant without Career Site Builder (Moody's: careers.moodys.com
is a Radancy site whose apply links open career8.successfactors.com) has a
Career Portal. Its search page is a session-bound DWR call, but
`https://<career host>/career?company=<tenant>&career_ns=job_listing_summary&resultType=XML`
(kind `successfactors_portal`, hosts `career*.successfactors.com/.eu` and
`career*.sapsf.com/.eu`) exports every open requisition with its whole
description, unpaged and with no count. On 2026-11-01 it matched the Career
Site Builder feed of the same tenant requisition for requisition (Halliburton
514, DTE 75, Norfolk Southern 54, Dominion 80; Hershey 316 of 333, the rest
its fr_CA, pt_BR and es_MX copies), and Moody's 324 matched its Radancy
sitemap, so a pull is authoritative. The export holds one language, the
tenant's default unless `lang` names another, and some tenants post a
requisition in one language only (Allianz: en_US 1,098, fr_FR 305 with 2 in
en_US, 1,727 across 15 languages), so the listings URL names every language
to read, `lang=en_US&lang=fr_FR`, folded by requisition. A language the tenant does
not use answers another one's list, which the fold absorbs. Quirks: an unnamed custom field is written `<>99</>`,
which no parser reads, and is removed first; an unknown tenant answers the
HTML login page, a failed pull; the date is month first; the place is in the
description or a filter labelled Location; the posting is
`/sfcareer/jobreqcareer?jobId=<req>&company=<tenant>`, the page the
employer's site links to apply.

**A Phenom career site is read from the search its page calls.** Phenom runs
on employers' own hosts, and the listings URL is the site's search page,
`https://<host>[/<country>/<lang>]/search-results` (kind `phenom`), whose
path is the mark and names the language (`/ca/fr` is `fr_ca`; without one the
site's default answers). `read_phenom` POSTs `{"ddoKey": "refineSearch", "from",
"size"}` to `https://<host>/widgets`, which needs no session; `size` stops at
500. Rows name no employer and carry a teaser, not the text. The site answers
from replicas that order a query differently and ignore `sortBy`: Truist's
1,478 postings read 1,144 to 1,351 distinct when each page opened a new
connection, and 1,478 when the pages shared one, as the client session's do
(Truist, PNC 2,092 and Thermo Fisher 3,155, three pulls each, 2026-11-01). So
the count is the check, and short of it the pull is partial. A request it
cannot read answers 200, status 200, totalHits 0 and `data` without `jobs`;
an empty search carries `"jobs": []`, so the first fails the pull. Most
Phenom sites front a Workday board that is already a source, and a second
reader of the same postings under other URLs duplicates them, so a Phenom
source is for an employer whose own system is not public (Franklin
Templeton's Workday board answers 0) or not supported.

**A Radancy career site is read through its results module's call.**
Radancy (TalentBrew) runs on employers' own hosts, and the listings URL is
the call the search page's results module makes,
`https://<host>[/<language>]/search-jobs/results` (kind `radancy`), whose path
is the mark. It answers JSON whose `results` is the list's HTML; without
`SearchResultsModuleName` it answers no list at all. The count is the
section's `data-total-job-results`: `data-total-results` adds the site's
content pages (Arm stated 513, of which 393 postings), so a pull held to it
would be partial forever. One page asked for 10,000 rows held all 6,428 of UnitedHealth Group's;
`read_radancy` asks 1,000 and reads to the `data-total-pages` the first page
states, and a pull short of the count is `PartialPull`. On 2026-12-13 the
search and each site's `/sitemap.xml` agreed posting for posting on
UnitedHealth Group (6,428), Charter (`jobs.spectrum.com`, 1,288), Intuit
(628), Arm (393), Coca-Cola Europacific Partners (316), Moody's (338) and
Jack Henry (84), and two walks of UnitedHealth Group by 1,000 read the same
6,428. robots.txt disallows `/search-jobs/` and allows the postings, so the
search runs once per pull, a page per thousand postings, and nothing reads it
per posting; the sitemap names each posting only by its URL's slugs, so it is
the check, not the listing. Rows name no employer and carry no text, and a
template's date is in the site's locale, so none is read. The posting page
(`/[<language>/]job/<city>/<slug>/<organization>/<id>`) is server rendered
with JobPosting JSON-LD, which the static tier reads; a made-up id answers
404. Moody's and Jack Henry front boards that are already sources (their
SuccessFactors Career Portal and Avature), so a Radancy source there would
read the same postings under second URLs. Vivmark's site answers every plain
request with a Cloudflare challenge and is not a source.

**A Paradox career site is read from its own server-rendered pages.**
Paradox career sites run on employers' hosts (assets on
`cdn.sites.<tenant>.paradox.ai`: FedEx's `careers.fedex.com`, Darden's support
center `dardenrscjobs.recruiting.com`), and the listings URL is the list's
first page, `https://<host>/jobs/page/1` (kind `paradox`): `/jobs` alone is
every careers site's path, and the reader fails a page that renders no
Paradox search. The site's search call, `/api/get-jobs`, answers 403 "Access
Denied" outside its page, so each page `/jobs/page/<n>` is read for the state
the server renders into it, `window.__PRELOAD_STATE__.jobSearch`: `totalJob`,
the parameters the site applied and the page's `jobs`. The pull asks
`page_size=100` and title order (`sort_by=title&sort_order=asc`): a site caps
the size and echoes the one it used (FedEx 100, Darden 10), and the default
order, most recent first, moved under a walk of FedEx and served 13 postings
twice. `totalJob` counts the search index, and each page serves its slice of
the index less postings the site does not show: on 2026-12-13 FedEx stated
3,015 and its 31 pages served 2,985, short by zero to fourteen a page, the
same 2,985 on two walks in title order, and its sitemap named 2,987, the
2,985 and two its pages did not list. So a pull is complete when it read every
page the count and size imply, found rows on each, and met no posting twice;
a hole or a repeat is partial. Darden's support center read 23 of a stated
23. Rows carry the title, places and the posting's path
(`/<slug>/job/<id>`); posting pages are server rendered with JobPosting
JSON-LD, so the static tier reads them. FedEx's rows apply through Workday
tenants and through Paradox; the career site is the one list holding both.
Darden's restaurant jobs are applied for in Paradox's chat and have no list.
A page is known as a Paradox career site by the bundle it loads,
`cdn.sites.<tenant>.paradox.ai/<tenant>-prod-careersites/`; the asset host
itself refuses every request, and `<tenant>.paradox.ai` is the recruiters'
sign-in (`olivia.paradox.ai` is Paradox's own assistant, which employers'
pages embed), so a URL on paradox.ai names no career site and the
resolver answers it without a fetch (2026-12-14).

**A Coveo careers page is read through the search it configures, and the
format names each such page.** Coveo is a hosted search index an employer's
careers page asks from the browser. The listings URL is that page
(`https://careers.slb.com/job-listing`, kind `coveo`), on the employer's own
host at a path the employer chose, and nothing in the URL says Coveo: only the
page's body does. A path marker would claim every employer's `/job-listing`,
so the format matches the pages in `boards.coveo.COVEO_PAGES`, by host and
path, and a page is added there once it is seen to carry the configuration.
The pull reads that configuration first, from the hidden inputs the page's
own search script reads (`organizationId`, `accessToken`, the public search
key, `searchHub` and `searchsource`), and a page missing any of them fails
the pull rather than reading as an empty board. The search is
`POST https://<organization>.org.coveo.com/rest/search/v2?organizationId=<organization>`
with the key as a bearer token, the hub, and the page's own
`@source=="<source>"` query; without the source the organization's index
answered 313,577 results. The first reply states `totalCount`, pages of up to
1,000 advance by the results returned, and a pull holding fewer distinct
postings than the count is `PartialPull`. Measured 2026-12-13: SLB stated 982
and every walk read 982 distinct postings in one request. A result's title
and `clickUri` (the posting page) are Coveo's own; its place, date and text
are fields each organization names. SLB's are `city` and `country`,
`jobposteddate` in milliseconds and `description`, the whole body as HTML
wrapped in CDATA. The server-rendered posting page shows that body between
its title block and its footer (6 of 6 sampled), so it is stored with the
title and place, and ingest does not fetch the page. The page's JobPosting
JSON-LD is not valid JSON (an unescaped quote); no tier reads it. 90 of SLB's
982 results are early-careers program pages, one per country
(`jobdescription.aspx?id=<program>&location='<country>|Multi-Location'`),
with no body and no date. They store no text, and their pages show only the
title and place.

**A board that publishes every posting in one document is read from that
document, never from its search.** Google's careers feed
(`https://www.google.com/about/careers/applications/jobs/feed.xml`, kind
`google`) is one GET of about 22 MB holding every open posting with its whole
text. It states no count and needs none, because nothing is paged: a
truncated download never closes its root and fails to parse, and a document
whose root is not `jobs` fails the pull. On 2026-10-16 it held 3,758 postings,
every one the sitemap listed and every one a full walk of the site's search
returned, apart from five evergreen "Open career opportunities" pages (Waymo,
Wing, CapitalG) that are not postings. The search is no listing source:
robots.txt disallows it, it counts English postings only (its 3,633 was the
feed's 3,628 en-US postings plus those five pages), and a walk by page
returned 3,498 distinct postings of 3,633 rows, because consecutive pages come
from replicas that disagree. Its rows name Google, YouTube or DeepMind, all
hired through Google's site, so the source names the company. Before writing a
paged reader for a big employer, look for a feed the site publishes for job
search engines.

Cognizant's is an Indeed-style XML feed
(`https://careers.cognizant.com/<edition>/jobs/xml/`, kind `cognizant`; store
`global-en`), a `<source>` of `<job>` rows with title, date (RFC 822),
requisition id, primary place, category and remote type: 1,840 postings and
about 10 MB on 2026-12-13. Every edition of the site (global-en, us-en,
india-en, apj-ph and the rest) answers the same postings, each linking them
under its own edition, and `?rss=true`, which the page's link adds, changes
nothing. `iter_board_xml` reads it a row at a time, so the pull holds the
bytes and one posting, not the tree. The feed states no count; the site's
list page (`/<edition>/jobs/`) does, on its results grid
(`#js-job-search-results[data-results]`), and the pull asks it once and is
partial short of it; a list page without the grid fails the pull. Matched on
2026-12-13: the feed's 1,840 equalled the grid's 1,840 on all eight editions,
and a walk of all 184 list pages (10 a page) found 1,820 distinct postings,
every one in the feed (the walk's order shifts between pages, so it is no
listing). The feed's description is not the whole posting: the page adds an
"Additional employment information" section (pay note, sponsorship), so no
text is stored and the static tier reads the server-rendered page. The site
is Cognizant's own ASP.NET build: its page names no platform, its scripts
are its own `/phb/` bundle and cdnjs, the feed's publisher is Cognizant, and
no other host in the catalog or a web search serves the path, so the host is
the matcher.

**A single employer's careers page that lists every opening at once is read
from that page.** Each is one server-rendered GET, unpaged, needs its company
and is authoritative (2026-12-13):

| Kind | Listings URL | Completeness | Matched on |
|---|---|---|---|
| `shopify` | `https://www.shopify.com/careers/jobs` | the status line, "119 roles"; short of it is partial | 119 rows, the careers sitemap's 119 one for one |
| `eog` | `https://careers.eogresources.com/process_jobsearch.asp` | none stated: the page is the whole board | 45 rows; the advanced search by state (CO 6, ND 1, OH 4, TX 34) and by employment status (regular 37, temporary 8) each named exactly those 45 |

A Shopify row names its title and place by id (`aria-labelledby`,
`aria-describedby`) and may show a teaser between them, which is neither. Its
posting page (`/careers/<slug>_<uuid>`) carries its schema.org JobPosting as
microdata, not JSON-LD, which does not matter: the static tier reads the
page's text, 9,616 characters with every section for an account executive
role. Rows carry no date. EOG's portal is SmartSearch's (its scripts and
privacy link), with no other tenant found in the catalog or on the web, so
its host is the matcher too. A row links `jobdetails.asp?jo_num=<n>&apply=yes&`
and the posting is `jobdetails.asp?jo_num=<n>`, the same page; the row's date
is month first. An empty search leaves the results section without rows, so
a page without the section fails the pull. A made-up `jo_num` answers 200
with an empty page, so a closure comes only from the pull.

**A board that builds its own next link is followed, never paged by hand.**
Avature has no listings API: a tenant's search page is server-rendered HTML in
a template the tenant designs, and the listings URL is that page on the
tenant's `*.avature.net` host (`https://twosigma.avature.net/careers/OpenRoles`),
which redirects to a custom domain where there is one. A tenant with no
avature.net host is read on its own domain, where the format is known by the
search page's path, `[/<locale>]/<portal>/SearchJobs[<variant>]`
(`https://careers.lululemon.com/en_US/careers/SearchJobs`, 977 of its stated
977, 2026-12-13). Every portal page names its portal in a
`<meta name="avature.portal.id">` tag (seven tenants, 2026-12-13), so a first
page without one is another site's and fails the pull. The tenant fixes the page size
(6 to 25 on 2026-10-05) whatever is asked, and names the offset parameter
itself: Siemens pages by `folderOffset` and answers its first page to every
`jobOffset`. So `read_avature` reads only the page's `paginationNextLink`. The RSS
feed returns the same 20 items at any offset, and the sitemap lists no postings
on some tenants (Two Sigma), so neither is a listings source. Some templates
state the count ("1-12 of 348 results", in `list-controls__legend` at
Lululemon, and only in the `pagination__legend` at Mettler Toledo), others none (Two Sigma, Koch) or "999+" (Siemens). A search serves no row past offset 2,000 (Koch answers 406,
Siemens an empty page and, from 2026-12, a 500 that its own next link leads
to), so the walk stops once it has read 2,000 rows and never asks past them.
A pull is complete when it reaches the stated count,
or, with no count, ends under that window; meeting a posting it already read
(the list moved or wrapped) or an article it cannot parse is partial too.
Results are `article--result` elements, rows of a `table--jobs` table
(National Bank), or items of a `list--jobs` list (Mettler Toledo, 548 of its
stated 548 on 2026-12-13, where a template with neither read no rows and
passed as complete); a detail link is `JobDetail/<slug>/<id>`, at Macquarie
`JobDetail?jobId=<id>`, and at Smurfit Westrock `FolderDetail/<slug>/<id>`
(837 of its stated 837 on 2026-12-13), a posting page with JobPosting
JSON-LD like the rest. A share link carries a posting's address in its query
and is never read as one. A row whose link has no title is unparsed, so the pull
is partial: National Bank's English list left 2 of 411 titles blank on
2026-11-01 (French only), while its `fr_CA` list is complete. The count may be
"result(s)" or "résultats". Fields sit wherever the template puts them: a
place is a `list-item-location` span, a field labelled Location, a detail
whose icon is labelled "Office Location:" (Macquarie), the column headed
"Location(s)" (National Bank), an unlabelled span under the title, or, at
Mettler Toledo, the spans between the category and the date
("Maharashtra, Mumbai, India"), and Pomerleau shows none. IBM's and Delta's tenants answer every page with a 202
challenge, also to a browser-fingerprinted client, so they are not sources
(IBM is read through its own search API, `read_ibm`).

**An ADP Workforce Now board is read through its career center's API, and its
gateway's 404 is asked again.** The listings URL is
`https://workforcenow.adp.com/mascsr/default/careercenter/public/events/staffing/v1/job-requisitions?cid={cid}`
(kind `adp`; `workforcenow.cloud.adp.com` serves the same path), where `cid` is
the tenant id on the career center page `recruitment.html?cid=...`. That page
renders in the browser; its `ccId`, `lang` and `type` change nothing in the
API's answer. `$skip` is one-based (`$skip=0` answers the first page short by
one), `$top` stops at 20, and every page states `meta.totalNumber`; a pull
holding fewer distinct postings than that is `PartialPull`. Rows carry no
text. A posting's URL is `recruitment.html?cid={cid}&jobId={ExternalJobID}`,
the spelling the aggregators already use, and the `adp` resolver reads its
text from `job-requisitions/{jobId}?cid={cid}`. A posting the board no longer
lists answers that call 200 with an empty requisition (no `itemID`), which is
`GONE`: of 33 catalog postings on 2026-11-01, the 19 listed answered their
text and the 14 unlisted answered that. The host is a pool of nodes
behind a load balancer, and some nodes cannot serve some tenants: they answer a
bare 404 whose body starts `default backend`, or a 500. Without cookies a
request lands on a node at random (Prosperity Bank was refused 11 of 25 times
on 2026-11-01, six other tenants 60 of 60 fine). The balancer pins a client to
a node by cookie, and a pull process whose shared session had been pinned got
a 500 from every ADP tenant while a fresh process read them. So
`ats.adp.adp_get` drops the host's cookies before every request and sends a
node's refusal again, up to eight times. A 503 is the host shedding load under
a burst and is final, as is the openresty 404 page a cid no tenant has.

**An ADP Recruiting Management (MyJobs) board is its career site's page, read
through the search the page makes.** The listings URL is the site's page,
`https://myjobs.adp.com/<site>/cx` (kind `adp_myjobs`; the bare `/<site>` is
the same page). A site shared by many
employers keys its employer in the query, and the listings URL keeps it: ADP's
own board is `https://myjobs.adp.com/apply/cx?c=1046545&d=External`, which the
older `recruiting.adp.com/srccsh/public/RTI.home?c=1046545&d=External` now
redirects to. Every call the page makes carries a `myJobsToken` header, which
the site's public configuration
(`myjobs.adp.com/public/staffing/v1/career-site/<site>`, with the same query)
hands out; a pull reads it first, as the page does. The search is
`my.adp.com/myadp_prefix/mycareer/public/staffing/v1/job-requisitions/apply-custom-filters`
with `$top`, a zero-based `$skip` and the empty `$filter` the page sends, and
every page states `count`. Pages of 100 read every site measured whole; ADP's
own site answered 502 to `$top=1000`. A pull holding fewer distinct
requisitions than the count raises `PartialPull`. Measured 2026-12-13, two
walks each, with the count matched on: ADP 951, Lincare 660, Casey's stores
295 and its support center 64, Sempra 7. A posting is
`/<site>/cx/job-details?reqId=<id>` with the site's employer keys, the address
the page itself opens. Rows name no employer, and their places are city, state
and country codes. The posting page is a script shell, so the `adp_myjobs`
resolver reads its text from the page's own detail call,
`job-requisitions/search-meta/<reqId>`: the description, each qualification
section, the pay range and the tenant's long text fields, dated by
`timestampLastPosted`. A posting off its board answers 400, the same answer as
a bad token or a made-up id, so the resolver never calls a posting closed; the
board pull does.

**A Paylocity board is the board page's own data, not its feed.** The listings
URL is the board page,
`https://recruiting.paylocity.com/Recruiting/Jobs/All/{guid}` (kind
`paylocity`; a trailing company slug is the same board). The page carries every
open posting in one `window.pageData` object, unpaged and with no count, so a
page without it, or with it cut short, fails the pull. Paylocity's job feed,
`/recruiting/v2/api/feed/jobs/{guid}`, answered no jobs for all 22 boards read
on 2026-11-01, so it is not the listing. Postings marked `IsInternal` are
skipped. A row carries only the opening of the text; the posting page
(`/Recruiting/Jobs/Details/{JobId}`) is server-rendered with JobPosting
JSON-LD, so the static tier reads it, and a closed posting redirects to
`/Recruiting/Jobs/JobNotFound`.

**A SelectMinds board is its search page, walked through the search that
page creates.** SelectMinds (Oracle Taleo Social Sourcing) serves each tenant
on `<tenant>.referrals.selectminds.com`, and the listings URL is
`https://<tenant>.referrals.selectminds.com/jobs/search` (kind
`selectminds`). Every visit to it redirects to a new search of its own,
`/jobs/search/<id>`, a server-rendered page of ten rows whose results area
names the id (`data-jsid`), the count (`.total_results`) and the page count
(`#jPaginateNumPages`, written `15.0`). `read_selectminds` reads the id its
own first page names and walks `/jobs/search/<id>/page<N>` to the stated page
count, as the page's pager does; the pages need no cookie. A pull holding
fewer distinct postings than the count raises `PartialPull`, and a page
without the results area fails the pull rather than reading as an empty
board. An empty search states 0 results and `0.0` pages. Measured 2026-12-13,
two walks, matched on `.total_results`: Targa Resources 142 in 15 pages. Its
`/sitemap-seo` lists landing pages and no postings, so the count is the only
check. A row carries the title, the posting link and its first place, with
"and 5 additional locations" where it has more; the suffix is dropped and the
other places are on the posting page only. Its summary is cut short and it has
no date, so neither is read. The posting, `/jobs/<slug>-<id>`, is server
rendered without JSON-LD (`div.job_description`, every place, the post date
and requisition number), and the static tier reads it whole: 6,042
characters for a Targa posting, its description to the last qualification.
So the format has no resolver. A made-up id answers 404.

**A Sitecore Search board is its Discover call, and the listings URL names
the widget, the token and the locale.** Sitecore Search (Discover) is a
hosted index a careers site asks from the browser, on Sitecore's regional
hosts (`discover-euc1.sitecorecloud.io` is eu-central-1). The listings URL is
the search call, `https://<discover host>/discover/v2/<domain id>` (kind
`sitecore_search`; the host and path are the mark), and its query names what
the call cannot: `widget`, the widget id (`rfk_id`) the site's search page
asks; `token`, the site's own endpoint that hands out the bearer token; and
`language` and `country`, the locale the domain is configured for, which
Discover checks (ASML's domain answers 400 to `nl`). ASML's board is
`https://discover-euc1.sitecorecloud.io/discover/v2/126200477?widget=asml_job_search&token=https://www.asml.com/api/search-token&language=en&country=us`.
A pull first POSTs `{"force": false}` to the token endpoint, as the page
does, and gets `{"accessToken": <JWT>}`, a day's token scoped to the domain;
without it Discover answers 401. The search asks the widget's `content`
entity by `offset`, at most 100 a request (1,000 is a 400), and the first
reply states `total_item`; pages advance by the items returned, and a pull
holding fewer distinct postings than the count is `PartialPull`. Discover
reports a widget's problem inside a 200 (`errors`, such as `uri_not_found`
for a page context it does not know, which is why no page context is sent),
and that fails the pull, as does a reply without the widget. Measured
2026-12-13: ASML stated 877 and two walks read 877 distinct postings, 734 of
`job_type` Fix (the careers page lists these) and 143 internships; the
site's `job_posting-sitemap.xml` named 880, 875 of them the same. An item's
`name`, `url` and `description` are Discover's content attributes; its place
(`job_location`) and day (`job_date_posted`, written without a zone and read
in UTC) are attributes ASML's domain names, and another domain may name them
otherwise. ASML's posting pages
(`/en/careers/find-your-job/<slug>-j<8 digits>`) answer 404 with an empty
script shell, in Chrome too, so the item's description, the posting's whole
body as HTML from its introduction to the closing "Inclusion and diversity"
section, is the only text there is: it is stored with the title and place,
and ingest never fetches the page. A re-check's fetch of that page reads no
text (the static tier refuses the 404, and the browser renders nothing), so
it records a failed fetch, not a verdict; closures come from the complete
pull. No resolver reads a single posting back.

**A Cornerstone OnDemand (csod) career site is read through the search its
page makes, on the cloud its page names.** The listings URL is the site's
page, `https://<corp>.csod.com/ux/ats/careersite/<site>/home?c=<corp>`
(kind `csod`). The page is a script shell whose `csod.context` carries a
bearer token, the regional search cloud (`https://eu-fra.api.csod.com/` for
Linde) and the site's culture; a site id the tenant does not have answers 200
with an error page and no context, which fails the pull. The search is
`POST {cloud}rec-job-search/external/jobs` with that token and the whole body
the page sends: without `careerSitePageId` and the empty filters it answers
200 with `totalCount` 0, which would read as an empty board. `pageNumber` is
one-based, `pageSize` 100 (1,000 answered all of Linde in one page),
every page states `totalCount`, and a page past the last is empty. A pull
holding fewer distinct requisitions than the count raises `PartialPull`.
Measured 2026-12-13, two walks, matched on the count: Linde 722 of 722. Every
culture the site offers answered the same 722, so one is read, the page's
own. Rows carry the title, places and `postingEffectiveDate`, written in the
culture asked (`12/11/2026` in en-US, `2026-12-11` in fr-CA), so only those
spellings are read as dates. Their `externalDescription` is the description
section with its markup stripped, which is not the posting, so no text is
stored. A posting is `/ux/ats/careersite/<site>/home/requisition/<id>?c=<corp>`
(the older `/ats/careersite/JobDetails.aspx?id=<id>&site=<site>` redirects
there), a script shell, so the `csod` resolver reads the page's job ad,
`/Services/API/ATS/CareerSite/<site>/JobRequisitions/<id>`, with a token
from the site's page: the tenant's ad template with the description in it,
the whole text the page shows (Linde: 4,676 to 6,163 characters). Every
requisition the site does not show answers that call 200 with `"status":
400`, and the page reads "This job is not available": a cancelled one, one
still open but not posted here (`jobDetails` gave 9 of 35 sampled unlisted
requisitions status 2, the status of every listed one) and a made-up id
alike. So the
resolver never calls a posting closed; the board pull does.

**A board whose sort ties is read in the order of its key.** A BrassRing site
(IBM Kenexa, on `sjobs.brassring.com` or an employer host such as
`jobs.ubs.com`) is listed by its own search page,
`https://<host>/TGnewUI/Search/Home/Home?partnerid=<p>&siteid=<s>`, and read
through the call its "show more" button makes,
`POST /TgNewUI/Search/Ajax/ProcessSortAndShowMoreJobs`, which needs no cookie
or token. It answers 50 rows a page, every page states `JobsCount`, and a page
past the last is empty, with no window up to Walgreens' 22,525. Sorted by date,
tied rows trade places between pages (Edward Jones: 654 distinct of 668), so
`read_brassring` sorts by `reqid` and raises `PartialPull` short of the count.
A row is a list of the tenant's questions: which is the title
(`JobFieldsToDisplay.JobTitle`, `formtext8` at General Atomics) and which are
the place (`LocationCustomSolrFields`) is read off the search page each pull.
A tenant that names no place field (Edward Jones, Walgreens) lists no place.
Each site is its own board, and a posting's URL carries the site it was
listed under: UBS's sites 5012 and 5155 list 565 of the same requisitions
under different URLs, so add one of them.

**An AcquireTM board is its home page, paged by posting the page's own form
back exactly as received.** AcquireTM serves each tenant on
`<tenant>.acquiretm.com`, and the listings URL is
`https://<tenant>.acquiretm.com/home.aspx` (kind `acquiretm`). The page is an
ASP.NET form holding the first page of a GridView of open positions, the
count in its status message ("40 positions found.") and a pager whose links
call `__doPostBack('<grid>', 'Page$<n>')`. `read_acquiretm` makes each later
page the way a browser does: it sends back every field of the form it was
just given, in order and unchanged, with only `__EVENTTARGET` and
`__EVENTARGUMENT` set as that call sets them, and follows the pager while it
links the next page (past ten pages the next ten are one "..." link).
**One hidden field, `locationQuery`, carries a raw SQL query the vendor's
page writes and reads back.** The reader never builds, edits, adds to or
drops that field or any other; a change here must keep the postback a
verbatim echo of the page's own form, and a reader that needed to alter it
is not one to write. A pull holding fewer distinct postings than the count
raises `PartialPull`, and a page without the grid and its count fails the
pull rather than reading as an empty board: Amphenol's own tenant
(`amphenol.acquiretm.com`) and Amphenol Sensors' list nothing in two other
templates ("No Available Positions", "No postings are currently
available"), and neither is read. Page size is the tenant's (25 at Amphenol
Aerospace, 10 at Times Microwave and Amphenol ICC). Measured 2026-12-13, two
walks, matched on the stated count: Amphenol Aerospace 40, Times Microwave
Systems 47, Amphenol ICC 488 (49 pages) and Amphenol TCS 395. Every TCS
posting id is also on ICC's board under ICC's host, so add ICC and not TCS.
A row carries the title, the place written state first ("AZ, Mesa", stored
"Mesa, AZ" as the posting page writes it) and the posted date, month first.
The posting, `/job_details_clean.aspx?ID=<n>`, is server rendered with
JobPosting JSON-LD and read by the static tier; an id the tenant does not
list answers 200 with "Position not found or no longer available", 383
characters, which the static gate sends on to the browser and the closed
check reads. So the format has no resolver.

**An Oleeo (`*.tal.net`) board is its Atom feed, held to the count its
search list states.** The listings URL is the board's feed,
`https://<tenant>.tal.net/vx/[<site segments>/]candidate/jobboard/vacancy/<n>/feed`
(kind `oleeo`), one unpaged document of every opportunity the board lists,
each with its title, link, publication date and the fields the tenant shows
in its list (Precision Castparts: `City:` and `State:` lines). It states no
count, so `read_oleeo` also reads the first page of the same board's search
list, `.../vacancy/<n>/adv/`, which states "N results match" (or, empty,
`no_results_message`) and links the feed it belongs to; a page that names
another board's feed, or neither a count nor that notice, fails the pull. The
pull is complete only when the feed holds exactly as many entries as the list
counts. The count is of rows, not postings: four of Precision Castparts'
opportunities are listed twice, identical in every field and adjacent, in the
feed and in the list alike (and under every filter tried, Portland 67 rows
for 65 opportunities), so on 2026-12-13 the list said 858, the feed held 858
entries and a walk of the list read 858 rows, all three folding to the same
854 opportunities; two pulls matched. The list is not the listing: it is
paged by offset over a live board, a request per 100 rows, while the feed is
one consistent document. Lazard's board, empty that day, answered an empty
feed and the notice. Rows name no employer and carry no text. A posting,
`/vx/mobile-0/appcentre-ext/brand-<b>/candidate/so/pm/1/pl/<n>/opp/<id>-<slug>/en-GB`,
is server rendered without JSON-LD, and the static tier reads it whole: six
of six Precision Castparts postings read 4,308 to 8,618 characters, the
fields and the description about 1,000 characters in after the navigation,
ending where the page in Chrome ends. So it has no resolver. An opportunity
off the board answers 404 with 953 characters of chrome, under the static
gate, or, posted internally, 200 with its page, so closures come from the
pull. On 2026-11-01 nine of eleven finance tenants answered their search page
with a captcha ("Quick Check Needed", Oleeo Protect), and their postings
answered it too, Jefferies' on three of seven requests spaced 20 seconds
apart; no page tier reads past it and such a board fails its pull on the
list. Morgan Stanley's and BlackRock's campus sites publish no feed.

## A switched-off source holds no posting available

A source that is off is never pulled, so nothing it said can be refreshed. A
posting is available when some switched-on source's latest observation of it
admits it (`catalog.AVAILABLE`), so a posting only a switched-off source
lists is not, and a posting another source still lists stays available,
whichever source first stored it.

Switching a source writes no observation, so the hourly `retire_switched_off`
task (the name is kept) runs `catalog.reconcile_available`, which stores the
answer in `jobs.available` wherever it changed. Every way a source goes off
reaches it: the sources page, a bundle switch, the automatic switch-off of a
failing board, a direct write. A posting changes within the hour, not at the
click. It writes nothing once the catalog agrees, and skips rows a concurrent
writer holds rather than waiting on them.

From there, a posting no longer available leaves boards through
`demote_closed`, which removes only rows nobody has touched, so a posting a
person gave a status, applied to or wrote a note on stays on their board.
Switched back on, the source's postings are available again at the next
reconcile.

## A re-check answers both axes, because it has already paid for the page

The re-verification sweep asks `_VERIFY_INSTRUCTIONS` and records both the
closed and the clearance verdict, which is the same question the first pass
asks. Nothing else revisits a clearance verdict.

The page is already fetched and the call is already made, so the second axis
costs its output tokens and nothing else. Both verdicts name the same
`model_call_id`, so the call is counted once.

Stale on one axis is stale on both. A parked batch carries page text as old as
its submission, so if anything decided either check after the batch went out,
the whole answer is dropped rather than the losing axis alone.

## A re-listing is the only thing that reopens a closed posting

A closed verdict was otherwise permanent. `demote_closed` takes the board row
away, the reverify sweep draws its candidates from board rows, and its full
run asks for verdicts that PASSED, so no path led back to the page: the
posting stayed closed forever on the copy fetched the moment it closed. On
2026-09-10 that held 1,125 postings whose feed still listed them.

So the reverify sweep takes as a candidate any available posting whose
latest `reappeared` observation (a source listing it again after any other
answer, `source_observations`) is newer than its latest closed verdict. The
verdict itself settles it, because a fresh answer is newer than the return
that asked for it. `job_listing_events` held these returns before
observations began, and is frozen.

A row per change, never per pull. At 74,000 postings an hour, a row per
observation would be millions a day saying nothing changed. It is what makes
a flapping board countable, and a flapping board matters precisely because a
return bills a re-check.

Key it on the edge, never on a timer. A sweep over everything ever closed
grows without bound and is mostly postings that can no longer change: 464 of
those 1,125 belonged to sources since switched off, and 295 were sheet
imports with no feed behind them. The edge costs one check per posting a feed
actually puts back.

It belongs to reverify and not to `verify_new`, which judges from the cached
page copy. For a posting that was closed, that copy is the one that showed it
closed; only reverify re-fetches (`api.page_refresh.refresh_page`).

An aggregator row is never retired, so it has no edge and this cannot reach
it. That is a deliberate hole, not an oversight: those feeds hold a posting
active continuously, so "still listed" is a standing condition rather than an
event, and there is nothing to trigger on.

## A posting page is fetched by the cheapest tier that plainly worked

In order: the ATS resolver (an API call); then, when `fetch_engine` is
`static_first`, a browserless fetch with a real Chrome fingerprint
(`fetching.fetch_static`); then the browser. The static tier is accepted only
as an HTML 200 whose extracted text clears `static_fetch_min_chars` and reads
as a page.

A tier that returns None costs nothing downstream; the browser is the
guaranteed floor. Measured on 2026-09-04 over 431 pages: the static tier
recovered one browser-served page in seven whole, and every JavaScript shell
fell under the gate.

**A page that frames its posting is read through the frame.** An iCIMS
portal posting (`*.icims.com/jobs/<id>/job`) is the portal's chrome with the
posting in an iframe. The static tier reads the chrome, which is long enough
to clear the gate (GDMS, 7,417 characters of navigation), and the browser's
body text never includes a frame, so neither tier ever saw the posting. The
iCIMS resolver reads the frame (`?in_iframe=1`) and its JobPosting JSON-LD;
a posting that is not public answers 410, which is gone. A frame without
the JSON-LD is an error, never text.

A page fetch's `method` (`ats text`, `static`, `scraped`, and `listing text`
for text a listing carried) is how the share
each tier serves is read, so the engine can be switched in config and judged
from `page_fetches` rather than assumed.

**A host can run without the browser, and a page it would have needed one
for is recorded as such.** `JOBTRACKER_BROWSER_FETCH=0` in a host's
environment (`core.env.BROWSER_FETCH`) is for a host without the memory for a
headless Chrome: it never starts one, for the page fetch or the board
resolver's render. It is the host's fact, like its task slots, so it is not
an `app_config` row; each worker reports it in `worker_status.browser`, and
`api.fetching.browser_available` reads whether any live worker runs it. Such
a host tries the static tier whatever `fetch_engine` says, and where that
declines it writes a failed fetch with method `needs browser`
(`page_fetches.NEEDS_BROWSER`) instead of rendering. That row never counts
toward giving up on the posting, and parks it only on hosts without the
browser (`FETCH_STREAK`'s `misses` against its `failures`), so they do not ask
the cheap tiers every cycle while a host with the browser reads it at its
next pass. It spends none of the host's `fetch_host_limits` allowance. Ingest
counts it as `needs_browser`, not `fetch_failed`, so a host with the tier off
is not read as a blocked address; `extraction_failing` and `/admin/failures`
leave it out; `postings_need_browser` names the boards whose postings are
still unread; and the posting's path says it waits for the browser. The
report in `worker_status` holds only while `browser_release` is the worker's
`release`, so a host rolled back to an image that always ran the browser
counts as running it.

A format whose postings only the browser reads declares it
(`BoardFormat.text_needs_browser`, `formats.TEXT_NEEDS_BROWSER`): its rows
carry no text, no resolver answers it, and its posting page is a shell. Every
text of its postings in the 60 days to 2026-12-05 came from the browser.
Both source lists carry the flag per board and `browser` for the fleet, so a
board that a fleet without the browser can list but never read says so.

No task kind needs the browser on its own: ingest, verification, the content
backfill and filter runs all fetch through every tier, so the kind filters
cannot route browser work to the hosts that have one. A host without it
records what it could not read, and the hosts with it read that at the next
try.

## A host that blocks bursts is drip-fed, not pulled off

`fetch_host_limits` (persisted config, host to page fetches per hour) paces
the browser fetch fleet-wide. `api.page_refresh.host_paced` counts the hour's
`page_fetches` rows for the host and defers the fetch, writing nothing, so the next cycle
tries again.

The fetch-failure alert names the host, and adding it to the map is the way to
resolve that alert. No host is written into code.

## A page fetch that returns nothing leaves a record

It is a `page_fetches` row with `status = 'failed'` and no text. Without the record
the hourly cycle was the retry: every dead link, every hour, from every
worker, which was most of the fleet's block rate.

## A page that keeps failing is retried less often, then not at all

The run of `page_fetches` rows that brought back no posting text since the
URL's last one that did decides whether an automatic path may fetch it
(`api.page_refresh.fetch_parked_sql`): failed rows, and passed rows whose text is
rejected as not the posting's, so a site that only ever serves its shell is
retried less often like any other failure, not fetched every cycle. After
the k-th consecutive failure the wait is `fetch_retry_after_hours * 2^(k-1)`,
capped at `fetch_retry_max_hours`. At `fetch_give_up_after_failures` the
posting is unfetchable and nothing automatic fetches it again.

Every automatic fetch path asks this before fetching: ingest, the content
backfill, filter preparation, the live filter run, and reverify. A new
automatic caller of `refresh_page` asks it too. `refresh_page` itself
never asks, so an admin re-check (`POST /admin/checks/run`), a person's
explain and a forced reverify still fetch, and one success ends the run.

The state is derived from the rows, not stored. A flag beside them could
disagree with them, and the rows are already the only record of an attempt.
A host-paced deferral writes no row, so it never counts toward the run.

Before the give-up, 3,511 postings that had never fetched once carried
31,433 failed rows, 9 a posting on average and 50 at most, on a flat day each
(production, 2026-10-04). The admin Jobs list and its timeline show the run as
`content_failures` and `unfetchable`; a posting with no verdict reads
`unfetchable` instead of `other`.

## Scheduling and counts

**The scheduler queues one ingest per source, however far behind.** A pending
ingest blocks the next cycle's for that source; a running one does not. A
source on a longer interval than the cycle waits while its last successful or
in-flight pull is younger than the interval.

### Pull cadence

The goal is discovery (a posting goes up, then the catalog first sees it)
under 3 hours on most sources, and under one hour where the hosts allow it.

**Each source's interval is computed from what its pulls see**
(`api.sources.cadence`). After a pull that recorded any observation (a posting
appeared, came back, was filtered or left: `catalog.observe`) it is
`ingest_target_hours`. After a complete pull that recorded none it doubles,
up to `ingest_ceiling_hours`. A partial pull that saw no change leaves it as
it was. The value is stored in `sources.pull_interval_hours` and read within
the current settings (`cadence.INTERVAL_SQL`): never shorter than the
target, never longer than the ceiling or the source's own cap
(`pull_cap_hours`). The scheduler, the claim order and failure back-off all
read that interval. Failure back-off still wins.

**Each cycle schedules within the workers' time, and each host within its
own limit.** A cycle enqueues pulls whose estimated seconds fit
`ingest_slot_share` percent of the slot time the live workers that claim
pulls have over the cycle (each worker's reported `task_limit`, or one), so
the budget grows with every worker or slot added (`api.sources.pull_budget`).
A pull is estimated at how long its source's latest finished pull ran, read
in the scheduler's pass over the pulls, or its format's default until one is
measured (`pull_budget.DEFAULT_SECONDS`). The estimates ride in each pull's
payload, so a later pass in the same cycle counts what the cycle already
enqueued. No live worker that claims pulls, no budget. Due sources go
overdue first (no pull within their cap, or the ceiling), each group in an
order shuffled afresh each cycle and seeded by the cycle, so the same
sources do not always wait and every worker running the pass picks the same
pulls.

A host's own limit is separate and in requests: a rated host
(`host_requests_per_hour`) takes no more pulls than its addresses can make
at that rate (`hosts.room`), each estimated at the distinct requests its
source's last pull made (`sources.pull_requests`, also on the task's
progress) or `pull_budget.DEFAULT_REQUESTS`, and every host keeps its gap
(`ingest_host_pace_seconds`). A fleet-wide request count did both jobs
until 2026-12-14 (`ingest_requests_per_minute`, 120): it priced a page of a
paged board like a whole one-request board, it was reached in about one
cycle in three while the ingest slots were about a fifth busy, and 5,000
more boards would have needed more than it held. Greenhouse, Ashby, Lever
and SmartRecruiters publish no limit on reading a board (Lever's is two
application posts a second, SmartRecruiters' ten requests a second per API
credential) and had never refused a fleet address, so they have no rate.

**The cap.** The API serves `pull_cap_hours`, the source's own cap or null,
and `ingest_interval_hours`, still a number: the longest the source goes
unpulled (the cap, or the ceiling), so clients that read it as a number keep
working. A request sets the cap with either field, and clears it with
`pull_cap_hours: null`. Migration `afcfe7d614a5` left the old
default (24) as no cap, and kept every other value (the hourly and four-hourly
sources) as a cap. Images from before it read only
`sources.ingest_interval_hours`, as a number, so every write still sets that
column: the cap, or 24 with none. Remove those writes, then drop the column,
once no image that reads it is running.

**The ramp.** The defaults are target 3 h, ceiling 12 h and half the ingest
slots' time. Tighten one step at a time and watch for a day:
1. Set the ceiling to 6 h.
2. Set the ceiling to 3 h.
3. Set the target to 1 h. When pulls wait past their interval, add ingest
   slots or workers rather than raising `ingest_slot_share` toward 100: every
   pull a cycle enqueues is queued at its start, and the slots also run the
   other kinds.

A host with a request rate (`host_requests_per_hour`) is held to it
whatever the target asks; its boards are pulled as often as the rate
reaches.

Before each step, check two signals: that `ingest_pulls_overdue` stays
quiet, and that the refusal streaks in GET `/admin/host-budgets` stay low.
Overdue pulls mean the workers or a host's rate cannot keep up. Climbing streaks
mean a host wants fewer requests from an address.

**A board pulled every whole number of days is pulled at a fixed hour.** Its
interval is counted back from the latest `daily_ingest_hour`
(`queue.daily_pull_anchor`), not from its last pull, so it is due at that hour
once no pull has started since it. An age check alone kept each board at the
hour its first pull happened to land and could only drift later. The hour is
in the instance's `time_zone` (`api.time_zone`), so it holds across DST. Intervals that are not whole days keep the
age check.

## A board that keeps failing is pulled less often, then switched off

A failed pull counts toward the interval, and a run of them backs off. After
the k-th failed pull in a row the board waits its own interval times 2^(k-1),
capped at `ingest_retry_max_hours` but never below the interval
(`queue.pull_wait_hours`).

The pull that makes the run `ingest_give_up_after_failures` long switches the
source off (`tasks.ingest`). That retires its postings through the ordinary
path for switched-off sources, sends a `source_switched_off` event, and puts
the board on the one `sources_switched_off` warning, which lists every board
switched off this way until someone switches it back on or deletes it. A board switched back on is pulled at the next
cycle. One success ends the run. One more failure switches it off again.

The run is derived from the `ingest_source` tasks, never stored
(`queue.failure_runs`): failed tasks since the source's last done one. A task
that failed because the source was already off (`INACTIVE_SOURCE_ERROR`) never
asked the board, so it does not count. A 429 is a deferral, not a failure, and
so is a name lookup that failed on the worker for a board that pulled fine in
the last two days (`ingest._worker_could_not_resolve`): one worker's resolver
dropped out in bursts, 12 boards in one minute on 2026-11-21, and each burst counted
against every board in it. A board with no recent success fails as before,
because its domain may really be gone. The
`ingest_failing` alert reads the same run instead of a time window, because a
daily board's third failure now lands three days after its first. It is a
warning: one board failing costs that board, and its fix waits for the digest.
Boards of one format failing together are one critical `ingest_format_failing`
for the format, and their own alerts are not raised. Each format's boards
reach the streak at a daily rate read from the last 30 days; the boards failing
now are held against it as a Poisson count over every stretch since one of them
reached the streak, and the format fires below one chance in a thousand
(`health.boards._formats_failing_together`). Workday and SuccessFactors broke
this way on 2026-11-14; the listings URL's host cannot see it, because every
tenant is its own host.

**A board the platform says it does not have is that board leaving, not its
format failing.** Greenhouse, Ashby and Lever answer 404 for a board token
nobody has and 200 with no postings for a board with no openings, so their
readers raise `BoardNotFound` on the 404 (`common.raise_for_board`),
and the failed task's error starts `board not found:`. The pull still fails
and still counts toward switching the board off, because the answer is often
not final: of Greenhouse's 404 runs, all nine of one or two pulls came back on
the same token, cleargov came back after three daily 404s and shein after
four over six days, and two boards switched off on it in September pulled fine
when switched back on on 2026-11-29. Switching off sooner would have retired
those boards' postings until someone noticed. The format alert leaves such a
board out once another board of the format pulled fine after it began failing,
and leaves those runs out of the format's churn rate as well. With nothing of
the format answering since, the 404s are the break (an API that moved) and
count. On 2026-12-06 eight Greenhouse boards answering 404 raised the format
alert while 2,611 Greenhouse pulls succeeded in the next 16 hours.

A board that pulls fine and lists nothing is not switched off. An empty board
may be a company with no open roles, and the pull costs about one request a
day. Switching it off would miss the day it posts a role. Instead, one
`sources_never_produced` warning lists every switched-on board that has
existed for over a week, listed nothing in 8 days, and never had a posting or
a listing. There were 105 on 2026-10-04.

**A switched-on board must reach someone.** Adding a board puts it in no
bundle. Until a person picks it, a bundle they follow carries it, or a managed
board reads it, it is pulled for nobody. The `sources_unreached` warning lists
every switched-on board older than a day that reaches no one. On 2026-10-15
that was all 199 boards added on 2026-10-05, Amazon and Apple among them.

**Every ingest leaves its counts on its task** (`fetched`, `kept`, `cached`,
`fetch_failed`, `gone`, `already_cached`, `skipped_recent_failure`). They are
the only record of what one pull saw, and they are what the board detectors in
`api/health/boards.py` and the admin ingest summary read. A board that pulls fine and
delivers nothing is visible as exactly that.

The knobs above (`fetch_retry_after_hours`, `fetch_retry_max_hours`,
`fetch_give_up_after_failures`, `ingest_retry_max_hours`,
`ingest_give_up_after_failures`, `listings_seen_refresh_hours`, `queue_stall_minutes`, `ingest_backlog_cycles`, `ingest_overdue_hours`) are `app_config` rows, not
constants; see [engineering-standards.md](engineering-standards.md).

## Public availability from ATS detail endpoints

A successful detail response can retain a closed posting's description.
SmartRecruiters `active=false` or `visibility=INTERNAL` means unavailable to
the public-board audience, even at HTTP 200. Missing flags are not evidence
of closure. The resolver returns `GONE` before extracting retained text.

Greenhouse's EU boards (`job-boards.eu.greenhouse.io/<board>`) are read through
the same `boards-api.greenhouse.io/v1/boards/<board>/jobs` listing, posting and
question endpoints as US boards; the API answers for both and its
`absolute_url` keeps the EU host (measured 2026-11-01 on Ebury, 161 of 161).
`boards-api.eu.greenhouse.io` does not resolve. An EU board is an ordinary
`gh_<board>` source, so there is no EU format.

Embedded Greenhouse URLs carry a job ID but may omit the board token.
`refresh_page` resolves that token from the job's configured catalog source
when it is a Greenhouse API listing URL. The original posting URL remains the
verdict key and browser fallback. An explicit board's HTTP 404/410 is terminal;
a hostname-derived guess returning 404 is inconclusive and must not close a
posting. Never replace an authoritative response with a later guess.

An Eightfold detail endpoint answers HTTP 404 for a position the tenant no
longer has (`Position not found` on pcsx, `Job with ID <id> not found` on
v2), and the resolver reads that as `GONE` only because a source vouches that
the host is the tenant's. On 2026-10-05 the 72 Qualcomm postings in an
aggregator's history split exactly on the board: the 30 Qualcomm no longer
listed answered 404 and the 42 it listed answered 200 with their text. A WAF
challenge (405) or a 429 is `ERROR`.
